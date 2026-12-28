"""DB 에 넣는 비밀값의 암호화 (FR-148-2, D-66). 암호 구현은 이 파일에만 둔다 — KCMVP 모듈로 바꿀 때 경계.

| 항목 | 값 |
|---|---|
| 알고리즘 | AES-256-GCM (cryptography 패키지), 논스 12바이트 |
| 키 | DB 밖 파일 `secret-store.key` (기본 ~/.config/wiki-bulletin-board/, 권한 600). DB · 백업만 유출되면 값을 못 읽는다 |
| 저장 형식 | `enc:v1:<논스 base64>:<암호문 base64>` |
| 묶는 값(AAD) | 형식 + 설정 이름 — 다른 설정 칸으로 옮겨 붙이면 열리지 않는다 |

키가 없거나 DB 의 값과 맞지 않으면 기동하지 않는다 (조용히 평문으로 돌아가지 않게).

업로드 파일 암호화 (2026-12-04 요청자 지시) — 이미지 · 첨부 파일 · 타임라인 문서를 디스크에 암호문으로 둔다 (file_store.py 가 부른다).

| 항목 | 값 |
|---|---|
| 알고리즘 | AES-256-GCM, 논스 12바이트 — 파일 하나를 한 번에 (업로드 상한 policy.UPLOAD_MAX_BYTES 10MB 라 나눠 암호화하지 않는다) |
| 키 | 위 `secret-store.key` 에서 HKDF-SHA384(info `wiki-file-store-v2`, 2판 — 2026-12-17 CNSA 2.0. 1판은 HKDF-SHA256)로 따로 뽑은 키 — 키 파일을 늘리지 않으면서 용도를 나눈다. 키 백업(scripts/keys.sh)은 그대로 |
| 파일 형식 | `WKF1`(4바이트) + 논스(12) + 암호문 + 인증 태그(16) |
| 묶는 값(AAD) | `WKF1` — 파일 이름은 묶지 않는다 (페이지 복제 · 백업이 암호문을 그대로 복사해 다른 이름으로 쓴다) |
| 위변조 | 인증 태그가 맞지 않으면 열지 않는다 (FileSealError) |

알고리즘 교체 (2026-12-09 요청자 지시) — 비밀값 · 업로드 파일 모두 '판(version)' 으로 관리한다.

| 할 일 | 하는 법 |
|---|---|
| 새 알고리즘 넣기 | `SECRET_SUITES` · `FILE_SUITES` 에 새 판 번호로 구현을 하나 더하고 `SECRET_CURRENT` · `FILE_CURRENT` 를 그 번호로 올린다 |
| 읽기 | 저장된 값의 판 번호(`enc:v<n>:` · `WKF<n>`)를 보고 그 판의 구현으로 연다. 표에 없는 판이면 열지 않는다 |
| 쓰기 | 언제나 지금 판(CURRENT)으로 쓴다 |
| 옛 판 옮기기 | 기동할 때 옛 판 값 · 파일을 열어 지금 판으로 다시 쓴다 (prepare · file_store.seal_existing). 다 옮긴 판은 표에서 지워도 된다 |
"""

from __future__ import annotations

import base64
import binascii
import re
import secrets
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Iterator

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import audit, key_backup, keygen, keyring_file
from .config import Settings
from .db import iso, tx

PREFIX = "enc:v"  # 비밀값 저장 형식의 머리 — enc:v<판>:… (1번 키) · enc:v<판>k<키 버전>:… (2번 키부터)
_VALUE_RE = re.compile(r"^enc:v([1-9][0-9]{0,3})(?:k([1-9][0-9]{0,3}))?:(.*)$", re.S)
_KEY_BYTES = keygen.KEY_BYTES
SECRET_SETTINGS = ("google_maps_key",)  # 암호화해 저장하는 system_settings 키
_KEYRING_NOTE = "DB 비밀값 · 업로드 파일 키 (D-66). 옛 버전은 옮기기가 끝난 뒤 retire-secret-key 로 지운다. 따로 보관할 것"


class SecretStoreError(RuntimeError):
    """화면 · 로그에 그대로 보여 줄 수 있는 한 줄 사유 (값은 넣지 않는다)."""


