"""계정 보안 정책 기간 (2026-12-03 요청자 지시) — 시스템 설정에서 바꾼다. 없으면 policy.py 의 기본값.

| 설정 키 | 기본 (policy.py) | 범위 | 쓰는 곳 |
|---|---|---|---|
| `password_remind_days` | PASSWORD_CHANGE_REMIND_AFTER (90) | PASSWORD_REMIND_RANGE | 비밀번호 변경 안내 (FR-171, auth_api.password_reminder) |
| `inactive_days` | INACTIVE_AFTER (30) | INACTIVE_RANGE | 장기 미사용 표시 (FR-86-1, dormant.inactive) |
| `dormant_lock_days` | DORMANT_LOCK_AFTER (90) | DORMANT_LOCK_RANGE | 장기 미사용 자동 잠금 (FR-86-2, dormant.should_lock) |

- 표시(inactive_days)는 잠금(dormant_lock_days)보다 짧아야 한다 — 바꿀 때 서버가 확인한다 (system_api.write_setting).
- DB 의 값이 범위 밖이면(손으로 고친 경우) 범위 안으로 맞춘다 — 0일이 되어 모두 잠기는 일이 없게 (retention.py 와 같은 규칙).
"""

from __future__ import annotations

import sqlite3
from datetime import timedelta

from .policy import (DORMANT_LOCK_AFTER, DORMANT_LOCK_RANGE, INACTIVE_AFTER, INACTIVE_RANGE, PASSWORD_CHANGE_REMIND_AFTER,
                     PASSWORD_REMIND_RANGE)

KEYS: dict[str, tuple[timedelta, tuple[int, int]]] = {  # 키 → (기본값, (최소, 최대) 일)
    "password_remind_days": (PASSWORD_CHANGE_REMIND_AFTER, PASSWORD_REMIND_RANGE),
    "inactive_days": (INACTIVE_AFTER, INACTIVE_RANGE),
    "dormant_lock_days": (DORMANT_LOCK_AFTER, DORMANT_LOCK_RANGE),
}


def days(conn: sqlite3.Connection, key: str) -> int:
    default, (lo, hi) = KEYS[key]
    row = conn.execute("SELECT value FROM system_settings WHERE key = ?", (key,)).fetchone()
    try:
        n = int(row["value"]) if row else default.days
    except (TypeError, ValueError):
        n = default.days
    return max(lo, min(hi, n))


def period(conn: sqlite3.Connection, key: str) -> timedelta:
    return timedelta(days=days(conn, key))
