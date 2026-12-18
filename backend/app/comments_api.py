"""페이지 댓글 · 답글 (2026-11-21 요청자 지시).

| 할 일 | 누가 |
|---|---|
| 읽기 | 그 페이지를 볼 수 있는 사람 |
| 쓰기 · 답글 | 읽을 수 있는 사람. 단 남의 개인 스페이스는 primary-owner 도 읽기만 (privacy.py) |
| 고치기 | 쓴 사람 |
| 지우기 | 쓴 사람, 관리자 (남의 개인 스페이스는 제외) |

- 답글은 한 단계만이다 — 최상위 댓글에만 달린다.
- 답글이 남은 댓글을 지우면 내용을 비우고 자리만 남긴다. 마지막 답글이 지워지면 그 자리도 지운다.
- 감사 로그에는 댓글 번호 · 페이지 번호만 남긴다 — 내용은 남기지 않는다.
"""

from __future__ import annotations

import sqlite3
import unicodedata
from datetime import datetime, timedelta
from typing import Mapping

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from . import audit, privacy
from .db import iso, tx
from .deps import client_ip, get_conn, now
from .errors import ApiError
from .pages_api import load_page
from .policy import COMMENT_LIST_MAX, COMMENT_MAX_CHARS, COMMENT_USER_PER_MINUTE
from .sessions import CurrentUser, current_user

router = APIRouter(prefix="/api")

_SELECT = """SELECT c.*, u.display_name AS author_name, u.deleted_at AS author_deleted_at
             FROM page_comments c JOIN users u ON u.id = c.author_id"""


class CommentBody(BaseModel):
    body: str


class NewCommentBody(CommentBody):
    parent_id: int | None = None


def _clean(text: str) -> str:
    t = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n").strip()
    if not 1 <= len(t) <= COMMENT_MAX_CHARS:
        raise ApiError(400, "INVALID_COMMENT", "댓글은 1~{max}자여야 합니다.", params={"max": COMMENT_MAX_CHARS})
    if any((ord(c) < 32 and c not in "\n\t") or ord(c) == 127 for c in t):
        raise ApiError(400, "INVALID_COMMENT", "댓글에 쓸 수 없는 문자가 있습니다.")
    return t


def _can_write(user: CurrentUser, page: Mapping) -> bool:
    return not privacy.is_others_personal(user, page["personal_of"])


def _can_edit(user: CurrentUser, page: Mapping, c: Mapping) -> bool:
    return _can_write(user, page) and c["author_id"] == user.id


def _can_delete(user: CurrentUser, page: Mapping, c: Mapping) -> bool:
    return _can_write(user, page) and (c["author_id"] == user.id or user.is_admin)


def _item(user: CurrentUser, page: Mapping, c: Mapping, replies: list[dict] | None = None) -> dict:
    base = {"id": c["id"], "parent_id": c["parent_id"], "created_at": c["created_at"], "replies": replies or []}
    if c["deleted_at"]:  # 자리만 남은 댓글 — 내용 · 작성자를 내보내지 않는다
        return base | {"body": "", "deleted": True, "author": None, "updated_at": None, "can_edit": False, "can_delete": False}
    return base | {
        "body": c["body"],
        "deleted": False,
        "author": {"id": c["author_id"], "name": c["author_name"], "deleted": c["author_deleted_at"] is not None},
        "source_author": c["source_author"],  # 가져온 파일에 적힌 값 — 표시용 (D-67)
        "updated_at": c["updated_at"],
        "can_edit": _can_edit(user, page, c),
        "can_delete": _can_delete(user, page, c),
    }


def _load(conn: sqlite3.Connection, comment_id: int, user: CurrentUser) -> tuple[sqlite3.Row, sqlite3.Row]:
    c = conn.execute(_SELECT + " WHERE c.id = ?", (comment_id,)).fetchone()
    if c is None or c["deleted_at"]:
        raise ApiError(404, "COMMENT_NOT_FOUND", "댓글을 찾을 수 없습니다.")
    return c, load_page(conn, c["page_id"], viewer=user)  # 못 보는 · 지워진 · 잠긴 페이지의 댓글은 여기서 막힌다


def _ensure_parent(conn: sqlite3.Connection, parent_id: int, page_id: int) -> None:
    parent = conn.execute("SELECT page_id, parent_id, deleted_at FROM page_comments WHERE id = ?", (parent_id,)).fetchone()
    if parent is None or parent["page_id"] != page_id or parent["deleted_at"]:
        raise ApiError(404, "COMMENT_NOT_FOUND", "답글을 달 댓글을 찾을 수 없습니다.")
    if parent["parent_id"] is not None:
        raise ApiError(400, "INVALID_PARENT", "답글에는 다시 답글을 달 수 없습니다.")


def _audit(conn: sqlite3.Connection, request: Request, user: CurrentUser, at: datetime, action: str,
           comment_id: int, page_id: int) -> None:
    audit.append(conn, at=at, action=action, actor_user_id=user.id, actor_login_id=user.login_id,
                 target_type="comment", target_id=comment_id, detail={"page_id": page_id},
                 client_ip=client_ip(request))


