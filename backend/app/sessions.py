"""로그인 세션 (docs/design/03. 아키텍처.md §3).

쿠키에는 무작위 세션 ID 만, DB 에는 그 SHA-256 만 둔다.
한 사람 한 세션 (FR-158): 로그인하면 그 사람의 다른 세션을 끊는다(replace_others). 끊긴 쿠키로 오면 SESSION_REPLACED.
세션에는 로그인한 기기의 접속 주소 · 브라우저 정보를 함께 둔다 (디바이스 관리, FR-159).
"""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime

from fastapi import Depends, Request, Response

from . import audit
from .db import iso, parse_iso, tx
from .deps import get_conn, now
from .errors import ApiError
from .policy import SESSION_IDLE_TIMEOUT, SESSION_MAX_LIFETIME

COOKIE_NAME = "wiki_session"


@dataclass(frozen=True)
class CurrentUser:
    id: int
    login_id: str
    display_name: str
    role: str
    must_change_password: bool    # 임시 비밀번호이거나 로그인 때 유출로 확인됐다 — 어느 쪽이든 바꾸기 전에는 막는다
    session_hash: str
    session_expires_at: datetime  # 로그인 후 최대 유지 시간이 끝나는 때 (미사용 로그아웃과 별개)
    idle_expires_at: datetime     # 지금부터 아무 요청이 없으면 미사용 로그아웃되는 때
    locale: str | None = None     # 사용자가 고른 화면 언어 (schema_036). None 이면 브라우저 언어를 따른다
    password_breached: bool = False  # 로그인 때 유출된 비밀번호로 확인됐다 (schema_045, password_breach_login)

    @property
    def is_admin(self) -> bool:
        return self.role in ("primary-owner", "owner")


def _hash(session_id: str) -> str:
    return hashlib.sha256(session_id.encode("ascii", "ignore")).hexdigest()