FILE_MAGIC_BASE = b"WKF"  # 업로드 파일 머리 (1번 키) — WKF + 판 한 글자 (WKF1). 4바이트
FILE_MAGIC_KEYED = b"WKK"  # 2번 키부터 — WKK + 판 한 글자 + 키 버전 1바이트 (WKK1\x02). 5바이트
_LOOKUP_INFO = b"wiki-breach-lookup-v1"  # 옛 조회 키 (HKDF-SHA256) — 이미 저장된 조회 해시를 찾을 때만
_LOOKUP_INFO_V2 = b"wiki-breach-lookup-v2"  # 지금 조회 키 (HKDF-SHA384, 2026-12-17)
_NONCE = 12


class _AesGcm:
    """판 하나의 구현 — AES-256-GCM. 비밀값 · 파일이 같은 꼴로 쓴다. 새 알고리즘도 이 꼴(derive · seal · open)을 맞춘다"""

    def __init__(self, info: bytes | None, kdf_hash: type[hashes.HashAlgorithm] = hashes.SHA384) -> None:
        self.info = info  # None 이면 비밀값 키를 그대로 쓴다 (1판 비밀값 — 처음부터 그렇게 저장했다)
        self.kdf_hash = kdf_hash

    def derive(self, master: bytes) -> bytes:
        if self.info is None:
            return master
        return HKDF(algorithm=self.kdf_hash(), length=_KEY_BYTES, salt=None, info=self.info).derive(master)

    def seal(self, key: bytes, data: bytes, aad: bytes) -> tuple[bytes, bytes]:
        nonce = secrets.token_bytes(_NONCE)
        return nonce, AESGCM(key).encrypt(nonce, data, aad)

    def open(self, key: bytes, nonce: bytes, ct: bytes, aad: bytes) -> bytes:
        return AESGCM(key).decrypt(nonce, ct, aad)


# 판 번호 → (구현, AAD 에 넣는 표시). 새 알고리즘은 아래에 판을 더하고 CURRENT 를 올린다 — 옛 판은 옮긴 뒤 지운다
SECRET_SUITES: dict[int, tuple[_AesGcm, str]] = {1: (_AesGcm(None), "wiki-secret-v1")}
SECRET_CURRENT = 1
# 1판 — HKDF-SHA256 (옛 파일을 열 때만, 기동 때 2판으로 다시 쓴다). 2판 — HKDF-SHA384 (CNSA 2.0, 2026-12-17)
FILE_SUITES: dict[int, _AesGcm] = {1: _AesGcm(b"wiki-file-store-v1", hashes.SHA256), 2: _AesGcm(b"wiki-file-store-v2")}
FILE_CURRENT = 2
# 키 버전은 키 파일(secret-store.key, 키 묶음 — keyring_file.py)이 정한다. 가장 큰 버전이 지금 키 (2026-12-09 요청자 지시)


def secret_slot(stored: str) -> tuple[int, int] | None:
    """저장된 비밀값의 (판, 키 버전). 암호화된 값이 아니면 None."""
    m = _VALUE_RE.match(stored)
    return (int(m.group(1)), int(m.group(2) or 1)) if m else None


def secret_version(stored: str) -> int | None:
    """저장된 비밀값의 판 번호. 암호화된 값이 아니면 None."""
    slot = secret_slot(stored)
    return slot[0] if slot else None


def file_slot(blob: bytes) -> tuple[int, int] | None:
    """업로드 파일의 (판, 키 버전). 암호화된 파일이 아니면 None (평문). 머리 5바이트면 충분하다"""
    if len(blob) >= 4 and blob[:3] == FILE_MAGIC_BASE and blob[3:4].isdigit() and blob[3:4] != b"0":
        return int(blob[3:4]), 1
    if len(blob) >= 5 and blob[:3] == FILE_MAGIC_KEYED and blob[3:4].isdigit() and blob[3:4] != b"0" and blob[4] >= 2:
        return int(blob[3:4]), blob[4]
    return None


def file_version(blob: bytes) -> int | None:
    """업로드 파일의 판 번호. 암호화된 파일이 아니면 None (평문)."""
    slot = file_slot(blob)
    return slot[0] if slot else None


def _file_magic(v: int, k: int) -> bytes:
    return FILE_MAGIC_BASE + str(v).encode() if k == 1 else FILE_MAGIC_KEYED + str(v).encode() + bytes([k])


def _keyring(keys: bytes | dict[int, bytes]) -> dict[int, bytes]:
    ring = {1: keys} if isinstance(keys, bytes) else dict(keys)
    if not ring or any(len(k) != _KEY_BYTES for k in ring.values()):
        raise SecretStoreError("비밀값 키의 길이가 맞지 않습니다.")
    return ring