@router.get("/pages/{page_id}/comments")
def list_comments(page_id: int, request: Request, user: CurrentUser = Depends(current_user),
                  conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    p = load_page(conn, page_id, viewer=user)
    if privacy.is_others_personal(user, p["personal_of"]):  # 페이지 열람과 같이 남의 개인 글을 본 기록을 남긴다 (FR-145)
        with tx(conn):
            audit.append(conn, at=at, action="comment.view_private", actor_user_id=user.id, actor_login_id=user.login_id,
                         target_type="page", target_id=page_id, detail={"owner_user_id": p["personal_of"]},
                         client_ip=client_ip(request))
    # 최근 COMMENT_LIST_MAX 개만 (6차 F40) — 넘는 오래된 댓글 · 그 답글은 보내지 않는다
    rows = conn.execute(_SELECT + " WHERE c.page_id = ? ORDER BY c.id DESC LIMIT ?", (page_id, COMMENT_LIST_MAX)).fetchall()[::-1]
    replies: dict[int, list[dict]] = {}
    for c in rows:
        if c["parent_id"] is not None:
            replies.setdefault(c["parent_id"], []).append(_item(user, p, c))
    items = [_item(user, p, c, replies.get(c["id"])) for c in rows if c["parent_id"] is None]
    return {"items": items, "total": sum(1 for c in rows if not c["deleted_at"]),
            "can_comment": _can_write(user, p), "max_chars": COMMENT_MAX_CHARS}


@router.post("/pages/{page_id}/comments")
def create_comment(page_id: int, body: NewCommentBody, request: Request, user: CurrentUser = Depends(current_user),
                   conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    text = _clean(body.body)
    with tx(conn):
        p = load_page(conn, page_id, viewer=user)
        if not _can_write(user, p):
            raise ApiError(403, "FORBIDDEN", "이 페이지에는 댓글을 쓸 수 없습니다.")
        recent = conn.execute("SELECT COUNT(*) FROM page_comments WHERE author_id = ? AND created_at > ?",
                              (user.id, iso(at - timedelta(minutes=1)))).fetchone()[0]
        if recent >= COMMENT_USER_PER_MINUTE:  # 6차 F40
            raise ApiError(429, "COMMENT_LIMIT", "댓글을 너무 빨리 쓰고 있습니다. 잠시 뒤 다시 시도하세요.")
        if body.parent_id is not None:
            _ensure_parent(conn, body.parent_id, page_id)
        cur = conn.execute("INSERT INTO page_comments (page_id, parent_id, author_id, body, created_at) VALUES (?, ?, ?, ?, ?)",
                           (page_id, body.parent_id, user.id, text, iso(at)))
        _audit(conn, request, user, at, "comment.create", cur.lastrowid, page_id)
        c = conn.execute(_SELECT + " WHERE c.id = ?", (cur.lastrowid,)).fetchone()
        return _item(user, p, c)


@router.put("/comments/{comment_id}")
def update_comment(comment_id: int, body: CommentBody, request: Request, user: CurrentUser = Depends(current_user),
                   conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    text = _clean(body.body)
    with tx(conn):
        c, p = _load(conn, comment_id, user)
        if not _can_edit(user, p, c):
            raise ApiError(403, "FORBIDDEN", "내가 쓴 댓글만 고칠 수 있습니다.")
        conn.execute("UPDATE page_comments SET body = ?, updated_at = ? WHERE id = ?", (text, iso(at), comment_id))
        _audit(conn, request, user, at, "comment.update", comment_id, c["page_id"])
        c = conn.execute(_SELECT + " WHERE c.id = ?", (comment_id,)).fetchone()
        return _item(user, p, c)


@router.delete("/comments/{comment_id}")
def delete_comment(comment_id: int, request: Request, user: CurrentUser = Depends(current_user),
                   conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    with tx(conn):
        c, p = _load(conn, comment_id, user)
        if not _can_delete(user, p, c):
            raise ApiError(403, "FORBIDDEN", "이 댓글을 지울 권한이 없습니다.")
        has_replies = conn.execute("SELECT 1 FROM page_comments WHERE parent_id = ? LIMIT 1", (comment_id,)).fetchone()
        if has_replies:
            conn.execute("UPDATE page_comments SET body = '', deleted_at = ? WHERE id = ?", (iso(at), comment_id))
        else:
            conn.execute("DELETE FROM page_comments WHERE id = ?", (comment_id,))
            if c["parent_id"] is not None:  # 자리만 남은 댓글의 마지막 답글이었으면 그 자리도 지운다
                conn.execute(
                    """DELETE FROM page_comments WHERE id = ? AND deleted_at IS NOT NULL
                       AND NOT EXISTS (SELECT 1 FROM page_comments r WHERE r.parent_id = ?)""",
                    (c["parent_id"], c["parent_id"]),
                )
        _audit(conn, request, user, at, "comment.delete", comment_id, c["page_id"])
    return {"ok": True}
