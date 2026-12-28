"""프로젝트 — 페이지를 묶는 맨 위 단위 (docs/design/05. API 명세.md §2-13, FR-110 ~ 116, D-36 ~ 40).

| 할 일 | 누가 |
|---|---|
| 목록 · 보기 | 로그인한 모두 (읽기는 모두, D-36) |
| 별표 붙이기 · 떼기 · 들어간 때 남기기 | 로그인한 모두 — 자기 것만 (FR-138 · FR-142) |
| 만들기 · 이름 바꾸기 · 아바타 고르기 · 레이블 붙이기 · 지우기 · 프로젝트 편집자 주고 빼기 | 관리자 (D-39) |

지우기는 페이지가 하나도 없을 때만 한다 — 휴지통에 있는 것도 센다 (복구할 곳이 사라지지 않게).
"""

from __future__ import annotations

import sqlite3
import unicodedata
from datetime import datetime

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from . import trash, audit, privacy, project_avatar, project_labels, timeline_api
from .access import can_admin_projects, is_project_editor
from .db import iso, tx
from .deps import client_ip, get_conn, now
from .errors import ApiError
from .pages_api import load_project
from .policy import PROJECT_LABEL_INPUT_MAX, PROJECT_NAME_MAX_LENGTH
from .sessions import CurrentUser, admin_user, current_user

router = APIRouter(prefix="/api/projects")


def _clean_name(name: str) -> str:
    n = " ".join(unicodedata.normalize("NFC", name).split())
    if not (1 <= len(n) <= PROJECT_NAME_MAX_LENGTH):
        raise ApiError(400, "INVALID_NAME", "스페이스 이름은 1~{max}자여야 합니다.", params={"max": PROJECT_NAME_MAX_LENGTH})
    return n


def _ensure_name_free(conn: sqlite3.Connection, name: str, except_id: int | None = None) -> None:
    """공개 스페이스끼리만 본다 — 개인 스페이스 이름은 겹쳐도 된다 (FR-145, schema_020)."""
    row = conn.execute("SELECT id FROM projects WHERE lower(name) = lower(?) AND id IS NOT ? AND personal_of IS NULL",
                       (name, except_id)).fetchone()
    if row:
        raise ApiError(409, "DUPLICATE_NAME", "'{name}' 스페이스가 이미 있습니다.", {"project_id": row["id"]}, params={"name": name})


def _editors(conn: sqlite3.Connection, project_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute(
        """SELECT e.user_id, u.login_id, u.display_name, g.display_name AS granted_by_name, e.granted_at
           FROM project_editors e JOIN users u ON u.id = e.user_id JOIN users g ON g.id = e.granted_by
           WHERE e.project_id = ? AND u.deleted_at IS NULL ORDER BY u.display_name""", (project_id,))]


def _summary(conn: sqlite3.Connection, user: CurrentUser, r: sqlite3.Row) -> dict:
    counts = conn.execute(
        """SELECT COUNT(*) FILTER (WHERE deleted_at IS NULL), COUNT(*) FILTER (WHERE deleted_at IS NOT NULL),
                  MAX(updated_at) FILTER (WHERE deleted_at IS NULL)
           FROM pages WHERE project_id = ? AND import_job IS NULL""", (r["id"],)).fetchone()
    owner = conn.execute("SELECT id, display_name, deleted_at FROM users WHERE id = ?", (r["created_by"],)).fetchone() \
        if r["created_by"] is not None else None
    return {
        "id": r["id"], "name": r["name"], "avatar": project_avatar.as_dict(r), "created_at": r["created_at"],
        # 소유자 = 만든 사람 (FR-139). 화면에 이름만. 삭제된 사용자면 deleted 로 알린다
        "owner": {"id": owner["id"], "name": owner["display_name"], "deleted": owner["deleted_at"] is not None} if owner else None,
        "labels": project_labels.get(conn, r["id"]),
        "page_count": counts[0], "trashed_count": counts[1], "last_updated_at": counts[2],
        "timeline_count": conn.execute("SELECT COUNT(*) FROM timelines WHERE project_id = ? AND import_job IS NULL",
                                       (r["id"],)).fetchone()[0],
        "is_editor": is_project_editor(conn, r["id"], user.id),
        "starred": conn.execute("SELECT 1 FROM project_stars WHERE user_id = ? AND project_id = ?",
                                (user.id, r["id"])).fetchone() is not None,
        "visited_at": (lambda v: v[0] if v else None)(conn.execute(
            "SELECT visited_at FROM project_visits WHERE user_id = ? AND project_id = ?", (user.id, r["id"])).fetchone()),
        "locked": r["lock_kind"] if r["lock_job"] else None,  # 'export' · 'import' — 카드에 안내하고 들어가지 못하게 (FR-127)
        # 개인 스페이스 (FR-145). mine — 내 것. 남의 것은 primary-owner 에게만 온다
        "personal": None if r["personal_of"] is None else {"mine": r["personal_of"] == user.id},
        "can_admin": _can_admin(user, r),
    }


