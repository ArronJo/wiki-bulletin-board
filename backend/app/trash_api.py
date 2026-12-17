"""삭제 · 휴지통 API (docs/design/05. API 명세.md §2-3 · 2-7)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from . import audit, image_store, locks, privacy, trash
from .db import parse_iso, tx
from .deps import client_ip, get_conn, now
from .errors import ApiError
from .access import can_manage
from .pages_api import _audit_private_view, _title_detail, ancestors, live_children, load_page
from .retention import retention
from .password_transport import Envelope
from .auth_api import open_for_user
from .sessions import CurrentUser, admin_user, current_user

router = APIRouter(prefix="/api")


def _brief(conn, ids_or_rows) -> list[dict]:
    out = []
    for r in ids_or_rows:
        row = r if isinstance(r, sqlite3.Row) else conn.execute("SELECT * FROM pages WHERE id = ?", (r,)).fetchone()
        name = conn.execute("SELECT display_name FROM users WHERE id = ?", (row["author_id"],)).fetchone()[0]
        out.append({"id": row["id"], "title": row["title"], "author_name": name})
    return out


@router.get("/pages/{page_id}/delete-preview")
def delete_preview(page_id: int, user: CurrentUser = Depends(current_user),
                   conn: sqlite3.Connection = Depends(get_conn)):
    p = load_page(conn, page_id, viewer=user)
    if not can_manage(conn, user, p):
        raise ApiError(403, "FORBIDDEN", "이 페이지를 삭제할 권한이 없습니다.")
    pl = trash.plan(conn, p, "delete", user.id, user.is_admin, actor=user)
    return {
        "has_children": bool(live_children(conn, page_id)),
        "with_children": {
            "trashed": _brief(conn, pl["trashed"]),
            "lifted": _brief(conn, [r for r, _ in pl["lifted"]]),
        },
    }


@router.delete("/pages/{page_id}")
def delete_page(page_id: int, request: Request, children: Literal["delete", "keep"] | None = None,
                user: CurrentUser = Depends(current_user), conn: sqlite3.Connection = Depends(get_conn),
                at: datetime = Depends(now)):
    with tx(conn):
        p = load_page(conn, page_id, viewer=user)
        if not can_manage(conn, user, p):
            raise ApiError(403, "FORBIDDEN", "이 페이지를 삭제할 권한이 없습니다.")
        has_children = bool(live_children(conn, page_id))
        if has_children and children is None:
            raise ApiError(400, "CHILDREN_CHOICE_REQUIRED", "하위 페이지를 함께 지울지 골라야 합니다.")
        result = trash.trash(conn, p, children or "keep", user.id, user.is_admin, at, actor=user)
        audit.append(conn, at=at, action="page.delete", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="page", target_id=page_id,
                     detail={**_title_detail(p["title"], p["personal_of"]), "children": children, **result},
                     client_ip=client_ip(request))
    return result


# ---------- 휴지통 (관리자, FR-44) ----------

TRASH_EXCERPT_CHARS = 300  # 휴지통 줄에 보낼 본문 앞부분 글자 수 (화면은 3줄)

def _batches(conn: sqlite3.Connection, user: CurrentUser, mine: bool) -> list[dict]:
    """휴지통 묶음 목록. mine — 내가 지운 묶음만 (내 휴지통, 2026-11-30 요청자 지시)"""
    rows = conn.execute(
        """SELECT p.delete_batch_id AS batch, MIN(p.deleted_at) AS deleted_at, COUNT(*) AS count,
                  u.display_name AS deleted_by_name
           FROM pages p JOIN users u ON u.id = p.deleted_by
           WHERE p.deleted_at IS NOT NULL AND p.project_id IN (""" + privacy.VIEWABLE_SQL + """)""" +
        (" AND p.deleted_by = ?" if mine else "") + """
           GROUP BY p.delete_batch_id ORDER BY deleted_at DESC""",
        (user.id, user.role, *((user.id,) if mine else ())),  # 남의 개인 스페이스 글은 primary-owner 만 본다 (FR-145)
    ).fetchall()
    out = []
    keep = retention(conn)  # 시스템 설정 보관 일수 (FR-168)
    for r in rows:
        # excerpt — 지운 때의 본문 앞부분 (검색용 글자). 화면이 3줄로 자른다 (최신 업데이트와 같은 방식, recent_api)
        members = conn.execute(
            # 남의 개인 스페이스 글(primary-owner 에게만 보인다)은 본문 앞부분을 보내지 않는다 — 본문은 페이지를
            # 열어야 보이고 그때 감사 로그에 남는다 (FR-145). 목록은 열람 기록 없이 나가므로 제목까지만
            """SELECT p.id, p.title, p.trashed_parent_id,
                      CASE WHEN pr.personal_of IS NULL OR pr.personal_of = ? THEN substr(v.body_text, 1, ?) END AS excerpt
               FROM pages p JOIN projects pr ON pr.id = p.project_id
               LEFT JOIN page_versions v ON v.id = p.current_version_id
               WHERE p.delete_batch_id = ? ORDER BY p.id""", (user.id, TRASH_EXCERPT_CHARS, r["batch"])
        ).fetchall()
        ids = {m["id"] for m in members}
        roots = [m for m in members if m["trashed_parent_id"] not in ids]
        out.append({
            "batch": r["batch"],
            "pages": [{"id": m["id"], "title": m["title"], "excerpt": " ".join((m["excerpt"] or "").split())} for m in roots],
            "count": r["count"],
            "deleted_at": r["deleted_at"],
            "deleted_by_name": r["deleted_by_name"],
            "purge_at": (parse_iso(r["deleted_at"]) + keep).strftime("%Y-%m-%dT%H:%M:%SZ"),
        })
    return out


@router.get("/admin/trash")
def list_trash(user: CurrentUser = Depends(admin_user), conn: sqlite3.Connection = Depends(get_conn)):
    return _batches(conn, user, mine=False)


@router.get("/trash/mine")
def list_my_trash(user: CurrentUser = Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    """내 휴지통 — 내가 지운 묶음. 누구나 (내 것만)"""
    return {"batches": _batches(conn, user, mine=True), "retention_days": retention(conn).days}


@router.get("/admin/trash/pages/{page_id}")
def view_trashed(page_id: int, user: CurrentUser = Depends(admin_user), conn: sqlite3.Connection = Depends(get_conn),
                 at: datetime = Depends(now)):
    p = load_page(conn, page_id, include_deleted=True, viewer=user)
    if not p["deleted_at"]:
        raise ApiError(404, "PAGE_NOT_FOUND", "휴지통에 없는 페이지입니다.")
    body = conn.execute("SELECT body_json FROM page_versions WHERE id = ?", (p["current_version_id"],)).fetchone()
    chain = ancestors(conn, p["trashed_parent_id"])
    # 지운 뒤 부모가 남의 개인 스페이스로 옮겨졌으면 그 제목들을 보여 주지 않는다 (FR-145)
    for a in chain:
        owner = conn.execute("SELECT pr.personal_of FROM pages p JOIN projects pr ON pr.id = p.project_id WHERE p.id = ?",
                             (a["id"],)).fetchone()
        if owner is not None and owner[0] is not None and owner[0] != p["personal_of"]:
            chain = []
            break
    _audit_private_view(conn, user, p, at)  # primary-owner 가 남의 개인 스페이스 글을 열면 남긴다 (FR-145)
    return {"id": p["id"], "title": p["title"], "body": json.loads(body["body_json"]),
            "author": {"name": p["author_name"]}, "deleted_at": p["deleted_at"],
            "ancestors": chain, "batch": p["delete_batch_id"]}


def _restore(batch: str, request: Request, user: CurrentUser, conn: sqlite3.Connection, at: datetime, mine: bool) -> dict:
    with tx(conn):
        owners = [r[0] for r in conn.execute("SELECT DISTINCT pr.personal_of FROM pages p JOIN projects pr ON pr.id = p.project_id "
                                             "WHERE p.delete_batch_id = ?", (batch,))]
        if any(not privacy.can_view(user, o) for o in owners):
            raise ApiError(404, "BATCH_NOT_FOUND", "휴지통에서 찾을 수 없습니다.")
        if mine:  # 내 휴지통 — 묶음의 모든 페이지를 내가 지웠을 때만. 아니면 없는 것으로
            others = conn.execute("SELECT COUNT(*) FROM pages WHERE delete_batch_id = ? AND deleted_at IS NOT NULL "
                                  "AND deleted_by IS NOT ?", (batch, user.id)).fetchone()[0]
            if others or not owners:
                raise ApiError(404, "BATCH_NOT_FOUND", "휴지통에서 찾을 수 없습니다.")
        if any(privacy.is_others_personal(user, o) for o in owners):  # primary-owner 도 남의 개인 스페이스는 읽기만 (FR-145)
            raise ApiError(403, "FORBIDDEN", "다른 사람의 개인 스페이스 페이지는 복구할 수 없습니다.")
        ids = trash.restore(conn, batch)
        if not ids:
            raise ApiError(404, "BATCH_NOT_FOUND", "휴지통에서 찾을 수 없습니다.")
        audit.append(conn, at=at, action="page.restore_from_trash", actor_user_id=user.id,
                     actor_login_id=user.login_id, target_type="trash_batch", target_id=batch,
                     detail={"page_ids": ids, "via": "mine" if mine else "admin"}, client_ip=client_ip(request))
    image_store.settle(conn, request.app.state.settings.uploads_dir, ids)  # 지운 사이 부모가 다른 스페이스로 갔을 수 있다
    return {"restored": ids}


class EmptyBody(BaseModel):
    password_envelope: Envelope  # {password} 를 담은 봉투 (FR-134) — 지우기 전 본인 재확인


@router.post("/admin/trash/empty")
def empty_trash(body: EmptyBody, request: Request, user: CurrentUser = Depends(admin_user),
                conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    """휴지통 비우기 (2026-12-04 요청자 지시) — 이 관리자가 지울 수 있는 휴지통 페이지 전부를 지금 지운다. 되돌릴 수 없다.
    한꺼번에 영구히 지우므로 비밀번호를 다시 확인한다 (파일 삭제와 같은 방식). 남의 개인 스페이스 페이지는 남긴다 (FR-145).
    페이지마다 trash.purge, 전체에 trash.empty"""
    from .auth_api import confirm_password  # 순환 import 를 피한다
    password = open_for_user(request, body.password_envelope, "reauth", user, at)["password"]
    ip = client_ip(request)
    confirm_password(conn, user, password, at, ip, "trash.empty_fail")
    with tx(conn):
        rows = conn.execute(
            """SELECT p.id, p.title, p.deleted_at, p.deleted_by, p.delete_batch_id, pr.personal_of,
                      (pr.lock_job IS NOT NULL OR pr.import_job IS NOT NULL) AS locked
               FROM pages p JOIN projects pr ON pr.id = p.project_id
               WHERE p.deleted_at IS NOT NULL AND p.project_id IN (""" + privacy.VIEWABLE_SQL + """) ORDER BY p.id""",
            (user.id, user.role),
        ).fetchall()
        # 내보내기 · 가져오기로 잠긴 스페이스의 페이지는 남긴다 — 작업 도중에 페이지 · 이미지 파일이 사라지지 않게 (FR-127)
        mine = [r for r in rows if not privacy.is_others_personal(user, r["personal_of"]) and not r["locked"]]
        purged, files = trash.purge_rows(conn, mine, at, reason="휴지통 비우기") if mine else ([], [])
        audit.append(conn, at=at, action="trash.empty", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="trash", detail={"pages": len(mine), "batches": len({r["delete_batch_id"] for r in mine}),
                                                  "skipped_personal": len(rows) - len(mine)}, client_ip=ip)
    trash.remove_files(request.app.state.settings.uploads_dir, files)
    return {"purged": len(purged), "skipped": len(rows) - len(mine)}


@router.delete("/admin/trash/{batch}")
def purge_batch(batch: str, request: Request, user: CurrentUser = Depends(admin_user),
                conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    """휴지통 한 줄 완전 삭제 (2026-12-04 요청자 지시) — 보관 기간을 기다리지 않고 지금 지운다. 되돌릴 수 없다.
    관리자만. 남의 개인 스페이스 페이지는 되살리기와 같이 막는다 (FR-145). 페이지마다 trash.purge, 묶음에 trash.purge_manual"""
    with tx(conn):
        owners = [r[0] for r in conn.execute("SELECT DISTINCT pr.personal_of FROM pages p JOIN projects pr ON pr.id = p.project_id "
                                             "WHERE p.delete_batch_id = ? AND p.deleted_at IS NOT NULL", (batch,))]
        if not owners or any(not privacy.can_view(user, o) for o in owners):
            raise ApiError(404, "BATCH_NOT_FOUND", "휴지통에서 찾을 수 없습니다.")
        if any(privacy.is_others_personal(user, o) for o in owners):
            raise ApiError(403, "FORBIDDEN", "다른 사람의 개인 스페이스 페이지는 완전 삭제할 수 없습니다.")
        for (pid,) in conn.execute("SELECT DISTINCT project_id FROM pages WHERE delete_batch_id = ? AND deleted_at IS NOT NULL",
                                   (batch,)).fetchall():
            locks.ensure_project_open(conn, pid)  # 내보내기 · 가져오기 도중에는 지우지 않는다 (FR-127)
        rows = trash.batch_rows(conn, batch)
        purged, files = trash.purge_rows(conn, rows, at, reason="휴지통에서 완전 삭제")
        audit.append(conn, at=at, action="trash.purge_manual", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="trash_batch", target_id=batch,
                     detail={"page_ids": [r["id"] for r in rows], "count": len(rows),
                             # 개인 스페이스의 페이지면 제목을 남기지 않는다 (FR-145)
                             **({"personal": True} if any(o is not None for o in owners)
                                else {"titles": [r["title"] for r in rows][:20]})},
                     client_ip=client_ip(request))
    trash.remove_files(request.app.state.settings.uploads_dir, files)
    return {"purged": len(purged)}


@router.post("/admin/trash/{batch}/restore")
def restore_batch(batch: str, request: Request, user: CurrentUser = Depends(admin_user),
                  conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    return _restore(batch, request, user, conn, at, mine=False)


@router.post("/trash/mine/{batch}/restore")
def restore_my_batch(batch: str, request: Request, user: CurrentUser = Depends(current_user),
                     conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    """내 휴지통에서 되살리기 — 내가 지운 묶음만. 제목 겹침 · 잠금 · 개인 스페이스 규칙은 관리자 복구와 같다"""
    return _restore(batch, request, user, conn, at, mine=True)
