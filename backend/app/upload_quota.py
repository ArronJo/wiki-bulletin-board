"""업로드 상한 — 사람별 용량 · 남은 디스크 하한 (2026-12-10 요청자 결정, 보안 점검 2차 F6).

| 무엇 | 값 | 넘으면 |
|---|---|---|
| 한 사람이 올린 파일 합계 | 시스템 설정 `upload_quota_gb` (기본 · 범위는 policy.py `UPLOAD_QUOTA_*`) | 413 UPLOAD_QUOTA_EXCEEDED |
| 업로드 뒤 데이터 디스크의 남은 공간 | policy.py `UPLOAD_DISK_RESERVE_BYTES` | 507 DISK_FULL |

- 합계는 페이지 이미지(images) + 타임라인 첨부(timeline_files) 중 그 사람이 올린 것. 삭제했어도 영구 삭제 전까지는 디스크에 있으므로 센다.
- 페이지 복제처럼 이미지를 복사하는 것도 복사한 사람의 업로드로 센다 (images.uploaded_by).
- 예전에는 상한이 없어 한 사람이 개인 스페이스에 10MB 파일을 계속 올려 디스크를 채우면 DB 쓰기 · 백업 · 감사 로그까지 멈췄다.
- 관리자의 가져오기(project_io)는 세지 않는다 — 옮겨 오는 사람의 파일이 아니다.
"""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

from .errors import ApiError
from .policy import UPLOAD_DISK_RESERVE_BYTES, UPLOAD_QUOTA_DEFAULT_GB, UPLOAD_QUOTA_RANGE_GB

KEY = "upload_quota_gb"
GB = 1024 ** 3


def quota_gb(conn: sqlite3.Connection) -> int:
    lo, hi = UPLOAD_QUOTA_RANGE_GB
    row = conn.execute("SELECT value FROM system_settings WHERE key = ?", (KEY,)).fetchone()
    try:
        n = int(row["value"]) if row else UPLOAD_QUOTA_DEFAULT_GB
    except (TypeError, ValueError):
        n = UPLOAD_QUOTA_DEFAULT_GB
    return max(lo, min(hi, n))  # 손으로 고친 값도 범위 안으로


def used_bytes(conn: sqlite3.Connection, user_id: int) -> int:
    row = conn.execute(
        """SELECT (SELECT COALESCE(SUM(size_bytes), 0) FROM images WHERE uploaded_by = ?)
                + (SELECT COALESCE(SUM(size_bytes), 0) FROM timeline_files WHERE uploaded_by = ?)""",
        (user_id, user_id)).fetchone()
    return int(row[0])


def check(conn: sqlite3.Connection, uploads_dir: Path, user_id: int, adding: int) -> None:
    """adding 바이트를 더 올려도 되는가. 안 되면 ApiError. 파일을 쓰기 전에 부른다"""
    if adding <= 0:
        return
    probe = uploads_dir if uploads_dir.exists() else uploads_dir.parent
    if shutil.disk_usage(probe).free - adding < UPLOAD_DISK_RESERVE_BYTES:
        raise ApiError(507, "DISK_FULL", "서버 저장 공간이 부족해 파일을 올릴 수 없습니다. 관리자에게 문의하세요.")
    limit = quota_gb(conn)
    if used_bytes(conn, user_id) + adding > limit * GB:
        raise ApiError(413, "UPLOAD_QUOTA_EXCEEDED",
                       "올린 파일이 한 사람당 한도({limit}GB)를 넘습니다. 쓰지 않는 파일을 지우거나 관리자에게 문의하세요.",
                       params={"limit": limit})
