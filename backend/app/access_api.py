"""편집 권한 주고 빼기 · 사용자 고르기 · 페이지 복제 (docs/design/05. API 명세.md §2-9, FR-51-1 ~ 51-4, D-27)."""

from __future__ import annotations

import json
import secrets
import sqlite3
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from . import audit, image_store, privacy
from .access import can_duplicate, can_grant
from .content import clean_body, image_names
from .db import iso, tx
from .deps import client_ip, get_conn, now
from .errors import ApiError
from .pages_api import add_version, ancestors, ensure_title_free, live_children, load_page, renumber
from .policy import TITLE_MAX_LENGTH
from .sessions import CurrentUser, current_user

router = APIRouter(prefix="/api")


# ---------- 사용자 고르기 ----------

@router.get("/users")
def user_directory(user: CurrentUser = Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    """편집 권한을 줄 사람을 고르는 목록. 삭제된 사용자는 뺀다. 아이디 · 이름만 준다."""
    rows = conn.execute(
        "SELECT id, login_id, display_name FROM users WHERE deleted_at IS NULL ORDER BY display_name, login_id"
    ).fetchall()
    return [dict(r) for r in rows]


# ---------- 편집 권한 ----------

def _editors(conn: sqlite3.Connection, page_id: int) -> dict:
    direct = conn.execute(
        """SELECT e.user_id, u.login_id, u.display_name, g.display_name AS granted_by_name, e.granted_at
           FROM page_editors e JOIN users u ON u.id = e.user_id JOIN users g ON g.id = e.granted_by
           WHERE e.page_id = ? AND u.deleted_at IS NULL ORDER BY u.display_name""",
        (page_id,),
    ).fetchall()
    inherited = []
    for a in ancestors(conn, conn.execute("SELECT parent_id FROM pages WHERE id = ?", (page_id,)).fetchone()[0]):
        for r in conn.execute(
            """SELECT e.user_id, u.login_id, u.display_name FROM page_editors e JOIN users u ON u.id = e.user_id
               WHERE e.page_id = ? AND u.deleted_at IS NULL ORDER BY u.display_name""",
            (a["id"],),
        ):
            inherited.append(dict(r) | {"from_page": {"id": a["id"], "title": a["title"]}})
    return {"direct": [dict(r) for r in direct], "inherited": inherited}


@router.get("/pages/{page_id}/editors")
def list_editors(page_id: int, user: CurrentUser = Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    p = load_page(conn, page_id, viewer=user)
    return {"can_grant": can_grant(user, p), "author_id": p["author_id"], **_editors(conn, page_id)}


class GrantBody(BaseModel):
    user_id: int


@router.post("/pages/{page_id}/editors")
def grant_editor(page_id: int, body: GrantBody, request: Request, user: CurrentUser = Depends(current_user),
                 conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    with tx(conn):
        p = load_page(conn, page_id, viewer=user)
        if not can_grant(user, p):
            raise ApiError(403, "FORBIDDEN", "편집 권한은 등록자만 줄 수 있습니다.")
        privacy.ensure_no_grants(p)  # 개인 스페이스는 나만 쓴다 (FR-145)
        target = conn.execute("SELECT id, login_id FROM users WHERE id = ? AND deleted_at IS NULL",
                              (body.user_id,)).fetchone()
        if target is None:
            raise ApiError(404, "USER_NOT_FOUND", "사용자를 찾을 수 없습니다.")
        if target["id"] == p["author_id"]:
            raise ApiError(400, "ALREADY_AUTHOR", "등록자는 이미 편집할 수 있습니다.")
        cur = conn.execute(
            "INSERT OR IGNORE INTO page_editors (page_id, user_id, granted_by, granted_at) VALUES (?, ?, ?, ?)",
            (page_id, target["id"], user.id, iso(at)),
        )
        if cur.rowcount:
            audit.append(conn, at=at, action="page.grant_edit", actor_user_id=user.id, actor_login_id=user.login_id,
                         target_type="page", target_id=page_id,
                         detail={"user_id": target["id"], "login_id": target["login_id"]}, client_ip=client_ip(request))
    return _editors(conn, page_id)


@router.delete("/pages/{page_id}/editors/{user_id}")
def revoke_editor(page_id: int, user_id: int, request: Request, user: CurrentUser = Depends(current_user),
                  conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    with tx(conn):
        p = load_page(conn, page_id, viewer=user)
        if not can_grant(user, p):
            raise ApiError(403, "FORBIDDEN", "편집 권한은 등록자만 뺄 수 있습니다.")
        cur = conn.execute("DELETE FROM page_editors WHERE page_id = ? AND user_id = ?", (page_id, user_id))
        if cur.rowcount:
            audit.append(conn, at=at, action="page.revoke_edit", actor_user_id=user.id, actor_login_id=user.login_id,
                         target_type="page", target_id=page_id, detail={"user_id": user_id},
                         client_ip=client_ip(request))
    return _editors(conn, page_id)


# ---------- 복제 (primary-owner) ----------

COPY_SUFFIX = " (복사본)"


def _copy_title(conn: sqlite3.Connection, title: str, project_id: int) -> str:
    """'제목 (복사본)', 겹치면 '제목 (복사본 2)' … — 같은 제목 금지(FR-04-1)를 지킨다."""
    for n in range(1, 1000):
        suffix = COPY_SUFFIX if n == 1 else f" (복사본 {n})"
        cand = title[: TITLE_MAX_LENGTH - len(suffix)] + suffix
        if conn.execute("SELECT 1 FROM pages WHERE project_id = ? AND lower(title) = lower(?) AND deleted_at IS NULL",
                        (project_id, cand)).fetchone() is None:
            return cand
    raise ApiError(409, "DUPLICATE_TITLE", "복사본 제목을 정하지 못했습니다.")


def _rewrite_images(node: dict, mapping: dict[str, str]) -> None:
    # 이미지 · 지도 캡처 이미지(googleMap.image) — 본문 이미지 목록(content.image_names)과 같은 범위
    key = {"image": "src", "googleMap": "image", "fileAttachment": "src"}.get(node.get("type"))
    if key and (node.get("attrs") or {}).get(key):
        name = node["attrs"][key].rsplit("/", 1)[-1]
        if name in mapping:
            node["attrs"][key] = "/api/images/" + mapping[name]
    for c in node.get("content", []) or []:
        _rewrite_images(c, mapping)


@router.post("/pages/{page_id}/duplicate")
def duplicate_page(page_id: int, request: Request, user: CurrentUser = Depends(current_user),
                   conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    """현재 버전의 제목 · 본문 · 이미지를 새 페이지로 복사한다. 하위 페이지와 편집 권한은 복사하지 않는다.
    새 페이지의 등록자는 복제한 사람 — 원본은 편집하지 못해도 복사본은 편집할 수 있다."""
    if not can_duplicate(user):
        raise ApiError(403, "FORBIDDEN", "복제는 primary-owner 만 할 수 있습니다.")
    uploads = request.app.state.settings.uploads_dir
    copied: list = []
    try:
        with tx(conn):
            p = load_page(conn, page_id, viewer=user)
            if not can_duplicate(user, p):
                raise ApiError(403, "FORBIDDEN", "개인 스페이스의 페이지는 복제할 수 없습니다.")
            body = json.loads(conn.execute("SELECT body_json FROM page_versions WHERE id = ?",
                                           (p["current_version_id"],)).fetchone()[0])
            # 이미지는 원본 페이지에 묶여 있다 (원본이 비워지면 파일도 지워진다). 파일과 행을 새 페이지 몫으로 복사한다
            mapping: dict[str, str] = {}
            sources: dict[str, Path] = {}
            for name in image_names(body):
                img = conn.execute(
                    """SELECT i.page_id, pg.project_id, pr.personal_of FROM images i JOIN pages pg ON pg.id = i.page_id
                       JOIN projects pr ON pr.id = pg.project_id WHERE i.stored_name = ? AND i.deleted_at IS NULL""", (name,)).fetchone()
                # 남의 개인 스페이스 이미지는 공개 페이지의 몫으로 복사하지 않는다 (FR-145)
                if img is None or privacy.is_others_personal(user, img["personal_of"]):
                    continue
                source = image_store.locate(uploads, img["project_id"], img["page_id"], name)
                if source is None:
                    continue
                mapping[name] = f"{secrets.token_urlsafe(24)}.{name.rsplit('.', 1)[-1]}"
                sources[name] = source
            _rewrite_images(body, mapping)
            _, raw, plain = clean_body(body)
            title = _copy_title(conn, p["title"], p["project_id"])
            ensure_title_free(conn, title, p["project_id"])
            siblings = live_children(conn, p["parent_id"], p["project_id"])
            cur = conn.execute(
                """INSERT INTO pages (project_id, parent_id, position, title, author_id, created_at, updated_at, updated_by, width_mode)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (p["project_id"], p["parent_id"], len(siblings), title, user.id, iso(at), iso(at), user.id, p["width_mode"]),
            )
            new_id = cur.lastrowid
            for old, new in mapping.items():
                target = image_store.path_for(uploads, p["project_id"], new_id, new)
                copied.append(target)
                image_store.copy(sources[old], target)
                img = conn.execute("SELECT * FROM images WHERE stored_name = ?", (old,)).fetchone()
                conn.execute(
                    """INSERT INTO images (page_id, stored_name, original_name, mime_type, size_bytes, sha256,
                                           uploaded_at, uploaded_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (new_id, new, img["original_name"], img["mime_type"], img["size_bytes"], img["sha256"], iso(at), user.id),
                )
            # 원본 바로 뒤에 둔다
            at_pos = siblings.index(page_id) + 1 if page_id in siblings else len(siblings)
            siblings.insert(at_pos, new_id)
            renumber(conn, p["parent_id"], siblings)
            add_version(conn, new_id, title, raw, plain, user.id, at)
            audit.append(conn, at=at, action="page.duplicate", actor_user_id=user.id, actor_login_id=user.login_id,
                         target_type="page", target_id=new_id,
                         detail={"from_page_id": page_id, "title": title, "images": len(mapping)},
                         client_ip=client_ip(request))
    except BaseException:
        for f in copied:  # DB 에 못 넣었으면 복사한 파일도 남기지 않는다
            f.unlink(missing_ok=True)
            image_store.prune(uploads, f.parent)
        raise
    return {"id": new_id, "title": title}