class FileSealError(ValueError):
    """업로드 파일을 열 수 없다 — 암호화되어 있지 않거나, 키가 다르거나, 내용이 바뀌었다."""


class FileBox:
    """업로드 파일 암호화. (판, 키 버전)마다 키를 비밀값 키에서 따로 뽑는다 (SecretBox.file_box)."""

    def __init__(self, master: bytes | dict[int, bytes]) -> None:
        ring = _keyring(master)
        self.current_key = max(ring)
        self._keys = {(v, k): suite.derive(m) for v, suite in FILE_SUITES.items() for k, m in ring.items()}

    @staticmethod
    def head_size() -> int:
        return 5  # 머리를 읽을 때 이만큼 읽는다 (file_store.seal_existing)

    def is_sealed(self, data: bytes) -> bool:
        """이 서버가 열 수 있는 판 · 키로 암호화된 파일인가. 모르는 판 · 키는 아니다로 본다 — 열 때 거절한다"""
        return file_slot(data) in self._keys

    def is_current(self, data: bytes) -> bool:
        """지금 판 · 지금 키로 암호화된 파일인가 — 아니면 기동 때 다시 쓴다 (file_store.seal_existing)"""
        return file_slot(data) == (FILE_CURRENT, self.current_key)

    def seal(self, data: bytes) -> bytes:
        magic = _file_magic(FILE_CURRENT, self.current_key)
        nonce, ct = FILE_SUITES[FILE_CURRENT].seal(self._keys[(FILE_CURRENT, self.current_key)], data, magic)
        return magic + nonce + ct

    def open(self, blob: bytes) -> bytes:
        slot = file_slot(blob)
        if slot is None:
            raise FileSealError("암호화되어 있지 않은 파일입니다.")
        if slot not in self._keys:
            raise FileSealError(f"이 서버가 모르는 판 · 키(판 {slot[0]}, 키 {slot[1]})로 암호화된 파일입니다.")
        magic = _file_magic(*slot)
        head = len(magic)
        try:
            return FILE_SUITES[slot[0]].open(self._keys[slot], blob[head:head + _NONCE], blob[head + _NONCE:], magic)
        except InvalidTag:
            raise FileSealError("파일을 열 수 없습니다 — 키가 다르거나 내용이 바뀌었습니다.") from None


class SecretBox:
    def __init__(self, keys: bytes | dict[int, bytes]) -> None:
        self._keys = _keyring(keys)
        self.current_key = max(self._keys)

    def file_box(self) -> FileBox:
        """업로드 파일용 — 같은 키를 두 용도로 쓰지 않게 판 · 키마다 HKDF 로 따로 뽑는다 (FileBox)."""
        return FileBox(self._keys)

    def lookup_key(self) -> bytes:
        """개인별 유출 항목 조회의 HMAC 키 (breach_notice_api.py) — 같은 키를 여러 용도로 쓰지 않게 HKDF 로 따로 뽑는다.
        언제나 가장 낮은 키 버전에서 뽑는다 — 저장된 조회 해시는 식별값을 저장하지 않아 새 키로 다시 만들 수 없다.
        그래서 그 키 버전은 유출 안내 대상자가 남아 있는 동안 지울 수 없다 (retire_key)"""
        return HKDF(algorithm=hashes.SHA384(), length=_KEY_BYTES, salt=None, info=_LOOKUP_INFO_V2).derive(self._keys[min(self._keys)])

    def legacy_lookup_key(self) -> bytes:
        """옛 조회 키 (HKDF-SHA256) — 2026-12-17 전에 저장한 조회 해시는 식별값이 없어 새 키로 다시 만들 수 없다. 찾을 때만 쓴다"""
        return HKDF(algorithm=hashes.SHA256(), length=_KEY_BYTES, salt=None, info=_LOOKUP_INFO).derive(self._keys[min(self._keys)])

    def protect(self, name: str, value: str) -> str:
        """지금 판(SECRET_CURRENT) · 지금 키로 암호화한다."""
        suite, label = SECRET_SUITES[SECRET_CURRENT]
        k = self.current_key
        nonce, ct = suite.seal(suite.derive(self._keys[k]), value.encode("utf-8"), f"{label}|{name}".encode())
        tag = f"{SECRET_CURRENT}" if k == 1 else f"{SECRET_CURRENT}k{k}"
        return f"{PREFIX}{tag}:{base64.b64encode(nonce).decode()}:{base64.b64encode(ct).decode()}"

    def is_current(self, stored: str) -> bool:
        return secret_slot(stored) == (SECRET_CURRENT, self.current_key)

    def open(self, name: str, stored: str) -> str:
        """저장된 판 · 키 버전의 구현으로 연다."""
        m = _VALUE_RE.match(stored)
        if m is None:
            raise SecretStoreError(f"{name} 값이 암호화되어 있지 않습니다.")
        v, k = int(m.group(1)), int(m.group(2) or 1)
        if v not in SECRET_SUITES:
            raise SecretStoreError(f"{name} 값이 이 서버가 모르는 판({v})으로 암호화되어 있습니다.")
        if k not in self._keys:
            raise SecretStoreError(f"{name} 값의 키 버전({k})이 키 파일에 없습니다. 보관해 둔 키 백업을 되살리세요 (scripts/keys.sh import).")
        suite, label = SECRET_SUITES[v]
        try:
            nonce, ct = (base64.b64decode(x, validate=True) for x in m.group(3).split(":"))
            return suite.open(suite.derive(self._keys[k]), nonce, ct, f"{label}|{name}".encode()).decode("utf-8")
        except (InvalidTag, ValueError, binascii.Error, UnicodeDecodeError):
            raise SecretStoreError(f"{name} 값을 열 수 없습니다. 비밀값 키(secret-store.key)가 이 DB 의 것인지 확인하세요.") from None


