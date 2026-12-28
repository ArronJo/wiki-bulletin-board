"""스페이스 타임라인 (WBS, 2026-12-02 요청자 지시) — 스페이스 하나에 타임라인 여러 개, 타임라인마다 일정 목록. 페이지가 아니다.

| 할 일 | 누가 |
|---|---|
| 보기 | 그 스페이스를 볼 수 있는 사람 (privacy.py) |
| 타임라인 만들기 · 일정 넣기 | 볼 수 있는 사람. 단 남의 개인 스페이스는 primary-owner 도 읽기만 |
| 타임라인 이름 바꾸기 · 지우기 | 만든 사람, 그 스페이스의 편집자, 관리자. 개인 스페이스는 주인만 |
| 일정 고치기 · 지우기 | 넣은 사람, 그 스페이스의 편집자, 관리자. 개인 스페이스는 주인만 |

- 타임라인 이름은 스페이스 안에서 겹치지 않는다 (대소문자 무시). 타임라인을 지우면 그 일정 · 문서도 함께 지운다.
- 타임라인 아래에 하위 타임라인을 둔다 (2026-12-03, TIMELINE_DEPTH_MAX 단계). 만들 수 있는 사람은 타임라인 만들기와 같다.
  하위가 있는 타임라인은 지우지 않는다 — 휴지통이 없어 한 번에 여러 개를 되살릴 수 없이 지우지 않게, 하위부터 지운다.

- 날짜는 한국 날짜 'YYYY-MM-DD'. 오늘(today)도 서버가 한국 시간으로 정해 준다 — 화면의 시계로 정하지 않는다.
- 순서는 사람이 정한다 (2026-12-21, position). 새 일정은 맨 아래에 붙는다. 바꾸기는 일정 넣기와 같은 사람 — 순서만 바뀌고 내용은 그대로라서.
- 지우면 바로 없어진다 (휴지통 없음). 감사 로그에는 번호 · 스페이스만 남긴다 — 제목 · 내용은 남기지 않는다.
- 일정마다 문서를 붙인다 (TIMELINE_FILES_PER_ITEM 개, 한 개 UPLOAD_MAX_BYTES). 종류는 내용으로 판정한다 (doc_types.py).
  올리기 · 지우기는 일정을 고칠 수 있는 사람, 내려받기는 볼 수 있는 사람. 일정을 지우면 문서도 함께 지운다.
  내려받기는 언제나 attachment 로 주고, 내주기 전에 올릴 때의 SHA-256 과 비교한다.
"""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
import unicodedata
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from . import audit, doc_types, file_store, image_store, pages_api, privacy, upload_quota
from .secret_store import FileSealError
from .access import is_project_editor
from .db import iso, tx
from .deps import client_ip, get_conn, now
from .errors import ApiError
from .pages_api import load_project
from .policy import (TIMELINE_BODY_MAX_CHARS, TIMELINE_FILES_PER_ITEM, TIMELINE_ITEMS_MAX, TIMELINE_DEPTH_MAX, TIMELINE_NAME_MAX_LENGTH, TIMELINE_UPCOMING_DAYS,
                     TIMELINE_SPAN_MAX_DAYS, TIMELINES_PER_SPACE, TITLE_MAX_LENGTH, UPLOAD_MAX_BYTES)
from .sessions import CurrentUser, current_user

spaces = APIRouter(prefix="/api/projects/{project_id}/timelines")              # 타임라인 목록 · 만들기
router = APIRouter(prefix="/api/projects/{project_id}/timelines/{timeline_id}")  # 타임라인 하나 · 그 일정 · 문서

KST = timezone(timedelta(hours=9))
STATUSES = ("planned", "in_progress", "done", "delayed", "on_hold")


class OrderBody(BaseModel):
    ids: list[int] = Field(max_length=TIMELINE_ITEMS_MAX)  # 이 타임라인의 일정 번호 전부, 새 순서대로


class ItemBody(BaseModel):
    title: str
    body: str = ""
    start_date: str
    end_date: str
    status: str = "planned"


