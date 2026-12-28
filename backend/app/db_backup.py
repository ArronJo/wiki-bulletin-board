"""DB 백업 파일 — DB · 이미지를 암호 건 파일 하나로 내보내고 되살린다 (D-68).

    scripts/db-backup.sh export <백업파일>
    scripts/db-backup.sh import <백업파일>

| 단계 | 방식 |
|---|---|
| 스냅샷 | jobs.run_backup — 서버가 떠 있어도 일관된 DB 온라인 백업 + 이미지 |
| 묶기 | tar.gz 를 디스크에 평문으로 남기지 않고 바로 암호화한다 |
| 암호 → 키 | scrypt (key_backup.py 와 같은 값) |
| 암호화 | AES-256-GCM. 머리말(형식 · scrypt 값 · 솔트 · 논스)을 함께 묶어 고치면 열리지 않는다 |
| 파일 | 머리말 JSON 한 줄 + 암호문 + 인증 태그 16바이트 |

- 복원은 인증 태그를 확인한 뒤에만 푼다. 푼 내용 · 키가 맞는지까지 확인한 뒤에야 지금 데이터를 바꾼다.
- 지금 데이터는 지우지 않고 `db.before-restore-<시각>` · `uploads.before-restore-<시각>` 으로 남긴다.
- 키는 들어 있지 않다. scripts/keys.sh 로 따로 백업한다.
"""

from __future__ import annotations

import base64
import json
import mmap
import os
import re
import secrets
import shutil
import sqlite3
import tarfile
from datetime import datetime
from pathlib import Path

from cryptography.exceptions import InvalidTag

from . import audit, jobs, key_backup, passwords, secret_store
from .config import Settings
from .db import connect, migrate, tx

# 판(format) → (알고리즘 표시, 구현). 알고리즘을 바꿀 때 새 판을 더하고 FORMAT 을 올린다 (2026-12-09 요청자 지시).
# 쓰기는 언제나 FORMAT, 읽기(복원 · 확인)는 표에 있는 모든 판 — 옛 백업 파일은 그대로 두고 계속 연다
FORMATS: dict[str, tuple[str, key_backup.ScryptAesGcm]] = {"wiki-db/1": ("scrypt+AES-256-GCM+tar.gz", key_backup.ScryptAesGcm())}
FORMAT = "wiki-db/1"
_HEADER_MAX = 4096
_TAG = 16
_CHUNK = 1024 * 1024
_PLAIN_KEY = re.compile(rb"AIza[0-9A-Za-z_-]{30,}")


class DbBackupError(Exception):
    """화면에 그대로 보여 줄 수 있는 한 줄 사유. code 는 종료코드."""

    def __init__(self, message: str, code: int = 3) -> None:
        super().__init__(message)
        self.code = code


class _Encrypting:
    """tarfile 이 쓰는 내용을 바로 암호화해 파일에 쓴다."""

    def __init__(self, out, encryptor) -> None:
        self.out, self.enc = out, encryptor

    def write(self, data: bytes) -> int:
        self.out.write(self.enc.update(data))
        return len(data)