def _read_keys(path: Path) -> dict[int, bytes]:
    try:
        return keyring_file.read(path, _KEY_BYTES)
    except keyring_file.KeyringError:
        raise SecretStoreError(f"비밀값 키 파일 형식이 맞지 않습니다: {path}") from None


def rotate_key(settings: Settings) -> tuple[int, int]:
    """비밀값 키에 새 버전을 더한다 (CLI rotate-secret-key). 다음 기동 때 비밀값 · 업로드 파일을 새 키로 다시 암호화한다."""
    try:
        return keyring_file.add_version(settings.secret_key_path, _KEY_BYTES, bytes.fromhex(keygen.secret_store_key()), _KEYRING_NOTE)
    except keyring_file.KeyringError as exc:
        raise SecretStoreError(str(exc)) from None


def _upload_slots(uploads: Path) -> Iterator[tuple[int, int]]:
    """암호화된 업로드 파일마다 (판, 키 버전). 머리만 읽는다."""
    for f in uploads.rglob("*") if uploads.exists() else ():
        if f.is_file() and not f.is_symlink() and not f.name.startswith("."):
            with f.open("rb") as fh:
                slot = file_slot(fh.read(5))
            if slot:
                yield slot


def key_usage(settings: Settings, conn: sqlite3.Connection) -> dict[int, dict[str, int]]:
    """키 버전별로 아직 쓰는 비밀값 · 업로드 파일 수, 유출 안내 조회 해시 수 (CLI secret-key-status · retire-secret-key)."""
    ring = _read_keys(settings.secret_key_path)
    use = {k: {"secrets": 0, "files": 0, "lookup": 0} for k in ring}
    marks = ",".join("?" * len(SECRET_SETTINGS))
    for (value,) in conn.execute(f"SELECT value FROM system_settings WHERE key IN ({marks}) AND value <> ''", SECRET_SETTINGS):
        slot = secret_slot(value)
        if slot:
            use.setdefault(slot[1], {"secrets": 0, "files": 0, "lookup": 0})["secrets"] += 1
    for slot in _upload_slots(settings.uploads_dir):
        use.setdefault(slot[1], {"secrets": 0, "files": 0, "lookup": 0})["files"] += 1
    if conn.execute("SELECT name FROM sqlite_master WHERE name = 'breach_notice_subjects'").fetchone():
        n = conn.execute("SELECT COUNT(*) FROM breach_notice_subjects").fetchone()[0]
        use.setdefault(min(ring), {"secrets": 0, "files": 0, "lookup": 0})["lookup"] = n
    return use