def _clean(b: ItemBody) -> tuple[str, str, str, str, str]:
    title = " ".join(unicodedata.normalize("NFC", b.title).split())
    if not (1 <= len(title) <= TITLE_MAX_LENGTH):
        raise ApiError(400, "INVALID_TITLE", "제목은 1~{max}자여야 합니다.", params={"max": TITLE_MAX_LENGTH})
    body = unicodedata.normalize("NFC", b.body).replace("\r\n", "\n").strip()
    if len(body) > TIMELINE_BODY_MAX_CHARS:
        raise ApiError(400, "INVALID_INPUT", "내용은 {max}자까지 쓸 수 있습니다.", params={"max": TIMELINE_BODY_MAX_CHARS})
    try:
        start, end = date.fromisoformat(b.start_date), date.fromisoformat(b.end_date)
    except ValueError as exc:
        raise ApiError(400, "INVALID_DATE", "날짜 형식이 올바르지 않습니다.") from exc
    if end < start:
        raise ApiError(400, "INVALID_DATE", "종료일이 시작일보다 앞설 수 없습니다.")
    if (end - start).days >= TIMELINE_SPAN_MAX_DAYS:
        raise ApiError(400, "INVALID_DATE", "일정 하나는 {max}일을 넘을 수 없습니다.", params={"max": TIMELINE_SPAN_MAX_DAYS})
    if b.status not in STATUSES:
        raise ApiError(400, "INVALID_INPUT", "입력값이 올바르지 않습니다.")
    return title, body, start.isoformat(), end.isoformat(), b.status


def _project(conn: sqlite3.Connection, user: CurrentUser, project_id: int) -> sqlite3.Row:
    return load_project(conn, project_id, viewer=user)  # 못 보는 개인 스페이스면 404


def _can_create(user: CurrentUser, project: sqlite3.Row) -> bool:
    return not privacy.is_others_personal(user, project["personal_of"])


def _owner_ok(conn: sqlite3.Connection, user: CurrentUser, project: sqlite3.Row, owner_id: int) -> bool:
    if project["personal_of"] is not None:
        return project["personal_of"] == user.id
    return owner_id == user.id or user.is_admin or is_project_editor(conn, project["id"], user.id)


def _can_edit(conn: sqlite3.Connection, user: CurrentUser, project: sqlite3.Row, item: sqlite3.Row) -> bool:
    return _owner_ok(conn, user, project, item["author_id"])


def _timeline(conn: sqlite3.Connection, project_id: int, timeline_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM timelines WHERE id = ? AND project_id = ?", (timeline_id, project_id)).fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "타임라인을 찾을 수 없습니다.")
    return row


def _clean_name(name: str) -> str:
    n = " ".join(unicodedata.normalize("NFC", name).split())
    if not (1 <= len(n) <= TIMELINE_NAME_MAX_LENGTH):
        raise ApiError(400, "INVALID_NAME", "타임라인 이름은 1~{max}자여야 합니다.", params={"max": TIMELINE_NAME_MAX_LENGTH})
    return n


def _ensure_name_free(conn: sqlite3.Connection, project_id: int, name: str, except_id: int | None = None) -> None:
    if conn.execute("SELECT 1 FROM timelines WHERE project_id = ? AND lower(name) = lower(?) AND id IS NOT ?",
                    (project_id, name, except_id)).fetchone():
        raise ApiError(409, "DUPLICATE_NAME", "'{name}' 타임라인이 이미 있습니다.", params={"name": name})


def _item(conn: sqlite3.Connection, project_id: int, timeline_id: int, item_id: int) -> sqlite3.Row:
    """주소의 스페이스 · 타임라인 · 일정이 서로 맞아야 한다 — 다르면 없는 것과 같게 404"""
    row = conn.execute("SELECT * FROM timeline_items WHERE id = ? AND timeline_id = ? AND project_id = ?",
                       (item_id, timeline_id, project_id)).fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "일정을 찾을 수 없습니다.")
    return row


def _out(conn: sqlite3.Connection, user: CurrentUser, project: sqlite3.Row, r: sqlite3.Row, names: dict[int, str],
         files: list[dict]) -> dict:
    return {"id": r["id"], "title": r["title"], "body": r["body"], "start_date": r["start_date"], "end_date": r["end_date"],
            "status": r["status"], "author": names.get(r["author_id"]), "updated_at": r["updated_at"],
            "can_edit": _can_edit(conn, user, project, r), "files": files}


