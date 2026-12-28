"""사용자 관리 (docs/design/05. API 명세.md §2-8, FR-81~86).

대상 범위 (docs/design/01 §3-9 표):
  owner         → member 만
  primary-owner → owner · member
  primary-owner 는 누구도 삭제 · 초기화할 수 없다 (본인 포함)
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

from . import account_policy, audit, dormant, privacy, sessions, trash
from .auth_api import _check_display_name, _check_login_id, open_for_user
from .db import iso, tx
from .deps import client_ip, get_conn, now
from .errors import ApiError
from .pages_api import load_page
from .passwords import generate_temp_password, hasher
from .policy import ADMIN_RESET_WATCH, TEMP_PASSWORD_TTL
from .password_transport import Envelope
from .sessions import CurrentUser, admin_user

router = APIRouter(prefix="/api/admin")

MANAGEABLE = {"primary-owner": {"owner", "member"}, "owner": {"member"}}


def can_manage_user(actor: CurrentUser, target_role: str) -> bool:
    return target_role in MANAGEABLE.get(actor.role, set())


def _load_user(conn: sqlite3.Connection, user_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        raise ApiError(404, "USER_NOT_FOUND", "사용자를 찾을 수 없습니다.")
    return row


def _managed(actor: CurrentUser, row: sqlite3.Row) -> sqlite3.Row:
    if row["deleted_at"]:
        raise ApiError(409, "USER_DELETED", "이미 삭제된 사용자입니다.")
    if not can_manage_user(actor, row["role"]):
        raise ApiError(403, "FORBIDDEN", "이 사용자를 관리할 권한이 없습니다.")
    return row


def issue_temp_password(at: datetime) -> tuple[str, str, str]:
    """(임시 비밀번호, 해시, 만료 시각). 평문은 응답으로 한 번만 돌려주고 어디에도 저장하지 않는다 (FR-64)."""
    pw = generate_temp_password()
    return pw, hasher.hash(pw), iso(at + TEMP_PASSWORD_TTL)


def apply_temp_password(conn: sqlite3.Connection, user_id: int, at: datetime, issued: tuple[str, str, str]) -> tuple[str, str]:
    """한 사람의 비밀번호를 임시 비밀번호로 바꾼다 — (임시 비밀번호, 만료 시각). 쓰기 트랜잭션 안에서 부른다.
    issued 는 트랜잭션을 열기 전에 issue_temp_password 로 만든다 — 느린 해시를 안에서 하면 그동안 다른 모든 요청이 기다린다.
    초기화 · 잠금 해제 · 일괄 초기화 · 비상 CLI 가 모두 이것을 쓴다 (규칙을 한 곳에):
    첫 로그인 때 바꾸게 하고, 유출 표시 · 실패 횟수 · 잠금을 지우고, 장기 미사용 기간을 다시 세고(FR-86-2), 모든 세션을 끊는다"""
    temp, temp_hash, expires = issued
    conn.execute(
        """UPDATE users SET password_hash = ?, must_change_password = 1, temp_password_expires_at = ?, password_breached_at = NULL,
           failed_login_count = 0, locked_at = NULL, lock_reason = NULL, login_retry_after = NULL,
           reactivated_at = ?,
           admin_reset_at = CASE WHEN admin_reset_at IS NOT NULL AND admin_reset_at > ? THEN admin_reset_at ELSE ? END
           WHERE id = ?""",
        # admin_reset_at — 발급 뒤 개인 스페이스 열람을 기록한다 (2차 F17). 지켜보는 기간 안에 다시 초기화하면 처음 시각을 둔다 —
        # 새 시각으로 덮으면 그 사이의 열람이 알림에서 빠져, 두 번 초기화해 흔적을 숨길 수 있었다 (6차 F18)
        (temp_hash, expires, iso(at), iso(at - ADMIN_RESET_WATCH), iso(at), user_id),
    )
    sessions.delete_all_for_user(conn, user_id)
    return temp, expires


def _no_store(response: Response) -> None:
    # 임시 비밀번호가 든 응답 — 브라우저 · 프록시가 저장하지 않게
    response.headers["Cache-Control"] = "no-store"


def _status(r: sqlite3.Row) -> str:
    if r["deleted_at"]:
        return "deleted"
    if r["locked_at"]:
        return "dormant" if r["lock_reason"] == "dormant" else "locked"
    if r["must_change_password"]:
        return "temp_password"
    return "active"


@router.get("/users")
def list_users(include_deleted: bool = False, user: CurrentUser = Depends(admin_user),
               conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    rows = conn.execute(
        """SELECT u.*, (SELECT COUNT(*) FROM pages p WHERE p.author_id = u.id AND p.deleted_at IS NULL
                          AND p.project_id IN (""" + privacy.LISTED_SQL + """)) AS page_count
           FROM users u ORDER BY u.deleted_at IS NOT NULL, u.id""",
        (user.id,),  # 남의 개인 스페이스 글은 세지 않는다 (FR-145)
    ).fetchall()
    inactive_after = account_policy.period(conn, "inactive_days")
    return [
        {"id": r["id"], "login_id": r["login_id"], "display_name": r["display_name"], "role": r["role"],
         "status": _status(r), "created_at": r["created_at"], "page_count": r["page_count"],
         "last_login_at": r["last_login_at"], "inactive": dormant.inactive(r, at, inactive_after),
         "failed_login_count": r["failed_login_count"],  # 잠김 까닭 표시 — 비밀번호 N회 오류
         "temp_password_expires_at": r["temp_password_expires_at"] if r["must_change_password"] else None,
         "can_manage": not r["deleted_at"] and can_manage_user(user, r["role"])}
        for r in rows if include_deleted or not r["deleted_at"]
    ]


class CreateUserBody(BaseModel):
    login_id: str
    display_name: str
    role: Literal["owner", "member"]


@router.post("/users")
def create_user(body: CreateUserBody, request: Request, response: Response, user: CurrentUser = Depends(admin_user),
                conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    login_id = body.login_id.strip().lower()
    _check_login_id(login_id)
    name = _check_display_name(body.display_name)
    if not can_manage_user(user, body.role):
        raise ApiError(403, "FORBIDDEN", "이 역할의 사용자를 만들 권한이 없습니다.")
    temp, temp_hash, expires = issue_temp_password(at)  # 트랜잭션 밖 (느린 연산)
    with tx(conn):
        if conn.execute("SELECT 1 FROM users WHERE login_id = ?", (login_id,)).fetchone():
            # 삭제된 사용자의 아이디도 다시 쓰지 않는다 (docs/design/04 §3-1)
            raise ApiError(409, "LOGIN_ID_TAKEN", "이미 쓰였던 아이디입니다.")
        cur = conn.execute(
            """INSERT INTO users (login_id, display_name, role, password_hash, must_change_password,
                                 temp_password_expires_at, created_at, created_by)
               VALUES (?, ?, ?, ?, 1, ?, ?, ?)""",
            (login_id, name, body.role, temp_hash, expires, iso(at), user.id),
        )
        audit.append(conn, at=at, action="user.create", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="user", target_id=cur.lastrowid,
                     detail={"login_id": login_id, "role": body.role, "temp_password_expires_at": expires},
                     client_ip=client_ip(request))
    _no_store(response)
    return {"id": cur.lastrowid, "temp_password": temp, "temp_password_expires_at": expires}


@router.delete("/users/{user_id}")
def delete_user(user_id: int, request: Request, posts: Literal["delete", "keep"],
                user: CurrentUser = Depends(admin_user), conn: sqlite3.Connection = Depends(get_conn),
                at: datetime = Depends(now)):
    with tx(conn):
        target = _managed(user, _load_user(conn, user_id))
        conn.execute("UPDATE users SET deleted_at = ?, deleted_by = ? WHERE id = ?", (iso(at), user.id, user_id))
        sessions.delete_all_for_user(conn, user_id)
        trashed: list[int] = []
        if posts == "delete":
            # 그 사람의 글만 휴지통으로. 아래에 있는 남의 글은 올린다 (FR-42-3 과 같은 규칙)
            while True:
                row = conn.execute(
                    """SELECT * FROM pages WHERE author_id = ? AND deleted_at IS NULL
                       ORDER BY (parent_id IS NOT NULL), id LIMIT 1""",
                    (user_id,),
                ).fetchone()
                if row is None:
                    break
                r = trash.trash(conn, row, "delete", user_id, False, at, deleted_by=user.id)
                trashed += r["trashed"]
        audit.append(conn, at=at, action="user.delete", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="user", target_id=user_id,
                     detail={"login_id": target["login_id"], "posts": posts, "trashed_page_ids": trashed},
                     client_ip=client_ip(request))
    return {"trashed_page_ids": trashed}


@router.post("/users/{user_id}/reset-password")
def reset_password(user_id: int, request: Request, response: Response, user: CurrentUser = Depends(admin_user),
                   conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    issued = issue_temp_password(at)
    with tx(conn):
        _managed(user, _load_user(conn, user_id))
        temp, expires = apply_temp_password(conn, user_id, at, issued)
        audit.append(conn, at=at, action="user.password_reset", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="user", target_id=user_id, detail={"temp_password_expires_at": expires},
                     client_ip=client_ip(request))
    _no_store(response)
    return {"temp_password": temp, "temp_password_expires_at": expires}


def _primary_owner(user: CurrentUser = Depends(admin_user)) -> CurrentUser:
    from .signup_api import primary_owner  # 함수 안 — signup_api 가 이 모듈을 먼저 읽는다 (순환 import)
    return primary_owner(user)


class ResetAllBody(BaseModel):
    password_envelope: Envelope  # {password} 를 담은 봉투 (FR-134) — 실행 전 본인 재확인


@router.post("/users/reset-all-passwords")
def reset_all_passwords(body: ResetAllBody, request: Request, response: Response, user: CurrentUser = Depends(_primary_owner),
                        conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    """비밀번호 일괄 초기화 (2026-12-09 요청자 지시) — 유출 대응용. 삭제되지 않은 모든 계정(실행하는 본인은 빼고)에
    임시 비밀번호를 발급하고 모두 로그아웃시킨다. primary-owner 만, 비밀번호를 다시 확인한 뒤에.
    임시 비밀번호는 응답으로 한 번만 돌려주고 어디에도 저장하지 않는다. 사람마다 user.password_reset, 전체에 user.password_reset_all"""
    from .auth_api import confirm_password  # 순환 import 를 피한다
    password = open_for_user(request, body.password_envelope, "reauth", user, at)["password"]
    ip = client_ip(request)
    confirm_password(conn, user, password, at, ip, "user.password_reset_all_fail")
    ready = {r["id"]: issue_temp_password(at) for r in conn.execute("SELECT id FROM users WHERE deleted_at IS NULL AND id <> ?", (user.id,)).fetchall()}
    issued = []
    with tx(conn):
        rows = conn.execute("""SELECT id, login_id, display_name, role FROM users
                               WHERE deleted_at IS NULL AND id <> ? ORDER BY login_id""", (user.id,)).fetchall()
        for r in rows:
            temp, expires = apply_temp_password(conn, r["id"], at, ready.get(r["id"]) or issue_temp_password(at))  # 그 사이 생긴 계정
            audit.append(conn, at=at, action="user.password_reset", actor_user_id=user.id, actor_login_id=user.login_id,
                         target_type="user", target_id=r["id"], detail={"temp_password_expires_at": expires, "bulk": True},
                         client_ip=ip)
            issued.append({"login_id": r["login_id"], "display_name": r["display_name"], "role": r["role"], "temp_password": temp})
        audit.append(conn, at=at, action="user.password_reset_all", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="user", detail={"count": len(issued)}, client_ip=ip)
    _no_store(response)
    return {"users": issued, "temp_password_expires_at": iso(at + TEMP_PASSWORD_TTL)}


@router.post("/users/{user_id}/unlock")
def unlock(user_id: int, request: Request, response: Response, user: CurrentUser = Depends(admin_user),
           conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    """잠금 해제. 잠긴 계정은 까닭과 상관없이 임시 비밀번호를 함께 발급한다 (연속 실패: 2026-12-09, 장기 미사용 포함:
    2026-12-10 요청자 결정, 보안 점검 F5 · 2차 F1). 잠긴 동안 누군가 비밀번호를 알아냈을 수 있다 — 그대로 두고 풀면
    그 사람이 바로 들어온다. 잠기지 않은 계정은 비밀번호를 건드리지 않는다"""
    issued = issue_temp_password(at)
    with tx(conn):
        target = _load_user(conn, user_id)
        _managed(user, target)
        failures = bool(target["locked_at"])  # 잠기지 않은 계정은 비밀번호를 건드리지 않는다
        if failures:
            temp, expires = apply_temp_password(conn, user_id, at, issued)
        else:
            conn.execute("""UPDATE users SET failed_login_count = 0, locked_at = NULL, lock_reason = NULL, login_retry_after = NULL,
                            reactivated_at = ? WHERE id = ?""", (iso(at), user_id))  # 미사용 기간을 다시 센다 (FR-86-2)
        audit.append(conn, at=at, action="user.unlock", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="user", target_id=user_id, client_ip=client_ip(request),
                     detail={"temp_password_expires_at": expires} if failures else None)
    if not failures:
        return {"ok": True}
    _no_store(response)
    return {"ok": True, "temp_password": temp, "temp_password_expires_at": expires}


@router.get("/users/{user_id}/pages")
def user_pages(user_id: int, user: CurrentUser = Depends(admin_user), conn: sqlite3.Connection = Depends(get_conn)):
    target = _load_user(conn, user_id)
    rows = conn.execute(
        """SELECT id, title, updated_at, parent_id FROM pages WHERE author_id = ? AND deleted_at IS NULL
             AND project_id IN (""" + privacy.LISTED_SQL + """) ORDER BY updated_at DESC""",
        (user_id, user.id),  # 남의 개인 스페이스 글은 목록에 없다 (FR-145)
    ).fetchall()
    return {
        "user": {"id": target["id"], "login_id": target["login_id"], "display_name": target["display_name"],
                 "deleted": bool(target["deleted_at"])},
        "pages": [dict(r) for r in rows],
    }


class BulkDeleteBody(BaseModel):
    page_ids: list[int]


@router.post("/pages/bulk-delete")
def bulk_delete(body: BulkDeleteBody, request: Request, user: CurrentUser = Depends(admin_user),
                conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    done: list[int] = []
    with tx(conn):
        for pid in dict.fromkeys(body.page_ids):  # 순서 유지 · 중복 제거
            row = conn.execute("SELECT deleted_at FROM pages WHERE id = ?", (pid,)).fetchone()
            if row is None or row["deleted_at"]:
                continue
            p = load_page(conn, pid, viewer=user)
            if privacy.is_others_personal(user, p["personal_of"]):
                raise ApiError(403, "FORBIDDEN", "다른 사람의 개인 스페이스 페이지는 지울 수 없습니다.")
            trash.trash(conn, p, "keep", user.id, True, at)  # 각 글의 하위는 올린다 (docs/design/05 §2-8)
            done.append(pid)
        audit.append(conn, at=at, action="page.bulk_delete", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="page", detail={"page_ids": done}, client_ip=client_ip(request))
    return {"deleted": done}
