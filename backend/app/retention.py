"""휴지통 · 삭제한 파일 보관 기간 (FR-168) — 값은 시스템 설정 trash_retention_days, 없으면 policy.TRASH_RETENTION.

정기 정리(jobs.run_cleanup) · 휴지통 화면의 '영구 삭제 예정' · 파일 관리 화면이 모두 여기서 읽는다.
범위 밖의 값이 DB 에 들어 있어도(손으로 고친 경우) 범위 안으로 맞춘다 — 0일이 되어 모두 지워지는 일이 없게.
"""

from __future__ import annotations

import sqlite3
from datetime import timedelta

from .policy import TRASH_RETENTION, TRASH_RETENTION_MAX_DAYS, TRASH_RETENTION_MIN_DAYS

KEY = "trash_retention_days"


def retention_days(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT value FROM system_settings WHERE key = ?", (KEY,)).fetchone()
    try:
        days = int(row["value"]) if row else TRASH_RETENTION.days
    except (TypeError, ValueError):
        days = TRASH_RETENTION.days
    return max(TRASH_RETENTION_MIN_DAYS, min(TRASH_RETENTION_MAX_DAYS, days))


def retention(conn: sqlite3.Connection) -> timedelta:
    return timedelta(days=retention_days(conn))