def create(conn: sqlite3.Connection, user_id: int, at: datetime, ip: str | None = None) -> str:
    """새 세션 ID 를 만들어 돌려준다. 호출자가 트랜잭션을 연다.
    브라우저 정보는 감사 로그와 같은 곳(요청마다 미들웨어가 넣는 값)에서 읽는다."""
    sid = secrets.token_urlsafe(32)
    conn.execute(
        """INSERT INTO sessions (id_hash, user_id, created_at, last_seen_at, client_ip, user_agent, ua_platform_version)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (_hash(sid), user_id, iso(at), iso(at), ip, audit.current_user_agent.get(), audit.current_platform_version.get()),
    )
    return sid


def replace_others(conn: sqlite3.Connection, user_id: int, at: datetime) -> list[str]:
    """한 사람 한 세션 (FR-158) — 이 사용자의 세션을 모두 끊고, 끊긴 쿠키로 다시 오면 알려 주려고 해시를 남긴다.
    새 세션을 만들기 전에 부른다. 끊은 세션의 해시 목록을 돌려준다 (공동 편집 연결도 끊는 데 쓴다). 호출자가 트랜잭션을 연다."""
    gone = [r[0] for r in conn.execute("SELECT id_hash FROM sessions WHERE user_id = ?", (user_id,))]
    for h in gone:
        conn.execute("INSERT OR REPLACE INTO sessions_replaced (id_hash, user_id, replaced_at) VALUES (?, ?, ?)",
                     (h, user_id, iso(at)))
    conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    return gone


def delete_all_for_user(conn: sqlite3.Connection, user_id: int) -> None:
    conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))


def set_cookie(request: Request, response: Response, sid: str) -> None:
    response.set_cookie(
        COOKIE_NAME,
        sid,
        httponly=True,
        samesite="strict",
        secure=request.app.state.settings.cookie_secure,
        path="/",
    )


def clear_cookie(request: Request, response: Response) -> None:
    response.delete_cookie(
        COOKIE_NAME, path="/", httponly=True, samesite="strict",
        secure=request.app.state.settings.cookie_secure,
    )


def _load(request: Request, conn: sqlite3.Connection, at: datetime, touch: bool = True) -> CurrentUser:
    """touch=False 면 마지막 사용 시각을 갱신하지 않는다 — 남은 시간을 보기만 하는 요청이 세션을 연장하지 않게."""
    return load_sid(conn, request.cookies.get(COOKIE_NAME), at, touch)


def load_sid(conn: sqlite3.Connection, sid: str | None, at: datetime, touch: bool = True) -> CurrentUser:
    """쿠키 값으로 세션을 확인한다. 공동 편집 서버가 넘겨 준 쿠키도 이것으로 확인한다."""
    if not sid:
        raise ApiError(401, "LOGIN_REQUIRED", "로그인이 필요합니다.")
    return load_hash(conn, _hash(sid), at, touch)


def load_hash(conn: sqlite3.Connection, h: str, at: datetime, touch: bool = True) -> CurrentUser:
    """세션 해시로 세션을 확인한다. 공동 편집 서버가 열려 있는 연결을 다시 확인할 때는 쿠키 없이 이것을 쓴다 (collab.recheck)."""
    row = conn.execute(
        """SELECT s.created_at, s.last_seen_at, u.id, u.login_id, u.display_name, u.role,
                  u.must_change_password, u.password_breached_at, u.locked_at, u.deleted_at, u.locale
           FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.id_hash = ?""",
        (h,),
    ).fetchone()
    if row is None:
        if conn.execute("SELECT 1 FROM sessions_replaced WHERE id_hash = ?", (h,)).fetchone():
            raise ApiError(401, "SESSION_REPLACED", "다른 기기에서 같은 아이디로 로그인해 이 기기는 로그아웃되었습니다.")
        raise ApiError(401, "LOGIN_REQUIRED", "로그인이 필요합니다.")
    idle = at - parse_iso(row["last_seen_at"]) > SESSION_IDLE_TIMEOUT
    ends = parse_iso(row["created_at"]) + SESSION_MAX_LIFETIME
    too_old = at >= ends
    if idle or too_old or row["locked_at"] or row["deleted_at"]:
        with tx(conn):
            conn.execute("DELETE FROM sessions WHERE id_hash = ?", (h,))
        if idle:
            raise ApiError(401, "SESSION_EXPIRED", "오래 사용하지 않아 로그아웃되었습니다.")
        if too_old:
            raise ApiError(401, "SESSION_MAX_AGE", "로그인 유지 시간이 지나 로그아웃되었습니다.")
        raise ApiError(401, "LOGIN_REQUIRED", "로그인이 필요합니다.")
    seen = parse_iso(row["last_seen_at"])
    if touch:
        with tx(conn):
            conn.execute("UPDATE sessions SET last_seen_at = ? WHERE id_hash = ?", (iso(at), h))
            # 활동 시간 (대시보드 DAU · MAU, schema_039) — 사용자 · 시간마다 한 줄. 같은 시간이면 그대로 (같은 트랜잭션이라 쓰기가 늘지 않는다)
            conn.execute("INSERT OR IGNORE INTO user_activity (user_id, hour) VALUES (?, ?)", (row["id"], iso(at)[:13]))
        seen = at
    return CurrentUser(
        id=row["id"], login_id=row["login_id"], display_name=row["display_name"], role=row["role"],
        must_change_password=bool(row["must_change_password"] or row["password_breached_at"]), session_hash=h,
        session_expires_at=ends, idle_expires_at=seen + SESSION_IDLE_TIMEOUT, locale=row["locale"],
        password_breached=bool(row["password_breached_at"]),
    )


def any_user(
    request: Request, conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)
) -> CurrentUser:
    """로그인만 확인한다. 비밀번호 변경 강제 상태에서도 통과 (05 §1-3 의 허용 목록 전용)."""
    return _load(request, conn, at)


def peek_user(
    request: Request, conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)
) -> CurrentUser:
    """로그인을 확인하되 세션을 연장하지 않는다 (남은 시간 조회 전용)."""
    return _load(request, conn, at, touch=False)


def current_user(user: CurrentUser = Depends(any_user)) -> CurrentUser:
    """일반 API 용. 비밀번호를 바꿔야 하는 상태면 막는다 (FR-64)."""
    if user.must_change_password:
        raise ApiError(403, "PASSWORD_CHANGE_REQUIRED", "비밀번호를 먼저 변경해야 합니다.")
    return user


def admin_user(user: CurrentUser = Depends(current_user)) -> CurrentUser:
    """관리자(primary-owner · owner) 만 (FR-81)."""
    if not user.is_admin:
        raise ApiError(403, "ADMIN_ONLY", "관리자만 쓸 수 있습니다.")
    return user
