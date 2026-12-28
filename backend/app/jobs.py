"""백그라운드 작업 (docs/design/03. 아키텍처.md §5) — 휴지통 비우기 · 세션 정리 · 백업.

서버가 1대(NFR-11)라 작업이 겹쳐 돌 일이 없다. 각 작업은 여러 번 돌려도 결과가 같다.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from . import audit, backup_policy, dormant, image_store, trash
from .config import Settings
from .db import connect, iso, tx
from .policy import JOB_INTERVAL, ORPHAN_FILE_MIN_AGE, SESSION_IDLE_TIMEOUT, SESSION_MAX_LIFETIME
from .retention import retention

log = logging.getLogger("wiki.jobs")

BACKUP_PREFIX = "wiki-backup-"
_STAMP = "%Y%m%dT%H%M%SZ"


def run_cleanup(settings: Settings, at: datetime) -> dict:
    conn = connect(settings.db_path)
    try:
        keep = retention(conn)  # 시스템 설정 보관 일수 (FR-168)
        purged = trash.purge_expired(conn, settings.uploads_dir, at - keep, at)
        from . import files_api  # 순환 import 를 피한다
        files_purged = files_api.purge_deleted(conn, settings.uploads_dir, at - keep, at)
        from . import signup_api  # 순환 import 를 피한다 (signup_api → system_api)
        signup_expired = signup_api.expire_stale(conn, at)  # 오래 처리되지 않은 가입 요청 (보안 점검 F30)
        orphans = trash.orphan_files(conn, settings.uploads_dir, at - ORPHAN_FILE_MIN_AGE)
        with tx(conn):
            dormant_locked = dormant.lock_all(conn, at)  # 장기 미사용 자동 잠금 (FR-86-2)
            n = conn.execute("DELETE FROM sessions WHERE last_seen_at < ?", (iso(at - SESSION_IDLE_TIMEOUT),)).rowcount
            # 밀려 끊긴 세션 기록 — 최대 수명이 지나면 그 쿠키는 어차피 만료다 (FR-158)
            conn.execute("DELETE FROM sessions_replaced WHERE replaced_at < ?", (iso(at - SESSION_MAX_LIFETIME),))
            # 만료 · 사용 · 폐기된 최초 등록 토큰은 남겨도 쓸모가 없다
            conn.execute("DELETE FROM setup_tokens WHERE expires_at < ? OR used_at IS NOT NULL OR revoked_at IS NOT NULL",
                         (iso(at),))
        from . import data_jobs  # 순환 import 를 피한다 (data_jobs → project_io → pages_api)
        exports = data_jobs.prune(settings, conn, at)
        return {"purged": len(purged), "files_purged": files_purged, "signup_expired": signup_expired, "orphan_files": len(orphans), "sessions": n, "export_files": exports,
                "dormant_locked": dormant_locked}
    finally:
        conn.close()


def backup_root(settings: Settings) -> Path:
    """지금 백업을 두는 폴더 — 백업 기본 폴더 + 시스템 설정 backup_subdir (backup_policy.backup_dir)."""
    return _read(settings, lambda c: backup_policy.backup_dir(settings, c))


def run_backup(settings: Settings, at: datetime) -> Path:
    """DB 온라인 백업 + 이미지 폴더 복사 → backups/wiki-backup-<UTC시각>/ (NFR-12).

    임시 폴더에 다 만든 뒤 이름을 바꾼다 — 중간에 멈춘 백업이 완성본처럼 보이지 않게.
    """
    root = backup_root(settings)
    # 백업에는 DB 평문 사본이 들어간다 — 부른 쪽의 umask(CLI · 스크립트는 보통 022)에 맡기지 않고 이 PC 의 다른 계정이
    # 읽지 못하게 만든다. 서버 기동 때의 권한 정리(main.py)는 기동 전에 만든 백업을 막지 못한다 (보안 점검 F39)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(root, 0o700)
    name = BACKUP_PREFIX + at.strftime(_STAMP)
    final = root / name
    tmp = root / (".tmp-" + name)
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(mode=0o700)
    src = connect(settings.db_path)
    try:
        dst = sqlite3.connect(tmp / "wiki.sqlite3")
        try:
            src.backup(dst)
            ok = dst.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            dst.close()
        if ok != "ok":
            raise RuntimeError(f"백업본 무결성 검사 실패: {ok}")
        try:
            shutil.copytree(settings.uploads_dir, tmp / "uploads")
        except shutil.Error as exc:  # 복사 중 페이지 이동으로 파일 자리가 바뀌었을 수 있다. 아래에서 DB 기준으로 채운다
            log.warning("backup copy reported %s file(s); checking against DB", len(exc.args[0]))
            for _src, dst, _why in exc.args[0]:  # 쓰다 만 파일을 '있는 것' 으로 세지 않게 지운다 — 아래에서 다시 복사한다
                if os.path.isfile(dst):
                    os.unlink(dst)
        snapshot = sqlite3.connect(tmp / "wiki.sqlite3")
        try:
            image_store.backfill(snapshot, settings.uploads_dir, tmp / "uploads")
        finally:
            snapshot.close()
        if final.exists():
            shutil.rmtree(final)
        tmp.rename(final)
        with tx(src):
            audit.append(src, at=at, action="backup.done", target_type="backup", target_id=name)
    except BaseException as exc:
        shutil.rmtree(tmp, ignore_errors=True)
        with tx(src):
            audit.append(src, at=at, action="backup.fail", target_type="backup", target_id=name,
                         detail={"error": type(exc).__name__})
        raise
    finally:
        src.close()
    return final


def _read(settings: Settings, fn):
    """시스템 설정 값 하나를 읽는다 (backup_policy). 정기 작업은 요청 밖이라 연결을 따로 연다."""
    conn = connect(settings.db_path)
    try:
        return fn(conn)
    finally:
        conn.close()


def prune_backups(settings: Settings, at: datetime) -> list[str]:
    """보관 기간(시스템 설정 backup_retention_days)이 지난 백업을 지운다. 자동 삭제(backup_auto_prune)가 꺼져 있으면 지우지 않는다.
    가장 새 백업 하나는 기간이 지나도 남긴다 — 백업이 계속 실패하는 동안 마지막 복구 수단까지 지우지 않게.
    지난번에 멈춘 임시 폴더는 설정과 상관없이 지운다 (완성본이 아니다)."""
    removed: list[str] = []
    root = backup_root(settings)
    if not root.exists():
        return removed
    keep = _read(settings, lambda c: backup_policy.retention(c) if backup_policy.auto_prune(c) else None)
    newest = (backups(settings) or [(None,)])[-1][0]
    for d in root.iterdir():
        if d.is_dir() and d.name.startswith(".tmp-" + BACKUP_PREFIX):
            shutil.rmtree(d, ignore_errors=True)  # 지난번에 멈춘 백업
            continue
        if keep is None or d.name == newest or not (d.is_dir() and d.name.startswith(BACKUP_PREFIX)):
            continue
        made = _made(d.name)
        if made is not None and at - made > keep:
            shutil.rmtree(d)
            removed.append(d.name)
    return removed


def _made(name: str) -> datetime | None:
    try:
        return datetime.strptime(name[len(BACKUP_PREFIX):], _STAMP).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def backups(settings: Settings) -> list[tuple[str, datetime]]:
    """완성된 백업 (이름, 만든 때) — 오래된 것부터."""
    root = backup_root(settings)
    if not root.exists():
        return []
    out = [(d.name, m) for d in root.iterdir()
           if d.is_dir() and d.name.startswith(BACKUP_PREFIX) and (m := _made(d.name)) is not None]
    return sorted(out, key=lambda x: x[1])


def backup_bytes(settings: Settings) -> int:
    """백업 폴더 전체 크기 (화면 안내용)."""
    root = backup_root(settings)
    if not root.exists():
        return 0
    # 이 폴더의 백업만 센다 — 하위 경로를 바꿨으면 다른 백업 폴더가 이 안에 있을 수 있다
    return sum(f.stat().st_size for d in root.iterdir() if d.is_dir() and d.name.startswith(BACKUP_PREFIX)
               for f in d.rglob("*") if f.is_file() and not f.is_symlink())


def last_backup_at(settings: Settings) -> datetime | None:
    found = backups(settings)
    return found[-1][1] if found else None


async def run_forever(settings: Settings, clock) -> None:
    """주기마다 작업을 돈다. 한 작업이 실패해도 다음 회차는 돈다 — 실패는 로그와 감사 로그에 남는다.
    백업은 '마지막 백업 + 주기(시스템 설정)' 가 지났으면 한다. 돌 때마다 설정과 백업 폴더를 다시 읽으므로
    화면에서 주기를 바꾸면 재기동 없이 바로 맞춰지고, 손으로 백업(wiki-admin.sh backup)해도 그때부터 센다."""
    next_cleanup = clock()
    retry_at: datetime | None = None  # 백업이 실패했으면 이때까지 다시 하지 않는다 (30초마다 되풀이하지 않게)
    while True:
        now = clock()
        if now >= next_cleanup:
            try:
                log.info("cleanup %s", await asyncio.to_thread(run_cleanup, settings, now))
                # 보관 기간을 줄였거나 자동 삭제를 켰을 때 다음 백업(최대 주기만큼 뒤)까지 기다리지 않게 정리 때도 지운다
                pruned = await asyncio.to_thread(prune_backups, settings, now)
                if pruned:
                    log.info("backup pruned %d", len(pruned))
            except Exception:
                log.exception("cleanup failed")
            next_cleanup = now + JOB_INTERVAL
        try:
            every = await asyncio.to_thread(_read, settings, backup_policy.interval)
            last = await asyncio.to_thread(last_backup_at, settings)
            due = last is None or now >= last + every
        except Exception:
            log.exception("backup schedule check failed")
            due = False
        if due and (retry_at is None or now >= retry_at):
            try:
                path = await asyncio.to_thread(run_backup, settings, now)
                removed = await asyncio.to_thread(prune_backups, settings, now)
                log.info("backup done %s (pruned %d)", path, len(removed))
                retry_at = None
            except Exception:
                log.exception("backup failed")
                retry_at = now + min(every, JOB_INTERVAL)
        await asyncio.sleep(30)