def retire_key(settings: Settings, conn: sqlite3.Connection, version: int) -> None:
    """아무것도 쓰지 않는 옛 키 버전을 지운다. 지금 키 · 아직 쓰이는 키는 지우지 않는다."""
    ring = _read_keys(settings.secret_key_path)
    if version not in ring:
        raise SecretStoreError(f"비밀값 키 파일에 버전 {version} 이 없습니다")
    if version == max(ring):
        raise SecretStoreError(f"버전 {version} 은 지금 키라 지울 수 없습니다. 먼저 rotate-secret-key 후 서버를 다시 시작하세요")
    u = key_usage(settings, conn).get(version, {})
    if any(u.values()):
        raise SecretStoreError(f"버전 {version} 을 아직 씁니다 — 비밀값 {u['secrets']}건 · 업로드 파일 {u['files']}개 · "
                               f"유출 안내 조회 {u['lookup']}건. 서버를 다시 시작하면 비밀값 · 파일은 새 키로 옮겨진다 "
                               f"(유출 안내 조회는 옮길 수 없어, 안내를 지운 뒤에만 지울 수 있다)")
    keyring_file.write(settings.secret_key_path, {k: v for k, v in ring.items() if k != version}, _KEYRING_NOTE)


def prepare(settings: Settings, conn: sqlite3.Connection, at: datetime, uploads: Path | None = None) -> tuple[SecretBox, str]:
    """키를 읽고(없으면 만들고) 저장된 값을 확인한다. 남아 있는 평문은 암호화하고 DB 파일에서도 지운다.
    uploads — 이 DB 의 업로드 폴더 (없으면 지금 쓰는 폴더. 복원 확인은 백업 안의 폴더를 준다)"""
    path = settings.secret_key_path
    uploads = uploads or settings.uploads_dir
    marks = ",".join("?" * len(SECRET_SETTINGS))
    rows = conn.execute(f"SELECT key, value FROM system_settings WHERE key IN ({marks}) AND value <> ''", SECRET_SETTINGS).fetchall()
    sealed = [r for r in rows if secret_version(r["value"]) is not None]
    plain = [r for r in rows if secret_version(r["value"]) is None]
    created = False
    if not path.is_file():
        if sealed:
            raise SecretStoreError(f"암호화된 비밀값이 있는데 키 파일이 없습니다: {path} (scripts/keys.sh import 로 들여오세요)")
        # 새 키를 만들면 이미 암호화된 업로드 파일을 영영 열 수 없고, 새로 올린 파일과 키가 섞인다
        if next(_upload_slots(uploads), None) is not None:
            raise SecretStoreError(f"암호화된 업로드 파일이 있는데 키 파일이 없습니다: {path} (scripts/keys.sh import 로 들여오세요. "
                                   f"키 백업이 없으면 그 파일들은 열 수 없습니다 — {uploads} 폴더를 다른 곳으로 옮긴 뒤 다시 시작하세요)")
        key_backup.write_secret(path, (keygen.secret_store_key() + "\n").encode())
        created = True
    box = SecretBox(_read_keys(path))
    old = []
    for r in sealed:
        value = box.open(r["key"], r["value"])
        if not box.is_current(r["value"]):
            old.append((r["key"], value, secret_slot(r["value"])))
    if old:
        # 옛 판 · 옛 키 → 지금 판 · 지금 키 (알고리즘 · 키 교체). 옛 암호문은 지운 자리를 덮어 DB 파일에 남지 않게 한다
        conn.execute("PRAGMA secure_delete = ON")
        with tx(conn):
            for name, value, v in old:
                conn.execute("UPDATE system_settings SET value = ? WHERE key = ?", (box.protect(name, value), name))
                audit.append(conn, at=at, action="system.secret_reencrypt", target_type="setting", target_id=name,
                             detail={"key": name, "from": v[0], "to": SECRET_CURRENT, "from_key": v[1], "to_key": box.current_key})
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
    if plain:
        # secure_delete: 지운 자리를 0 으로 덮는다. 없으면 옛 평문이 DB 파일의 빈 공간 · WAL 에 남는다
        conn.execute("PRAGMA secure_delete = ON")
        with tx(conn):
            for r in plain:
                conn.execute("UPDATE system_settings SET value = ? WHERE key = ?", (box.protect(r["key"], r["value"]), r["key"]))
                audit.append(conn, at=at, action="system.secret_encrypt", target_type="setting", target_id=r["key"],
                             detail={"key": r["key"], "hint": r["value"][-4:], "at": iso(at)})
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
    return box, (f"v{SECRET_CURRENT} · file v{FILE_CURRENT} · key v{box.current_key} {path}{' (새로 만듦)' if created else ''} · "
                 f"암호화 {len(sealed) + len(plain)}건 · 이번에 바꿈 {len(plain)}건 · 판 옮김 {len(old)}건")