def _files_of(conn: sqlite3.Connection, timeline_id: int) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = {}
    for f in conn.execute("""SELECT f.id, f.item_id, f.original_name, f.size_bytes, f.uploaded_at, u.display_name AS uploader
                             FROM timeline_files f JOIN users u ON u.id = f.uploaded_by
                             JOIN timeline_items i ON i.id = f.item_id
                             WHERE i.timeline_id = ? ORDER BY f.id""", (timeline_id,)):
        out.setdefault(f["item_id"], []).append({"id": f["id"], "name": f["original_name"], "size": f["size_bytes"],
                                                 "uploaded_at": f["uploaded_at"], "uploader": f["uploader"]})
    return out


def remove_stored(uploads, rows) -> None:
    """DB 에서 지운 문서의 파일을 지운다 (커밋 뒤). 못 지운 파일은 고아 파일 정리(trash.orphan_files)가 다시 지운다."""
    for r in rows:
        path = image_store.timeline_path(uploads, r["project_id"], r["stored_name"])
        path.unlink(missing_ok=True)
        image_store.prune(uploads, path.parent)


def _detail(project: sqlite3.Row, item_id: int | None, timeline_id: int) -> dict:
    return {"project_id": project["id"], "timeline_id": timeline_id, **({"item_id": item_id} if item_id is not None else {}),
            **({"personal": True} if project["personal_of"] is not None else {})}


# ---------- 타임라인 ----------

class NameBody(BaseModel):
    name: str


class CreateBody(NameBody):
    parent_id: int | None = None  # 없으면 맨 위


def _depth(conn: sqlite3.Connection, timeline_id: int) -> int:
    """맨 위 = 1. parent_id 는 만들 때만 정하고 바꾸지 않으므로 고리가 생기지 않는다"""
    n, cur = 0, timeline_id
    while cur is not None:
        n += 1
        cur = conn.execute("SELECT parent_id FROM timelines WHERE id = ?", (cur,)).fetchone()[0]
    return n


@spaces.get("")
def list_timelines(project_id: int, user: CurrentUser = Depends(current_user), conn: sqlite3.Connection = Depends(get_conn),
                   at: datetime = Depends(now)):
    p = _project(conn, user, project_id)
    # 곧 시작 (2026-12-03 요청자 지시) — 오늘(한국 날짜)부터 TIMELINE_UPCOMING_DAYS 일 뒤까지 시작하는, 끝나지 않은 일정 수
    today = at.astimezone(KST).date()
    soon = (today.isoformat(), (today + timedelta(days=TIMELINE_UPCOMING_DAYS)).isoformat())
    rows = conn.execute("""SELECT t.*, (SELECT COUNT(*) FROM timeline_items i WHERE i.timeline_id = t.id) AS items,
                                  (SELECT COUNT(*) FROM timeline_items i WHERE i.timeline_id = t.id AND i.status != 'done'
                                     AND i.start_date BETWEEN ? AND ?) AS upcoming
                           FROM timelines t WHERE t.project_id = ? AND t.import_job IS NULL ORDER BY t.position, t.id""",
                        (*soon, project_id)).fetchall()
    return {"can_create": _can_create(user, p), "max": TIMELINES_PER_SPACE, "name_max": TIMELINE_NAME_MAX_LENGTH,
            "depth_max": TIMELINE_DEPTH_MAX, "upcoming_days": TIMELINE_UPCOMING_DAYS,
            "timelines": [{"id": r["id"], "name": r["name"], "items": r["items"], "upcoming": r["upcoming"], "parent_id": r["parent_id"],
                           "can_edit": _owner_ok(conn, user, p, r["created_by"])} for r in rows]}