def _can_admin(user: CurrentUser, r: sqlite3.Row) -> bool:
    """스페이스 관리(이름 · 아바타 · 레이블 · 삭제). 개인 스페이스는 주인만, 공개는 관리자 (FR-145)."""
    return r["personal_of"] == user.id if r["personal_of"] is not None else can_admin_projects(user)


def _masked(conn: sqlite3.Connection, project_id: int, detail: dict) -> dict:
    """개인 스페이스면 이름 · 레이블을 감사 로그에 남기지 않는다 (관리자가 본다, FR-145)."""
    row = conn.execute("SELECT personal_of FROM projects WHERE id = ?", (project_id,)).fetchone()
    return {"personal": True} if row is not None and row["personal_of"] is not None else detail


def _admin_project(conn: sqlite3.Connection, user: CurrentUser, project_id: int) -> sqlite3.Row:
    r = load_project(conn, project_id, viewer=user)
    if not _can_admin(user, r):
        raise ApiError(403, "FORBIDDEN", "이 스페이스를 관리할 권한이 없습니다.")
    return r


@router.get("")
def list_projects(user: CurrentUser = Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    # 새 프로젝트로 가져오는 중인 것은 끝날 때까지 없는 것으로 (FR-127)
    rows = conn.execute(
        "SELECT * FROM projects WHERE import_job IS NULL AND id IN (" + privacy.VIEWABLE_SQL + ") ORDER BY lower(name), id",
        (user.id, user.role)).fetchall()
    return {"projects": [_summary(conn, user, r) for r in rows], "can_admin": can_admin_projects(user)}


@router.get("/{project_id}")
def get_project(project_id: int, user: CurrentUser = Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    r = load_project(conn, project_id, viewer=user)
    return _summary(conn, user, r) | {"editors": _editors(conn, project_id)}


class NameBody(BaseModel):
    name: str


class AvatarBody(BaseModel):
    color: str | None = None
    icon: str | None = None


class CreateBody(NameBody):
    avatar: AvatarBody | None = None


@router.post("")
def create_project(body: CreateBody, request: Request, user: CurrentUser = Depends(admin_user),
                   conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    name = _clean_name(body.name)
    with tx(conn):
        _ensure_name_free(conn, name)
        color, icon = project_avatar.check(body.avatar.color, body.avatar.icon) if body.avatar else (None, None)
        cur = conn.execute(
            "INSERT INTO projects (name, avatar_color, avatar_icon, created_at, created_by, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (name, color, icon, iso(at), user.id, iso(at)))
        audit.append(conn, at=at, action="project.create", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="project", target_id=cur.lastrowid,
                     detail={"name": name, "avatar": {"color": color, "icon": icon}}, client_ip=client_ip(request))
    return {"id": cur.lastrowid}


class PersonalBody(BaseModel):
    name: str | None = None


@router.post("/personal")
def create_personal(body: PersonalBody, request: Request, user: CurrentUser = Depends(current_user),
                    conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    """내 개인 스페이스 (FR-145). 누구나 하나. 나와 primary-owner 만 본다."""
    name = _clean_name(body.name or f"{user.display_name}의 스페이스"[:PROJECT_NAME_MAX_LENGTH])
    with tx(conn):
        row = conn.execute("SELECT id FROM projects WHERE personal_of = ?", (user.id,)).fetchone()
        if row:
            raise ApiError(409, "PERSONAL_EXISTS", "개인 스페이스는 한 사람에 하나입니다.", {"project_id": row["id"]})
        cur = conn.execute(
            """INSERT INTO projects (name, created_at, created_by, updated_at, personal_of) VALUES (?, ?, ?, ?, ?)""",
            (name, iso(at), user.id, iso(at), user.id))
        # 이름은 남기지 않는다 — 감사 로그는 관리자가 본다
        audit.append(conn, at=at, action="project.create_personal", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="project", target_id=cur.lastrowid, client_ip=client_ip(request))
    return {"id": cur.lastrowid}


@router.patch("/{project_id}")
def rename_project(project_id: int, body: NameBody, request: Request, user: CurrentUser = Depends(current_user),
                   conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    name = _clean_name(body.name)
    with tx(conn):
        p = _admin_project(conn, user, project_id)
        old = p["name"]
        if p["personal_of"] is None:  # 개인 스페이스 이름은 겹쳐도 된다 (만들 때와 같다)
            _ensure_name_free(conn, name, project_id)
        conn.execute("UPDATE projects SET name = ?, updated_at = ? WHERE id = ?", (name, iso(at), project_id))
        audit.append(conn, at=at, action="project.rename", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="project", target_id=project_id, detail=_masked(conn, project_id, {"from": old, "to": name}),
                     client_ip=client_ip(request))
    return {"ok": True}


@router.put("/{project_id}/avatar")
def set_avatar(project_id: int, body: AvatarBody, request: Request, user: CurrentUser = Depends(current_user),
               conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    """색 · 아이콘 고르기 (FR-132). null 은 기본값으로 되돌린다."""
    color, icon = project_avatar.check(body.color, body.icon)
    with tx(conn):
        old = project_avatar.as_dict(_admin_project(conn, user, project_id))
        conn.execute("UPDATE projects SET avatar_color = ?, avatar_icon = ?, updated_at = ? WHERE id = ?",
                     (color, icon, iso(at), project_id))
        audit.append(conn, at=at, action="project.avatar", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="project", target_id=project_id,
                     detail={"from": old, "to": {"color": color, "icon": icon}}, client_ip=client_ip(request))
    return {"avatar": {"color": color, "icon": icon}}


class LabelsBody(BaseModel):
    labels: list[str] = Field(max_length=PROJECT_LABEL_INPUT_MAX)  # 끝없는 목록을 받지 않는다 (보안 점검 F7)


@router.put("/{project_id}/labels")
def set_labels(project_id: int, body: LabelsBody, request: Request, user: CurrentUser = Depends(current_user),
               conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    """레이블 통째로 바꾸기 (FR-139). 빈 목록이면 모두 뗀다."""
    with tx(conn):
        _admin_project(conn, user, project_id)  # 권한을 먼저 — 관리자가 아니면 목록을 보지 않는다 (보안 점검 F7)
        labels = project_labels.check(body.labels)
        old = project_labels.get(conn, project_id)
        project_labels.put(conn, project_id, labels)
        conn.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (iso(at), project_id))
        audit.append(conn, at=at, action="project.labels", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="project", target_id=project_id, detail=_masked(conn, project_id, {"from": old, "to": labels}),
                     client_ip=client_ip(request))
    return {"labels": project_labels.get(conn, project_id)}


class DeleteBody(BaseModel):
    confirm_name: str  # 프로젝트 이름을 따라 입력한 값 — 잘못 누른 삭제를 막는다 (FR-112-1)


@router.delete("/{project_id}")
def delete_project(project_id: int, body: DeleteBody, request: Request, user: CurrentUser = Depends(current_user),
                   conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    with tx(conn):
        p = _admin_project(conn, user, project_id)
        if unicodedata.normalize("NFC", body.confirm_name).strip() != p["name"]:
            raise ApiError(400, "CONFIRM_MISMATCH", "입력한 이름이 스페이스 이름과 다릅니다.")
        live, trashed = conn.execute(
            "SELECT COUNT(*) FILTER (WHERE deleted_at IS NULL), COUNT(*) FILTER (WHERE deleted_at IS NOT NULL) "
            "FROM pages WHERE project_id = ?", (project_id,)).fetchone()
        if live:
            raise ApiError(409, "PROJECT_NOT_EMPTY",
                           "페이지가 남아 있어 지울 수 없습니다 (페이지 {live}). 페이지를 다른 스페이스로 옮기거나 지운 뒤 다시 하세요.",
                           {"pages": live, "trashed": trashed}, params={"live": live})
        # 휴지통의 페이지는 막지 않는다 — 스페이스가 없어지면 되살릴 자리가 없으므로 함께 완전히 지운다 (2026-11-25 요청자 지시)
        files = []
        if trashed:
            rows = conn.execute("SELECT id, title, deleted_at, deleted_by, delete_batch_id FROM pages "
                                "WHERE project_id = ? AND deleted_at IS NOT NULL ORDER BY id", (project_id,)).fetchall()
            _, files = trash.purge_rows(conn, rows, at, reason="스페이스 지우기")
        conn.execute("DELETE FROM project_editors WHERE project_id = ?", (project_id,))
        conn.execute("DELETE FROM project_stars WHERE project_id = ?", (project_id,))
        conn.execute("DELETE FROM project_labels WHERE project_id = ?", (project_id,))
        conn.execute("DELETE FROM project_visits WHERE project_id = ?", (project_id,))
        # 타임라인 일정(WBS)은 스페이스에 딸린 것이라 함께 지운다 — 몇 개였는지 감사 로그에 남긴다
        timeline, timeline_files = timeline_api.purge_timelines(conn, "project_id = ?", (project_id,))
        conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
        audit.append(conn, at=at, action="project.delete", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="project", target_id=project_id,
                     detail={**({"personal": True} if p["personal_of"] is not None else {"name": p["name"]}), "purged_trash": trashed,
                             **({"timeline_items": timeline} if timeline else {}),
                             **({"timeline_files": len(timeline_files)} if timeline_files else {})},
                     client_ip=client_ip(request))
    trash.remove_files(request.app.state.settings.uploads_dir, files)
    timeline_api.remove_stored(request.app.state.settings.uploads_dir, timeline_files)
    return {"ok": True, "purged_trash": trashed}


class GrantBody(BaseModel):
    user_id: int


@router.post("/{project_id}/editors")
def grant(project_id: int, body: GrantBody, request: Request, user: CurrentUser = Depends(admin_user),
          conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    with tx(conn):
        privacy.ensure_no_grants(load_project(conn, project_id, viewer=user))
        target = conn.execute("SELECT id, login_id FROM users WHERE id = ? AND deleted_at IS NULL", (body.user_id,)).fetchone()
        if target is None:
            raise ApiError(404, "USER_NOT_FOUND", "사용자를 찾을 수 없습니다.")
        cur = conn.execute(
            "INSERT OR IGNORE INTO project_editors (project_id, user_id, granted_by, granted_at) VALUES (?, ?, ?, ?)",
            (project_id, body.user_id, user.id, iso(at)))
        if cur.rowcount:
            audit.append(conn, at=at, action="project.grant_edit", actor_user_id=user.id, actor_login_id=user.login_id,
                         target_type="project", target_id=project_id,
                         detail={"user_id": body.user_id, "login_id": target["login_id"]}, client_ip=client_ip(request))
    return {"editors": _editors(conn, project_id)}


@router.delete("/{project_id}/editors/{user_id}")
def revoke(project_id: int, user_id: int, request: Request, user: CurrentUser = Depends(admin_user),
           conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    with tx(conn):
        privacy.ensure_no_grants(load_project(conn, project_id, viewer=user))
        cur = conn.execute("DELETE FROM project_editors WHERE project_id = ? AND user_id = ?", (project_id, user_id))
        if cur.rowcount:
            audit.append(conn, at=at, action="project.revoke_edit", actor_user_id=user.id, actor_login_id=user.login_id,
                         target_type="project", target_id=project_id, detail={"user_id": user_id},
                         client_ip=client_ip(request))
    return {"editors": _editors(conn, project_id)}


# 별표(즐겨찾기) — 사람마다의 편의 설정이라 감사 로그에 남기지 않는다 (FR-138)
@router.put("/{project_id}/star")
def star(project_id: int, user: CurrentUser = Depends(current_user),
         conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    with tx(conn):
        # 내보내기 · 가져오기로 잠겨 있어도 별표는 붙인다 (내용을 건드리지 않는다). 새로 가져오는 중인 것은 아직 없는 것
        if load_project(conn, project_id, include_locked=True, viewer=user)["import_job"]:
            raise ApiError(404, "PROJECT_NOT_FOUND", "스페이스를 찾을 수 없습니다.")
        conn.execute("INSERT OR IGNORE INTO project_stars (user_id, project_id, starred_at) VALUES (?, ?, ?)",
                     (user.id, project_id, iso(at)))
    return {"starred": True}


@router.delete("/{project_id}/star")
def unstar(project_id: int, user: CurrentUser = Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    with tx(conn):
        conn.execute("DELETE FROM project_stars WHERE user_id = ? AND project_id = ?", (user.id, project_id))
    return {"starred": False}


# 마지막으로 들어간 때 (FR-142) — 스페이스 팝업 메뉴의 "최근 스페이스". 사람마다 스페이스당 한 줄만 덮어쓴다 (기록을 쌓지 않는다)
@router.put("/{project_id}/visit")
def visit(project_id: int, user: CurrentUser = Depends(current_user),
          conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    with tx(conn):
        if load_project(conn, project_id, include_locked=True, viewer=user)["import_job"]:
            raise ApiError(404, "PROJECT_NOT_FOUND", "스페이스를 찾을 수 없습니다.")
        conn.execute(
            """INSERT INTO project_visits (user_id, project_id, visited_at) VALUES (?, ?, ?)
               ON CONFLICT (user_id, project_id) DO UPDATE SET visited_at = excluded.visited_at""",
            (user.id, project_id, iso(at)))
    return {"visited_at": iso(at)}