def _tree_size(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def _ensure_no_plain_secret(snapshot: Path) -> None:
    db = snapshot / "wiki.sqlite3"
    conn = sqlite3.connect(db)
    try:
        marks = ",".join("?" * len(secret_store.SECRET_SETTINGS))
        rows = conn.execute(f"SELECT value FROM system_settings WHERE key IN ({marks}) AND value <> ''",
                            secret_store.SECRET_SETTINGS).fetchall()
        if any(secret_store.secret_version(r[0]) is None for r in rows):
            raise DbBackupError("스냅샷에 구글 키 평문이 있어 내보내지 않았습니다. 서버를 다시 시작한 뒤 다시 실행하세요.", 6)
        with open(db, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
            found = _PLAIN_KEY.search(m) is not None
        if found:
            # 지운 자리에 남은 옛 평문일 수도, 사람이 문서에 적은 글자일 수도 있다. VACUUM 은 살아 있는 내용만 새로 써서
            # 지운 자리를 없앤다 — 그 뒤에 남는 것은 문서 내용이라 막지 않는다
            conn.execute("VACUUM")
    except sqlite3.Error as exc:
        raise DbBackupError(f"스냅샷을 정리하지 못했습니다 ({exc}). 백업 폴더의 남은 공간을 확인한 뒤 다시 실행하세요: {snapshot}", 6) from None
    finally:
        conn.close()


def _seal(snapshot: Path, target: Path, passphrase: str) -> None:
    alg, suite = FORMATS[FORMAT]
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    header = {"format": FORMAT, "alg": alg, "scrypt": suite.params, "salt": base64.b64encode(salt).decode(),
              "nonce": base64.b64encode(nonce).decode()}
    line = json.dumps(header, sort_keys=True, separators=(",", ":")).encode()
    enc = suite.stream(suite.key(passphrase, salt, suite.params), nonce, decrypt=False)
    enc.authenticate_additional_data(line)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as out:
        out.write(line + b"\n")
        with tarfile.open(fileobj=_Encrypting(out, enc), mode="w|gz") as tar:
            tar.add(snapshot / "wiki.sqlite3", arcname="wiki.sqlite3")
            if (snapshot / "uploads").is_dir():
                tar.add(snapshot / "uploads", arcname="uploads")
        out.write(enc.finalize() + enc.tag)
        out.flush()
        os.fsync(out.fileno())


def _decrypt(source: Path, passphrase: str, plain_path: Path | None) -> None:
    """인증 태그까지 확인한다. plain_path 가 없으면 확인만 한다."""
    size = source.stat().st_size
    with open(source, "rb") as f:
        raw = f.readline(_HEADER_MAX)
        try:
            doc = json.loads(raw)
            sc = doc["scrypt"]
            alg, suite = FORMATS[doc["format"]]  # 모르는 판이면 KeyError
            if doc["alg"] != alg or set(doc) != {"format", "alg", "scrypt", "salt", "nonce"}:
                raise ValueError
            if not suite.check_params(sc):
                raise ValueError
            salt, nonce = base64.b64decode(doc["salt"], validate=True), base64.b64decode(doc["nonce"], validate=True)
            if len(salt) != 16 or len(nonce) != 12 or not raw.endswith(b"\n"):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            raise DbBackupError("DB 백업 파일 형식이 아닙니다.") from None
        left = size - len(raw) - _TAG
        if left <= 0:
            raise DbBackupError("DB 백업 파일이 손상되었습니다.")
        dec = suite.stream(suite.key(passphrase, salt, sc), nonce, decrypt=True)
        dec.authenticate_additional_data(raw[:-1])
        out = open(plain_path, "xb") if plain_path else None
        try:
            while left:
                chunk = f.read(min(_CHUNK, left))
                if not chunk:
                    raise DbBackupError("DB 백업 파일이 손상되었습니다.")
                left -= len(chunk)
                data = dec.update(chunk)
                if out:
                    out.write(data)
            try:
                tail = dec.finalize_with_tag(f.read(_TAG))
            except (InvalidTag, ValueError):
                raise DbBackupError("암호가 틀렸거나 파일이 손상되었습니다.") from None
            if out:
                out.write(tail)
        finally:
            if out:
                out.close()


def _extract(payload: Path, dest: Path) -> None:
    """들어 있어도 되는 것만 푼다: wiki.sqlite3 와 uploads 아래의 일반 파일 · 폴더."""
    with tarfile.open(payload, "r:gz") as tar:
        for m in tar:
            allowed = (m.name == "wiki.sqlite3" and m.isreg()) or \
                      ((m.name == "uploads" or m.name.startswith("uploads/")) and (m.isreg() or m.isdir()))
            if not allowed or ".." in Path(m.name).parts:
                raise DbBackupError("DB 백업 파일 내용이 올바르지 않습니다.")
            tar.extract(m, dest, filter="data")
    if not (dest / "wiki.sqlite3").is_file():
        raise DbBackupError("DB 백업 파일에 DB 가 없습니다.")
    (dest / "uploads").mkdir(exist_ok=True)


def export_db(settings: Settings, target: Path, passphrase: str, at: datetime) -> tuple[Path, int]:
    """스냅샷 → 암호 파일. 다 쓰고 다시 열어 확인한 뒤에야 제 이름을 준다. (스냅샷 폴더, 파일 크기)"""
    snapshot = jobs.run_backup(settings, at)
    _ensure_no_plain_secret(snapshot)
    need = _tree_size(snapshot)
    if shutil.disk_usage(target.parent).free < need + 10 * 1024 * 1024:
        raise DbBackupError(f"저장할 곳의 공간이 부족합니다 (필요 약 {need // (1024 * 1024) + 10}MB).", 6)
    tmp = target.with_name(f".{target.name}.{secrets.token_hex(4)}.tmp")
    try:
        _seal(snapshot, tmp, passphrase)
        _decrypt(tmp, passphrase, None)
        if target.exists():
            raise DbBackupError(f"이미 있는 파일입니다: {target}", 2)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    return snapshot, target.stat().st_size


def _check_restored(settings: Settings, db: Path, at: datetime, uploads: Path) -> None:
    """지금 키로 이 DB 를 쓸 수 있는지 — 안 되면 지금 데이터를 건드리기 전에 멈춘다."""
    conn0 = sqlite3.connect(db)
    try:
        ok = conn0.execute("PRAGMA integrity_check").fetchone()[0]
    except sqlite3.DatabaseError:
        ok = "not a database"
    finally:
        conn0.close()
    if ok != "ok":
        raise DbBackupError("백업 안의 DB 가 손상되었습니다.")
    migrate(db)
    conn = connect(db)
    try:
        audit.prepare(settings, conn, at)
        if audit.verify_chain(conn) is not None:
            raise DbBackupError("백업 안의 감사 로그 사슬이 끊겨 있습니다.", 6)
        passwords.prepare(settings, conn)
        secret_store.prepare(settings, conn, at, uploads)
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
    except (audit.AuditKeyError, passwords.PepperKeyError, secret_store.SecretStoreError) as exc:
        raise DbBackupError(f"{exc} (키가 이 DB 의 것인지 확인하세요. scripts/keys.sh import)", 6) from None
    finally:
        conn.close()


def import_db(settings: Settings, source: Path, passphrase: str, at: datetime) -> str:
    """확인을 모두 통과한 뒤에만 지금 데이터를 바꾼다. 돌려주는 값: 옛 데이터에 붙인 시각."""
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    stamp = at.strftime("%Y%m%d%H%M%S")
    work = settings.data_dir / f".restore-{stamp}-{secrets.token_hex(3)}"
    work.mkdir(mode=0o700)
    old_db, old_up = settings.db_path.parent, settings.uploads_dir
    keep_db = old_db.with_name(f"{old_db.name}.before-restore-{stamp}")
    keep_up = old_up.with_name(f"{old_up.name}.before-restore-{stamp}")
    moved: list[tuple[Path, Path]] = []
    try:
        payload = work / "payload.tar.gz"
        _decrypt(source, passphrase, payload)
        extracted = work / "x"
        extracted.mkdir()
        try:
            _extract(payload, extracted)
        except (tarfile.TarError, OSError, EOFError):
            raise DbBackupError("DB 백업 파일 내용이 올바르지 않습니다.") from None
        payload.unlink()
        new_db = work / "db"
        new_db.mkdir(mode=0o700)
        os.replace(extracted / "wiki.sqlite3", new_db / settings.db_path.name)
        os.chmod(new_db / settings.db_path.name, 0o600)
        # 업로드 파일도 백업 안의 것으로 본다 — 키 파일이 없으면 새 키를 만들지 않고 멈추게
        _check_restored(settings, new_db / settings.db_path.name, at, extracted / "uploads")
        for live, keep in ((old_db, keep_db), (old_up, keep_up)):
            if live.exists():
                os.rename(live, keep)
                moved.append((keep, live))
        os.rename(new_db, old_db)
        moved.append((old_db, work / "failed-db"))
        os.rename(extracted / "uploads", old_up)
    except BaseException:
        for src, dst in reversed(moved):  # 바꾸다 실패하면 원래대로
            if src.exists():
                os.rename(src, dst)
        raise
    finally:
        shutil.rmtree(work, ignore_errors=True)
    conn = connect(settings.db_path)
    try:
        audit.prepare(settings, conn, at)
        audit.reset_anchor(conn)  # 일부러 옛 DB 로 바꿨다 — 닻을 맞추지 않으면 다음 기동이 '끝부분 잘림' 으로 본다 (L3)
        with tx(conn):
            audit.append(conn, at=at, action="backup.restore", target_type="backup", target_id=source.name,
                         detail={"kept": stamp if moved else None, "os_user": os.environ.get("USER")})
    finally:
        conn.close()
    return stamp