@spaces.post("")
def create_timeline(project_id: int, body: CreateBody, request: Request, user: CurrentUser = Depends(current_user),
                    conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    name = _clean_name(body.name)
    with tx(conn):
        p = _project(conn, user, project_id)
        if not _can_create(user, p):
            raise ApiError(403, "FORBIDDEN", "다른 사람의 개인 스페이스에는 일정을 넣을 수 없습니다.")
        count = conn.execute("SELECT COUNT(*), COALESCE(MAX(position) + 1, 0) FROM timelines WHERE project_id = ?", (project_id,)).fetchone()
        if count[0] >= TIMELINES_PER_SPACE:
            raise ApiError(409, "TOO_MANY", "타임라인은 스페이스 하나에 {max}개까지 만들 수 있습니다.", params={"max": TIMELINES_PER_SPACE})
        if body.parent_id is not None:
            _timeline(conn, project_id, body.parent_id)  # 다른 스페이스의 타임라인이면 404
            if _depth(conn, body.parent_id) >= TIMELINE_DEPTH_MAX:
                raise ApiError(409, "TOO_DEEP", "타임라인은 {max}단계까지 내려 만들 수 있습니다.", params={"max": TIMELINE_DEPTH_MAX})
        _ensure_name_free(conn, project_id, name)
        cur = conn.execute("INSERT INTO timelines (project_id, name, position, parent_id, created_by, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                           (project_id, name, count[1], body.parent_id, user.id, iso(at), iso(at)))
        audit.append(conn, at=at, action="timeline.board_create", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="project", target_id=project_id,
                     detail={**_detail(p, None, cur.lastrowid), **({} if p["personal_of"] is not None else {"name": name}),
                             **({"parent_id": body.parent_id} if body.parent_id is not None else {})},
                     client_ip=client_ip(request))
    return {"id": cur.lastrowid}


class ExportLogBody(BaseModel):
    timeline_ids: list[int]
    format: str  # html · docx · pdf · md
    layout: str  # per-page · single
    files: int = 0  # 함께 넣은 첨부 문서 수 (페이지마다 파일 묶음일 때)


@spaces.post("/export-log")
def export_log(project_id: int, body: ExportLogBody, request: Request, user: CurrentUser = Depends(current_user),
               conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    """전달용 내보내기에 넣은 타임라인을 남긴다 (2026-12-03) — 파일은 브라우저가 만든다 (pages_api.export_log 와 같은 방식).
    모두 이 스페이스의 타임라인이어야 한다 (아니면 404). 이름은 남기지 않는다 — 번호 · 수 · 형식만"""
    if body.format not in ("html", "docx", "pdf", "md") or body.layout not in ("per-page", "single") or body.files < 0:
        raise ApiError(400, "INVALID_EXPORT", "내보내기 형식이 올바르지 않습니다.")
    ids = list(dict.fromkeys(body.timeline_ids))
    if not ids or len(ids) > TIMELINES_PER_SPACE:
        raise ApiError(400, "INVALID_EXPORT", "타임라인은 1~{max}개를 내보낼 수 있습니다.", params={"max": TIMELINES_PER_SPACE})
    p = _project(conn, user, project_id)
    for tid in ids:
        _timeline(conn, project_id, tid)
    with tx(conn):
        audit.append(conn, at=at, action="timeline.export", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="project", target_id=project_id,
                     detail={**_detail(p, None, ids[0]), "format": body.format, "layout": body.layout,
                             "count": len(ids), "timeline_ids": ids, "files": body.files},
                     client_ip=client_ip(request))
    return {"ok": True}


@router.patch("")
def rename_timeline(project_id: int, timeline_id: int, body: NameBody, request: Request, user: CurrentUser = Depends(current_user),
                    conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    name = _clean_name(body.name)
    with tx(conn):
        p = _project(conn, user, project_id)
        t = _timeline(conn, project_id, timeline_id)
        if not _owner_ok(conn, user, p, t["created_by"]):
            raise ApiError(403, "FORBIDDEN", "이 타임라인을 고칠 권한이 없습니다.")
        _ensure_name_free(conn, project_id, name, timeline_id)
        conn.execute("UPDATE timelines SET name = ?, updated_at = ? WHERE id = ?", (name, iso(at), timeline_id))
        audit.append(conn, at=at, action="timeline.board_rename", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="project", target_id=project_id,
                     detail={**_detail(p, None, timeline_id), **({} if p["personal_of"] is not None else {"from": t["name"], "to": name})},
                     client_ip=client_ip(request))
    return {"ok": True}


@router.delete("")
def delete_timeline(project_id: int, timeline_id: int, request: Request, user: CurrentUser = Depends(current_user),
                    conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    with tx(conn):
        p = _project(conn, user, project_id)
        t = _timeline(conn, project_id, timeline_id)
        if not _owner_ok(conn, user, p, t["created_by"]):
            raise ApiError(403, "FORBIDDEN", "이 타임라인을 지울 권한이 없습니다.")
        if conn.execute("SELECT 1 FROM timelines WHERE parent_id = ?", (timeline_id,)).fetchone():
            raise ApiError(409, "HAS_CHILDREN", "하위 타임라인이 있어 지울 수 없습니다. 하위 타임라인을 먼저 지우세요.")
        files = purge_timelines(conn, "id = ?", (timeline_id,))
        audit.append(conn, at=at, action="timeline.board_delete", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="project", target_id=project_id,
                     detail={**_detail(p, None, timeline_id), **({} if p["personal_of"] is not None else {"name": t["name"]}),
                             "items": files[0], "files": len(files[1])},
                     client_ip=client_ip(request))
    remove_stored(request.app.state.settings.uploads_dir, files[1])
    return {"ok": True, "items": files[0]}


def purge_timelines(conn: sqlite3.Connection, where: str, args: tuple) -> tuple[int, list[sqlite3.Row]]:
    """고른 타임라인과 그 일정 · 문서 행을 지운다 (트랜잭션 안에서). (지운 일정 수, 지울 파일 행) — 파일은 커밋 뒤 remove_stored"""
    ids = [r[0] for r in conn.execute(f"SELECT id FROM timelines WHERE {where}", args)]
    if not ids:
        return 0, []
    marks = ",".join("?" * len(ids))
    files = conn.execute(f"""SELECT f.project_id, f.stored_name FROM timeline_files f JOIN timeline_items i ON i.id = f.item_id
                             WHERE i.timeline_id IN ({marks})""", ids).fetchall()
    conn.execute(f"DELETE FROM timeline_files WHERE item_id IN (SELECT id FROM timeline_items WHERE timeline_id IN ({marks}))", ids)
    items = conn.execute(f"DELETE FROM timeline_items WHERE timeline_id IN ({marks})", ids).rowcount
    conn.execute(f"DELETE FROM timelines WHERE id IN ({marks})", ids)
    return items, files


# ---------- 일정 ----------

@router.get("")
def list_items(project_id: int, timeline_id: int, user: CurrentUser = Depends(current_user), conn: sqlite3.Connection = Depends(get_conn),
               at: datetime = Depends(now)):
    p = _project(conn, user, project_id)
    t = _timeline(conn, project_id, timeline_id)
    rows = conn.execute("SELECT * FROM timeline_items WHERE timeline_id = ? ORDER BY position, id",
                        (timeline_id,)).fetchall()
    if privacy.is_others_personal(user, p["personal_of"]):
        # primary-owner 가 남의 개인 스페이스 일정 내용을 봤다 — 페이지 열람(page.view_private)과 같이 남긴다 (보안 점검 F23).
        # 타임라인 이름 · 개수만 보이는 목록(list_timelines)은 남기지 않는다 — 스페이스를 열 때마다 쌓이지 않게
        with tx(conn):
            audit.append(conn, at=at, action="timeline.view_private", actor_user_id=user.id, actor_login_id=user.login_id,
                         target_type="timeline", target_id=timeline_id, detail={"owner_user_id": p["personal_of"], "items": len(rows)})
    pages_api.audit_after_reset(conn, user, p["personal_of"], "timeline", timeline_id, at)  # 6차 F31
    names = {r[0]: r[1] for r in conn.execute(
        "SELECT id, display_name FROM users WHERE id IN (SELECT author_id FROM timeline_items WHERE timeline_id = ?)", (timeline_id,))}
    files = _files_of(conn, timeline_id)
    parents = []  # 위 타임라인들 (맨 위부터) — 화면의 경로
    cur = t["parent_id"]
    while cur is not None:
        r = conn.execute("SELECT id, name, parent_id FROM timelines WHERE id = ?", (cur,)).fetchone()
        parents.insert(0, {"id": r["id"], "name": r["name"]})
        cur = r["parent_id"]
    children = conn.execute("SELECT COUNT(*) FROM timelines WHERE parent_id = ?", (timeline_id,)).fetchone()[0]
    return {"id": t["id"], "name": t["name"], "parents": parents, "children": children, "can_edit_timeline": _owner_ok(conn, user, p, t["created_by"]),
            "today": at.astimezone(KST).date().isoformat(), "can_create": _can_create(user, p),
            "statuses": list(STATUSES), "max_items": TIMELINE_ITEMS_MAX, "body_max": TIMELINE_BODY_MAX_CHARS,
            "files_max": TIMELINE_FILES_PER_ITEM, "file_max_bytes": UPLOAD_MAX_BYTES, "file_accept": doc_types.accept(doc_types.enabled_groups(conn)),
            "items": [_out(conn, user, p, r, names, files.get(r["id"], [])) for r in rows]}


@router.post("/items")
def create_item(project_id: int, timeline_id: int, body: ItemBody, request: Request, user: CurrentUser = Depends(current_user),
                conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    title, text, start, end, status = _clean(body)
    with tx(conn):
        p = _project(conn, user, project_id)
        if not _can_create(user, p):
            raise ApiError(403, "FORBIDDEN", "다른 사람의 개인 스페이스에는 일정을 넣을 수 없습니다.")
        _timeline(conn, project_id, timeline_id)
        if conn.execute("SELECT COUNT(*) FROM timeline_items WHERE timeline_id = ?", (timeline_id,)).fetchone()[0] >= TIMELINE_ITEMS_MAX:
            raise ApiError(409, "TOO_MANY", "일정은 타임라인 하나에 {max}개까지 넣을 수 있습니다.", params={"max": TIMELINE_ITEMS_MAX})
        cur = conn.execute(
            """INSERT INTO timeline_items (project_id, timeline_id, title, body, start_date, end_date, status, author_id, created_at, updated_at, updated_by,
                                          position)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, (SELECT COALESCE(MAX(position) + 1, 0) FROM timeline_items WHERE timeline_id = ?))""",
            (project_id, timeline_id, title, text, start, end, status, user.id, iso(at), iso(at), user.id, timeline_id))
        audit.append(conn, at=at, action="timeline.create", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="project", target_id=project_id, detail=_detail(p, cur.lastrowid, timeline_id), client_ip=client_ip(request))
    return {"id": cur.lastrowid}


@router.put("/order")
def reorder_items(project_id: int, timeline_id: int, body: OrderBody, request: Request, user: CurrentUser = Depends(current_user),
                  conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    with tx(conn):
        p = _project(conn, user, project_id)
        if not _can_create(user, p):
            raise ApiError(403, "FORBIDDEN", "이 타임라인의 일정 순서를 바꿀 권한이 없습니다.")
        _timeline(conn, project_id, timeline_id)
        have = {r[0] for r in conn.execute("SELECT id FROM timeline_items WHERE timeline_id = ?", (timeline_id,))}
        # 다른 사람이 그사이 일정을 넣거나 지웠으면 거절한다 — 화면에 없던 일정의 자리를 멋대로 정하지 않게
        if len(body.ids) != len(have) or set(body.ids) != have:
            raise ApiError(409, "STALE_ORDER", "그사이 일정이 바뀌었습니다. 새로 고친 뒤 다시 옮겨 주세요.")
        conn.executemany("UPDATE timeline_items SET position = ? WHERE id = ?", list(enumerate(body.ids)))
        audit.append(conn, at=at, action="timeline.reorder", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="project", target_id=project_id, detail={**_detail(p, None, timeline_id), "items": len(have)},
                     client_ip=client_ip(request))
    return {"ok": True}


@router.put("/items/{item_id}")
def update_item(project_id: int, timeline_id: int, item_id: int, body: ItemBody, request: Request, user: CurrentUser = Depends(current_user),
                conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    title, text, start, end, status = _clean(body)
    with tx(conn):
        p = _project(conn, user, project_id)
        item = _item(conn, project_id, timeline_id, item_id)
        if not _can_edit(conn, user, p, item):
            raise ApiError(403, "FORBIDDEN", "이 일정을 고칠 권한이 없습니다.")
        conn.execute("""UPDATE timeline_items SET title = ?, body = ?, start_date = ?, end_date = ?, status = ?,
                        updated_at = ?, updated_by = ? WHERE id = ?""",
                     (title, text, start, end, status, iso(at), user.id, item_id))
        audit.append(conn, at=at, action="timeline.update", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="project", target_id=project_id,
                     detail={**_detail(p, item_id, timeline_id), **({"status": [item["status"], status]} if item["status"] != status else {})},
                     client_ip=client_ip(request))
    return {"ok": True}


@router.delete("/items/{item_id}")
def delete_item(project_id: int, timeline_id: int, item_id: int, request: Request, user: CurrentUser = Depends(current_user),
                conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    with tx(conn):
        p = _project(conn, user, project_id)
        item = _item(conn, project_id, timeline_id, item_id)
        if not _can_edit(conn, user, p, item):
            raise ApiError(403, "FORBIDDEN", "이 일정을 지울 권한이 없습니다.")
        files = conn.execute("SELECT project_id, stored_name FROM timeline_files WHERE item_id = ?", (item_id,)).fetchall()
        conn.execute("DELETE FROM timeline_files WHERE item_id = ?", (item_id,))
        conn.execute("DELETE FROM timeline_items WHERE id = ?", (item_id,))
        audit.append(conn, at=at, action="timeline.delete", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="project", target_id=project_id,
                     detail={**_detail(p, item_id, timeline_id), **({"files": len(files)} if files else {})}, client_ip=client_ip(request))
    remove_stored(request.app.state.settings.uploads_dir, files)
    return {"ok": True}


# ---------- 문서 ----------

_CHUNK = 1024 * 1024
_MULTIPART_OVERHEAD = 64 * 1024


@router.post("/items/{item_id}/files")
async def upload_file(project_id: int, timeline_id: int, item_id: int, request: Request, user: CurrentUser = Depends(current_user),
                      conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    # 본문은 로그인 · 권한 · 크기를 확인한 뒤에 직접 읽는다 (images_api 와 같은 이유)
    p = _project(conn, user, project_id)
    item = _item(conn, project_id, timeline_id, item_id)
    if not _can_edit(conn, user, p, item):
        raise ApiError(403, "FORBIDDEN", "이 일정에 문서를 올릴 권한이 없습니다.")
    try:
        declared = int(request.headers["content-length"])
    except (KeyError, ValueError):
        raise ApiError(411, "LENGTH_REQUIRED", "요청 길이(Content-Length)가 필요합니다.") from None
    if declared > UPLOAD_MAX_BYTES + _MULTIPART_OVERHEAD:
        raise ApiError(413, "FILE_TOO_LARGE", "파일이 너무 큽니다.")
    async with request.form(max_files=1, max_fields=1) as form:
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise ApiError(400, "INVALID_INPUT", "입력값이 올바르지 않습니다.", {"fields": ["file"]})
        buf = bytearray()
        while chunk := await file.read(_CHUNK):
            buf += chunk
            if len(buf) > UPLOAD_MAX_BYTES:
                raise ApiError(413, "FILE_TOO_LARGE", "파일이 너무 큽니다.")
        filename = unicodedata.normalize("NFC", (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]).strip()
    data = bytes(buf)
    if not data:
        raise ApiError(400, "INVALID_INPUT", "빈 파일은 올릴 수 없습니다.")
    # 내용 검사는 오래 걸릴 수 있다 — 다른 요청이 기다리지 않게 스레드에서 기다린다 (6차 F7)
    ext, mime = await run_in_threadpool(doc_types.detect, data, filename, doc_types.enabled_groups(conn))  # 관리자가 끈 묶음은 받지 않는다
    name = f"{secrets.token_urlsafe(24)}.{ext}"
    uploads = request.app.state.settings.uploads_dir
    upload_quota.check(conn, uploads, user.id, len(data))  # 사람별 용량 · 남은 디스크 (보안 점검 2차 F6)
    path = image_store.write(image_store.timeline_path(uploads, project_id, name), data)
    original = filename[-200:]
    try:
        with tx(conn):
            # 올리는 사이 일정이 지워졌거나 스페이스가 잠겼거나 권한이 바뀌었을 수 있다
            p = _project(conn, user, project_id)
            if not _can_edit(conn, user, p, _item(conn, project_id, timeline_id, item_id)):
                raise ApiError(403, "FORBIDDEN", "이 일정에 문서를 올릴 권한이 없습니다.")
            if conn.execute("SELECT COUNT(*) FROM timeline_files WHERE item_id = ?", (item_id,)).fetchone()[0] >= TIMELINE_FILES_PER_ITEM:
                raise ApiError(409, "TOO_MANY", "문서는 일정 하나에 {max}개까지 올릴 수 있습니다.", params={"max": TIMELINE_FILES_PER_ITEM})
            cur = conn.execute(
                """INSERT INTO timeline_files (item_id, project_id, stored_name, original_name, mime_type, size_bytes, sha256,
                                               uploaded_at, uploaded_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (item_id, project_id, name, original, mime, len(data), hashlib.sha256(data).hexdigest(), iso(at), user.id))
            audit.append(conn, at=at, action="timeline.file_upload", actor_user_id=user.id, actor_login_id=user.login_id,
                         target_type="project", target_id=project_id,
                         detail={**_detail(p, item_id, timeline_id), "file_id": cur.lastrowid, "size": len(data), "type": ext,
                                 **({} if p["personal_of"] is not None else {"name": original})},
                         client_ip=client_ip(request))
    except BaseException:
        path.unlink(missing_ok=True)  # DB 에 못 넣었으면 파일도 남기지 않는다
        image_store.prune(uploads, path.parent)
        raise
    return {"id": cur.lastrowid}


def _file(conn: sqlite3.Connection, project_id: int, item_id: int, file_id: int) -> sqlite3.Row:  # item 은 _item 으로 타임라인을 이미 확인했다
    row = conn.execute("SELECT * FROM timeline_files WHERE id = ? AND item_id = ? AND project_id = ?",
                       (file_id, item_id, project_id)).fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "문서를 찾을 수 없습니다.")
    return row


@router.get("/items/{item_id}/files/{file_id}")
def download_file(project_id: int, timeline_id: int, item_id: int, file_id: int, request: Request, user: CurrentUser = Depends(current_user),
                  conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    p = _project(conn, user, project_id)
    _item(conn, project_id, timeline_id, item_id)
    f = _file(conn, project_id, item_id, file_id)
    pages_api.audit_after_reset(conn, user, p["personal_of"], "timeline_file", file_id, at)  # 6차 F31
    path = image_store.timeline_path(request.app.state.settings.uploads_dir, project_id, f["stored_name"])
    try:
        data = file_store.read(path)  # 디스크에는 암호문 (file_store)
    except FileNotFoundError:
        raise ApiError(404, "NOT_FOUND", "문서를 찾을 수 없습니다.") from None
    except FileSealError:
        data = b""  # 열 수 없으면(위변조 · 다른 키) 아래 해시 비교에서 막힌다
    if hashlib.sha256(data).hexdigest() != f["sha256"]:  # 올린 뒤 바뀐 파일은 내주지 않는다
        with tx(conn):
            audit.append(conn, at=at, action="file.integrity_fail", actor_user_id=user.id, actor_login_id=user.login_id,
                         target_type="project", target_id=project_id, detail={**_detail(p, item_id, timeline_id), "file_id": file_id},
                         client_ip=client_ip(request))
        raise ApiError(409, "FILE_INTEGRITY", "파일이 올린 뒤 바뀌어 내려받을 수 없습니다. 관리자에게 알려 주세요.")
    with tx(conn):
        audit.append(conn, at=at, action="timeline.file_download", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="project", target_id=project_id, detail={**_detail(p, item_id, timeline_id), "file_id": file_id},
                     client_ip=client_ip(request))
    return Response(data, media_type=f["mime_type"],
                    headers={"Cache-Control": "private, no-store", "Content-Disposition": file_store.disposition(f["original_name"])})


@router.delete("/items/{item_id}/files/{file_id}")
def delete_file(project_id: int, timeline_id: int, item_id: int, file_id: int, request: Request, user: CurrentUser = Depends(current_user),
                conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    with tx(conn):
        p = _project(conn, user, project_id)
        item = _item(conn, project_id, timeline_id, item_id)
        if not _can_edit(conn, user, p, item):
            raise ApiError(403, "FORBIDDEN", "이 일정의 문서를 지울 권한이 없습니다.")
        f = _file(conn, project_id, item_id, file_id)
        conn.execute("DELETE FROM timeline_files WHERE id = ?", (file_id,))
        audit.append(conn, at=at, action="timeline.file_delete", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="project", target_id=project_id, detail={**_detail(p, item_id, timeline_id), "file_id": file_id},
                     client_ip=client_ip(request))
    remove_stored(request.app.state.settings.uploads_dir, [f])
    return {"ok": True}
