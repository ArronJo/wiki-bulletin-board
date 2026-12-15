"""장기 미사용 (FR-86-1 표시 · FR-86-2 자동 잠금).

미사용 기간은 '마지막 로그인(없으면 만든 날)' 과 '관리자가 다시 살린 때(reactivated_at)' 중 늦은 때부터 센다.
- 표시 기간(시스템 설정 inactive_days, 기본 INACTIVE_AFTER)이 지나면 사용자 관리 화면에 표시만 한다
- 잠금 기간(시스템 설정 dormant_lock_days, 기본 DORMANT_LOCK_AFTER)이 지나면 잠근다 — 주기 작업(jobs.run_cleanup)이 돌고, 그 사이에 로그인하려 하면 로그인이 잠근다
- primary-owner 는 잠그지 않는다 — 하나뿐인 최고 관리자가 잠기면 화면으로 풀 사람이 없다 (로그인 실패 잠금과 같은 예외)
- 삭제된 사용자 · 이미 잠긴 사용자는 건드리지 않는다
"""
from __future__ import annotations

import sqlite3
from datetime import datetime

from . import audit, sessions
from .db import iso, parse_iso
from datetime import timedelta

from . import account_policy


def idle_since(r: sqlite3.Row) -> datetime:
    base = parse_iso(r["last_login_at"] or r["created_at"])
    if r["reactivated_at"]:
        base = max(base, parse_iso(r["reactivated_at"]))
    return base


def inactive(r: sqlite3.Row, at: datetime, after: timedelta) -> bool:
    """after — account_policy.period(conn, "inactive_days")"""
    return not r["deleted_at"] and idle_since(r) <= at - after


def should_lock(r: sqlite3.Row, at: datetime, after: timedelta) -> bool:
    """after — account_policy.period(conn, "dormant_lock_days")"""
    return (not r["deleted_at"] and not r["locked_at"] and r["role"] != "primary-owner"
            and idle_since(r) <= at - after)


def lock(conn: sqlite3.Connection, r: sqlite3.Row, at: datetime, ip: str | None = None) -> None:
    """트랜잭션 안에서 부른다. 잠그고 세션을 끊고 감사 로그를 남긴다"""
    conn.execute("UPDATE users SET locked_at = ?, lock_reason = 'dormant' WHERE id = ? AND locked_at IS NULL",
                 (iso(at), r["id"]))
    sessions.delete_all_for_user(conn, r["id"])
    audit.append(conn, at=at, action="auth.lock", target_type="user", target_id=r["id"],
                 detail={"reason": "dormant", "idle_since": iso(idle_since(r))}, client_ip=ip)


def lock_all(conn: sqlite3.Connection, at: datetime) -> int:
    """트랜잭션 안에서 부른다. 잠근 사람 수"""
    rows = conn.execute("SELECT * FROM users WHERE deleted_at IS NULL AND locked_at IS NULL AND role != 'primary-owner'").fetchall()
    after = account_policy.period(conn, "dormant_lock_days")
    n = 0
    for r in rows:
        if should_lock(r, at, after):
            lock(conn, r, at)
            n += 1
    return n


def would_lock(conn: sqlite3.Connection, at: datetime, after: timedelta) -> int:
    """잠금 기간을 after 로 바꾸면 다음 정리 · 로그인 때 바로 잠길 사람 수 (지금 잠기지 않은 사람만)"""
    rows = conn.execute("SELECT * FROM users WHERE deleted_at IS NULL AND locked_at IS NULL AND role != 'primary-owner'").fetchall()
    return sum(1 for r in rows if should_lock(r, at, after))
