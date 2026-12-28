"""페이지 트리 · 보기 · 생성 · 저장 · 이동 (docs/design/05. API 명세.md §2-3, FR-01~33)."""

from __future__ import annotations

import json
import sqlite3
import time
import unicodedata
from urllib.parse import urlsplit
from datetime import datetime
from typing import Iterable

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from . import audit, collab, image_store, locks, privacy, search_index
from .access import can_duplicate, can_edit, can_grant, can_manage, can_restore, editable_ids, is_read_only
from .content import EMPTY_DOC, clean_body, external_image_srcs, image_names
from .db import iso, parse_iso, tx
from .deps import client_ip, get_conn, now
from .errors import ApiError
from .policy import ADMIN_RESET_WATCH, EXPORT_PAGES_MAX, PAGE_DEPTH_MAX, PAGE_WIDTH_MODES, TITLE_MAX_LENGTH
from .sessions import CurrentUser, current_user
from .system_api import get_setting

router = APIRouter(prefix="/api/pages")


# ---------- 공통 ----------

def clean_title(title: str) -> str:
    # NFC: macOS 입력처럼 한글이 자모로 풀려 와도 같은 제목으로 본다
    t = " ".join(unicodedata.normalize("NFC", title).split())
    if not (1 <= len(t) <= TITLE_MAX_LENGTH):
        raise ApiError(400, "INVALID_TITLE", "제목은 1~{max}자여야 합니다.", params={"max": TITLE_MAX_LENGTH})
    return t


def ensure_title_free(conn: sqlite3.Connection, title: str, project_id: int, except_id: int | None = None) -> None:
    """같은 프로젝트의 살아 있는 다른 페이지가 같은 제목을 쓰고 있으면 409 (FR-04-1 · D-38).
    DB 유일 색인(schema_009)과 같은 비교."""
    row = conn.execute(
        "SELECT id FROM pages WHERE project_id = ? AND lower(title) = lower(?) AND deleted_at IS NULL AND id IS NOT ?",
        (project_id, title, except_id),
    ).fetchone()
    if row:
        raise ApiError(409, "DUPLICATE_TITLE", "이 스페이스에 '{title}' 제목의 페이지가 이미 있습니다.", {"page_id": row["id"]},
                       params={"title": title})


def load_project(conn: sqlite3.Connection, project_id: int, include_locked: bool = False, *,
                 viewer: CurrentUser | None) -> sqlite3.Row:
    """include_locked — 내보내기 · 가져오기 작업 자신만 쓴다. 그 밖에는 잠긴 프로젝트면 423 (locks.py).
    viewer — 보는 사람. 개인 스페이스를 못 보면 404 (privacy.py). None 은 서버 내부 작업뿐이다."""
    row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if row is None:
        raise ApiError(404, "PROJECT_NOT_FOUND", "스페이스를 찾을 수 없습니다.")
    privacy.ensure_can_view(viewer, row)
    if not include_locked:
        locks.ensure_open(row)
    return row


def load_page(conn: sqlite3.Connection, page_id: int, include_deleted: bool = False,
              include_locked: bool = False, *, viewer: CurrentUser | None) -> sqlite3.Row:
    """viewer — 보는 사람. 개인 스페이스의 페이지를 못 보면 404 (privacy.py). None 은 서버 내부 작업뿐이다."""
    row = conn.execute(
        """SELECT p.*, a.display_name AS author_name, a.deleted_at AS author_deleted_at,
                  u.display_name AS updated_by_name, v.version_no, pr.name AS project_name,
                  pr.lock_job, pr.lock_kind, pr.import_job AS project_import_job, pr.personal_of
           FROM pages p
           JOIN projects pr ON pr.id = p.project_id
           JOIN users a ON a.id = p.author_id
           JOIN users u ON u.id = p.updated_by
           LEFT JOIN page_versions v ON v.id = p.current_version_id
           WHERE p.id = ?""",
        (page_id,),
    ).fetchone()
    if row is None or (row["deleted_at"] and not include_deleted):
        raise ApiError(404, "PAGE_NOT_FOUND", "페이지를 찾을 수 없습니다.")
    privacy.ensure_can_view(viewer, row)
    if not include_locked:
        locks.ensure_open({"lock_job": row["lock_job"], "lock_kind": row["lock_kind"], "import_job": row["project_import_job"]})
    return row


def ancestors(conn: sqlite3.Connection, parent_id: int | None, cache: dict | None = None) -> list[dict]:
    """위 페이지들 (맨 위부터). cache — 여러 번 부를 때 같은 페이지를 다시 읽지 않게 함께 쓰는 dict (검색 결과 50개, 6차 F10)"""
    chain: list[dict] = []
    seen: set[int] = set()
    while parent_id is not None and parent_id not in seen:
        seen.add(parent_id)
        if cache is not None and parent_id in cache:
            r = cache[parent_id]
        else:
            r = conn.execute("SELECT id, title, parent_id FROM pages WHERE id = ?", (parent_id,)).fetchone()
            if cache is not None:
                cache[parent_id] = r
        if r is None:
            break
        chain.append({"id": r["id"], "title": r["title"]})
        parent_id = r["parent_id"]
    return list(reversed(chain))


def set_fts(conn: sqlite3.Connection, page_id: int, title: str, body_text: str) -> None:
    search_index.put(conn, page_id, title, body_text)  # 원문 · 띄어쓰기 무시 두 색인 (F10)


def renumber(conn: sqlite3.Connection, parent_id: int | None, ordered_ids: list[int]) -> None:
    for pos, pid in enumerate(ordered_ids):
        conn.execute("UPDATE pages SET position = ? WHERE id = ?", (pos, pid))


def live_children(conn: sqlite3.Connection, parent_id: int | None, project_id: int | None = None) -> list[int]:
    """살아 있는 자식 순서대로. 최상위(parent_id 없음)는 프로젝트마다 따로 — project_id 가 있어야 한다."""
    if parent_id is None:
        if project_id is None:
            raise ValueError("최상위 페이지 목록에는 project_id 가 필요하다")
        return [r[0] for r in conn.execute(
            "SELECT id FROM pages WHERE parent_id IS NULL AND project_id = ? AND deleted_at IS NULL ORDER BY position, id",
            (project_id,),
        )]
    return [r[0] for r in conn.execute(
        "SELECT id FROM pages WHERE parent_id = ? AND deleted_at IS NULL ORDER BY position, id", (parent_id,)
    )]


def _height(conn: sqlite3.Connection, page_id: int) -> int:
    """그 페이지부터 가장 깊은 살아 있는 하위까지의 단계 수 (그 페이지만 있으면 1)"""
    return conn.execute(
        """WITH RECURSIVE sub(id, d) AS (SELECT ?, 1 UNION ALL SELECT p.id, sub.d + 1 FROM pages p JOIN sub ON p.parent_id = sub.id
                                         WHERE p.deleted_at IS NULL AND sub.d <= ?)
           SELECT MAX(d) FROM sub""", (page_id, PAGE_DEPTH_MAX)).fetchone()[0]


def subtree_ids(conn: sqlite3.Connection, page_id: int) -> list[int]:
    """그 페이지와 살아 있는 모든 하위."""
    return [r[0] for r in conn.execute(
        """WITH RECURSIVE sub(id) AS (SELECT ? UNION SELECT p.id FROM pages p JOIN sub ON p.parent_id = sub.id
                                      WHERE p.deleted_at IS NULL)
           SELECT id FROM sub""", (page_id,))]


def add_version(conn, page_id: int, title: str, raw: str, plain: str, user_id: int, at: datetime,
                restored_from: int | None = None) -> int:
    no = conn.execute("SELECT COALESCE(MAX(version_no), 0) + 1 FROM page_versions WHERE page_id = ?",
                      (page_id,)).fetchone()[0]
    cur = conn.execute(
        """INSERT INTO page_versions (page_id, version_no, title, body_json, body_text, created_at, created_by,
                                      restored_from_version_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (page_id, no, title, raw, plain, iso(at), user_id, restored_from),
    )
    conn.execute(
        "UPDATE pages SET title = ?, current_version_id = ?, updated_at = ?, updated_by = ? WHERE id = ?",
        (title, cur.lastrowid, iso(at), user_id, page_id),
    )
    set_fts(conn, page_id, title, plain)
    return no


# ---------- API ----------

def _title_detail(title: str, personal_of: int | None) -> dict:
    """감사 로그는 관리자가 본다 — 개인 스페이스 페이지의 제목은 남기지 않는다 (FR-145)."""
    return {"title": title} if personal_of is None else {"personal": True}


def audit_after_reset(conn: sqlite3.Connection, user: CurrentUser, personal_of: int | None, target_type: str,
                      target_id, at: datetime) -> None:
    """자기 개인 스페이스의 내용을 읽었고, 관리자가 임시 비밀번호를 발급한 뒤(ADMIN_RESET_WATCH 안)라면 남긴다 (auth_api.reset_views 가
    본인에게 알린다). 페이지 보기만 남기면 편집 연결 · 타임라인 · 파일로 읽을 때 알림이 빠졌다 (6차 F24 · F31)"""
    if personal_of is None or personal_of != user.id:
        return
    row = conn.execute("SELECT admin_reset_at FROM users WHERE id = ?", (user.id,)).fetchone()
    if row and row["admin_reset_at"] and parse_iso(row["admin_reset_at"]) + ADMIN_RESET_WATCH > at:
        s = conn.execute("SELECT client_ip FROM sessions WHERE id_hash = ?", (user.session_hash,)).fetchone()
        with tx(conn):
            audit.append(conn, at=at, action="page.view_after_reset", actor_user_id=user.id, actor_login_id=user.login_id,
                         target_type=target_type, target_id=target_id, detail={"reset_at": row["admin_reset_at"]},
                         client_ip=s["client_ip"] if s else None)


def _audit_private_view(conn: sqlite3.Connection, user: CurrentUser, p: sqlite3.Row, at: datetime,
                        version_no: int | None = None) -> None:
    """primary-owner 가 남의 개인 스페이스 페이지를 열면 남긴다 (FR-145).
    자기 개인 스페이스라도 관리자가 임시 비밀번호를 발급한 뒤(ADMIN_RESET_WATCH 안)라면 남긴다 — 그 임시 비밀번호를 받은
    관리자가 본인인 척 로그인해 열었을 수 있다. 본인이 로그인하면 이 기록을 알린다 (보안 점검 2차 F17, auth_api.reset_views)"""
    if p["personal_of"] is not None and p["personal_of"] == user.id:
        audit_after_reset(conn, user, p["personal_of"], "page", p["id"], at)
        return
    if not privacy.is_others_personal(user, p["personal_of"]):
        return
    with tx(conn):
        audit.append(conn, at=at, action="page.view_private", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="page", target_id=p["id"],
                     detail={"owner_user_id": p["personal_of"], **({"version_no": version_no} if version_no else {})})


def _empty_body_raw() -> str:
    """create_page 가 첫 버전에 넣는 빈 본문 — 같은 함수로 만들어 저장된 글자와 똑같다"""
    return clean_body(EMPTY_DOC)[1]


@router.get("/tree")
def tree(user: CurrentUser = Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    rows = conn.execute(
        """SELECT p.id, p.project_id, p.parent_id, p.position, p.title, p.author_id,
                  (a.deleted_at IS NOT NULL) AS author_deleted, pr.personal_of,
                  (v.version_no = 1 AND v.body_json = ?) AS unsaved
           FROM pages p JOIN users a ON a.id = p.author_id JOIN projects pr ON pr.id = p.project_id
                LEFT JOIN page_versions v ON v.id = p.current_version_id
           WHERE p.deleted_at IS NULL AND p.project_id IN (""" + locks.OPEN_PROJECT_SQL + """)
             AND p.project_id IN (""" + privacy.VIEWABLE_SQL + """)
           ORDER BY p.project_id, p.parent_id, p.position, p.id""",
        (_empty_body_raw(), user.id, user.role),
    )
    out = [dict(r) for r in rows]
    for d in out:
        d["author_deleted"] = bool(d["author_deleted"])
        # 아직 한 번도 저장하지 않은 새 페이지 (FR-160-2) — 만들 때의 첫 버전(빈 본문) 그대로. 트리에서 흐리게 보인다
        d["unsaved"] = bool(d["unsaved"])
    # 끌어서 옮길 수 있는지 (access.py). 판정은 이동 API 가 다시 한다
    movable = editable_ids(conn, user, out)
    for d in out:
        # 개인 스페이스는 주인만 옮긴다 (movable 이 판정). 공개 스페이스는 관리자도
        d["can_move"] = d["id"] in movable or (user.is_admin and d["personal_of"] is None)
        del d["personal_of"]
    return out


@router.get("/{page_id}")
def get_page(page_id: int, user: CurrentUser = Depends(current_user), conn: sqlite3.Connection = Depends(get_conn),
             at: datetime = Depends(now)):
    p = load_page(conn, page_id, viewer=user)
    _audit_private_view(conn, user, p, at)
    body = conn.execute("SELECT body_json FROM page_versions WHERE id = ?", (p["current_version_id"],)).fetchone()
    return {
        "id": p["id"],
        "project": {"id": p["project_id"], "name": p["project_name"], "personal": p["personal_of"] is not None},
        "parent_id": p["parent_id"],
        "title": p["title"],
        "width_mode": p["width_mode"],
        "body": json.loads(body["body_json"]) if body else EMPTY_DOC,
        "version_no": p["version_no"],
        # 아직 한 번도 저장하지 않은 새 페이지 (FR-160-2, 트리의 unsaved 와 같은 판정) — 편집 화면이 '제목 없음' 을 비워 두는 데 쓴다
        "unsaved": p["version_no"] == 1 and body is not None and body["body_json"] == _empty_body_raw(),
        "author": {"id": p["author_id"], "name": p["author_name"], "deleted": is_read_only(p)},
        "updated_by": {"id": p["updated_by"], "name": p["updated_by_name"]},
        "source_author": p["source_author"],  # 가져온 파일에 적힌 값 — 표시용, 검증되지 않았다 (D-67)
        "created_at": p["created_at"],
        "updated_at": p["updated_at"],
        "ancestors": ancestors(conn, p["parent_id"]),
        "has_children": bool(live_children(conn, p["id"])),
        "read_only": is_read_only(p),
        "can_edit": can_edit(conn, user, p),
        "can_delete": can_manage(conn, user, p),
        "can_move": can_manage(conn, user, p),
        "can_grant": can_grant(user, p),
        "can_duplicate": can_duplicate(user, p),
        "has_draft": collab.has_draft(conn, p["id"]),
        "starred": conn.execute("SELECT 1 FROM page_stars WHERE user_id = ? AND page_id = ?",
                                (user.id, p["id"])).fetchone() is not None,
        # 남의 개인 스페이스는 목록에 두지 않으므로 별표도 받지 않는다 (FR-145)
        "can_star": not privacy.is_others_personal(user, p["personal_of"]),
    }


class CreateBody(BaseModel):
    parent_id: int | None = None
    project_id: int | None = None  # 최상위 페이지일 때 필요. 하위 페이지는 부모의 프로젝트를 따른다
    title: str


@router.post("")
def create_page(body: CreateBody, request: Request, user: CurrentUser = Depends(current_user),
                conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    title = clean_title(body.title)
    _, raw, plain = clean_body(EMPTY_DOC)
    with tx(conn):
        if body.parent_id is not None:
            parent = load_page(conn, body.parent_id, viewer=user)  # 부모가 살아 있어야 한다
            project_id, personal_of = parent["project_id"], parent["personal_of"]
            if len(ancestors(conn, body.parent_id)) + 1 > PAGE_DEPTH_MAX:  # 부모까지의 단계 + 새 페이지
                raise ApiError(409, "TOO_DEEP", "페이지는 {max}단계까지 내려 만들 수 있습니다.", params={"max": PAGE_DEPTH_MAX})
        elif body.project_id is not None:
            project = load_project(conn, body.project_id, viewer=user)
            project_id, personal_of = project["id"], project["personal_of"]
        else:
            raise ApiError(400, "PROJECT_REQUIRED", "최상위 페이지는 스페이스를 정해야 합니다.")
        if privacy.is_others_personal(user, personal_of):  # primary-owner 도 남의 개인 스페이스에는 못 쓴다
            raise ApiError(403, "FORBIDDEN", "다른 사람의 개인 스페이스에는 페이지를 만들 수 없습니다.")
        ensure_title_free(conn, title, project_id)
        pos = len(live_children(conn, body.parent_id, project_id))
        cur = conn.execute(
            """INSERT INTO pages (project_id, parent_id, position, title, author_id, created_at, updated_at, updated_by)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (project_id, body.parent_id, pos, title, user.id, iso(at), iso(at), user.id),
        )
        pid = cur.lastrowid
        add_version(conn, pid, title, raw, plain, user.id, at)
        audit.append(conn, at=at, action="page.create", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="page", target_id=pid,
                     detail={**_title_detail(title, personal_of), "parent_id": body.parent_id, "project_id": project_id},
                     client_ip=client_ip(request))
    return {"id": pid}


class SaveBody(BaseModel):
    base_version_no: int
    title: str
    body: dict


def link_images(conn: sqlite3.Connection, page_id: int, names: Iterable[str]) -> None:
    """이 페이지가 다른 페이지에 올린 파일을 쓴다고 남긴다 (image_refs) — 원본 페이지를 지워도 여기서 계속 보이게."""
    conn.executemany("INSERT OR IGNORE INTO image_refs (image_id, page_id) SELECT id, ? FROM images WHERE stored_name = ? AND page_id <> ?",
                     [(page_id, name, page_id) for name in names])


def image_in_live_page(conn: sqlite3.Connection, user: CurrentUser, image_id: int) -> bool:
    """원본 페이지가 휴지통에 있어도, 이 사람이 볼 수 있는 살아 있는 다른 페이지가 이 파일을 쓰는가."""
    return conn.execute("SELECT 1 FROM image_refs r JOIN pages p ON p.id = r.page_id WHERE r.image_id = ? AND p.deleted_at IS NULL "
                        "AND p.project_id IN (" + privacy.VIEWABLE_SQL + ") LIMIT 1", (image_id, user.id, user.role)).fetchone() is not None


def ensure_images_usable(conn: sqlite3.Connection, user: CurrentUser, cleaned: dict, page_id: int, current_version_id: int | None) -> None:
    """본문에 새로 넣은 이미지 이름을 DB 와 맞춘다 — 없는 이미지 · 남의 개인 스페이스 이미지는 받지 않는다 (FR-145).
    이미 저장된 본문에 있던 이미지는 검사하지 않는다. 원본이 지워졌어도 나머지 내용은 저장할 수 있어야 한다."""
    row = conn.execute("SELECT body_json FROM page_versions WHERE id = ?", (current_version_id,)).fetchone()
    kept = image_names(json.loads(row["body_json"])) if row else set()
    added = image_names(cleaned) - kept
    for name in added:
        img = conn.execute(
            """SELECT pr.personal_of FROM images i JOIN pages p ON p.id = i.page_id JOIN projects pr ON pr.id = p.project_id
               WHERE i.stored_name = ?""", (name,)).fetchone()
        if img is None or privacy.is_others_personal(user, img["personal_of"]):
            raise ApiError(400, "INVALID_IMAGE", "본문에 쓸 수 없는 이미지가 있습니다. 이미지를 다시 올려 주세요.")
    link_images(conn, page_id, added)


def ensure_external_images_allowed(conn: sqlite3.Connection, cleaned: dict, current_version_id: int | None) -> None:
    """외부 이미지가 꺼져 있으면 새로 넣지 못한다 (FR-150-1). 이미 있던 것은 그대로 두어 다른 내용을 저장할 수 있게 한다."""
    if get_setting(conn, "external_image") == "on":
        return
    row = conn.execute("SELECT body_json FROM page_versions WHERE id = ?", (current_version_id,)).fetchone()
    kept = external_image_srcs(json.loads(row["body_json"])) if row else set()
    if external_image_srcs(cleaned) - kept:
        raise ApiError(409, "EXTERNAL_IMAGE_OFF", "외부 이미지가 꺼져 있어 새로 넣을 수 없습니다. 관리자에게 문의하세요.")


_EXTERNAL_DNS_BUDGET = 5.0  # 저장 한 번에 외부 이미지 이름을 조회하는 시간 합 (초)


def ensure_external_images_public(cleaned: dict) -> None:
    """외부 이미지 주소의 이름을 조회해 사내(공인 아닌) 주소로 풀리면 받지 않는다. 이름의 글자만 보면 gitlab.회사.com 같은 사내
    주소를 넣어, 보는 사람의 브라우저가 사내 서버에 요청하게 할 수 있었다 (6차 F39). 조회하지 못하면(망분리 · 시간 초과) 받는다 —
    판정할 수 없는 것으로 저장을 막지 않는다. 저장한 뒤 이름이 가리키는 주소가 바뀌는 것은 막지 못한다 — 남는 위험은 응답을 볼 수
    없는 이미지 GET 뿐이고 기능도 기본 꺼짐이라 그대로 둔다 (2026-12-18 요청자 결정)"""
    from . import link_preview  # 함수 안 — 외부 이미지가 없으면 부르지 않는다
    deadline = time.monotonic() + _EXTERNAL_DNS_BUDGET
    for host in sorted({urlsplit(s).hostname or "" for s in external_image_srcs(cleaned)} - {""}):
        left = deadline - time.monotonic()
        if left <= 0:
            return
        try:
            link_preview._public_ip(host, 443, min(left, 2.0))
        except link_preview.PreviewError as e:
            if str(e) == "private_address":
                raise ApiError(400, "EXTERNAL_IMAGE_INTERNAL", "사내 주소를 가리키는 외부 이미지는 넣을 수 없습니다.") from None


@router.put("/{page_id}")
def save_page(page_id: int, body: SaveBody, request: Request, user: CurrentUser = Depends(current_user),
              conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    title = clean_title(body.title)
    # 본문 검사는 권한을 본 뒤에 한다 — 편집 권한이 없는 사람의 큰 본문으로 서버 시간을 쓰지 않게 (보안 점검 F3).
    # 검사 · 외부 이미지 이름 조회는 쓰기 트랜잭션 밖에서 한다 — 느린 DNS 가 DB 쓰기를 붙잡지 않게 (6차 F39)
    if not can_edit(conn, user, load_page(conn, page_id, viewer=user)):
        raise ApiError(403, "FORBIDDEN", "이 페이지를 편집할 권한이 없습니다.")
    cleaned, raw, plain = clean_body(body.body)
    ensure_external_images_public(cleaned)
    with tx(conn):
        p = load_page(conn, page_id, viewer=user)
        if not can_edit(conn, user, p):
            raise ApiError(403, "FORBIDDEN", "이 페이지를 편집할 권한이 없습니다.")
        if p["version_no"] != body.base_version_no:
            raise ApiError(409, "VERSION_CONFLICT", "다른 곳에서 먼저 저장되었습니다.",
                           {"current_version_no": p["version_no"]})
        ensure_images_usable(conn, user, cleaned, page_id, p["current_version_id"])
        ensure_external_images_allowed(conn, cleaned, p["current_version_id"])
        ensure_title_free(conn, title, p["project_id"], page_id)
        no = add_version(conn, page_id, title, raw, plain, user.id, at)
        # 공동 편집: 저장한 사람 외에 그 사이 초안을 고친 사람들도 남긴다 (FR-21-4)
        who = collab.take_contributors(conn, page_id)
        audit.append(conn, at=at, action="page.update", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="page", target_id=page_id,
                     detail={"version_no": no, **_title_detail(title, p["personal_of"]), "contributors": who},
                     client_ip=client_ip(request))
    return {"version_no": no}


class WidthBody(BaseModel):
    width_mode: str


@router.put("/{page_id}/width")
def set_page_width(page_id: int, body: WidthBody, request: Request, user: CurrentUser = Depends(current_user),
                   conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    """페이지 가로 폭 (FR-153). 본문이 아니라 보이는 방식이라 버전을 만들지 않는다."""
    if body.width_mode not in PAGE_WIDTH_MODES:
        raise ApiError(400, "INVALID_WIDTH", "페이지 폭은 좁게 또는 넓게만 고를 수 있습니다.")
    with tx(conn):
        p = load_page(conn, page_id, viewer=user)
        if not can_edit(conn, user, p):
            raise ApiError(403, "FORBIDDEN", "이 페이지를 편집할 권한이 없습니다.")
        if p["width_mode"] != body.width_mode:
            conn.execute("UPDATE pages SET width_mode = ? WHERE id = ?", (body.width_mode, page_id))
            audit.append(conn, at=at, action="page.width", actor_user_id=user.id, actor_login_id=user.login_id,
                         target_type="page", target_id=page_id,
                         detail={"from": p["width_mode"], "to": body.width_mode, **_title_detail(p["title"], p["personal_of"])},
                         client_ip=client_ip(request))
    return {"width_mode": body.width_mode}


# 별표(즐겨찾기) — 사람마다의 편의 설정이라 감사 로그에 남기지 않는다 (FR-156, FR-138 과 같다)
@router.put("/{page_id}/star")
def star_page(page_id: int, user: CurrentUser = Depends(current_user),
              conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    with tx(conn):
        # 내보내기 · 가져오기로 잠겨 있어도 별표는 붙인다 (내용을 건드리지 않는다). 새로 가져오는 중인 것은 아직 없는 것
        p = load_page(conn, page_id, include_locked=True, viewer=user)
        if p["project_import_job"] or p["import_job"]:
            raise ApiError(404, "PAGE_NOT_FOUND", "페이지를 찾을 수 없습니다.")
        if privacy.is_others_personal(user, p["personal_of"]):
            raise ApiError(403, "FORBIDDEN", "다른 사람의 개인 스페이스 페이지에는 별표를 붙일 수 없습니다.")
        conn.execute("INSERT OR IGNORE INTO page_stars (user_id, page_id, starred_at) VALUES (?, ?, ?)",
                     (user.id, page_id, iso(at)))
    return {"starred": True}


@router.delete("/{page_id}/star")
def unstar_page(page_id: int, user: CurrentUser = Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    with tx(conn):
        conn.execute("DELETE FROM page_stars WHERE user_id = ? AND page_id = ?", (user.id, page_id))
    return {"starred": False}


@router.delete("/{page_id}/draft")
def discard_draft(page_id: int, request: Request, user: CurrentUser = Depends(current_user),
                  conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    """저장하지 않은 공동 초안을 버리고 마지막 저장 버전으로 돌아간다 (FR-21-5)."""
    with tx(conn):
        p = load_page(conn, page_id, viewer=user)
        if not can_edit(conn, user, p):
            raise ApiError(403, "FORBIDDEN", "이 페이지를 편집할 권한이 없습니다.")
        collab.reset(conn, page_id, at)
        audit.append(conn, at=at, action="page.discard_draft", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="page", target_id=page_id, client_ip=client_ip(request))
    collab.notify_reset(request.app.state.settings, request.app.state.collab_secret, page_id)
    return {"ok": True}


class MoveBody(BaseModel):
    new_parent_id: int | None = None
    new_project_id: int | None = None  # 최상위로 옮길 때 어느 프로젝트로. 없으면 지금 프로젝트
    new_position: int


@router.post("/{page_id}/move")
def move_page(page_id: int, body: MoveBody, request: Request, user: CurrentUser = Depends(current_user),
              conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    with tx(conn):
        p = load_page(conn, page_id, viewer=user)
        if not can_manage(conn, user, p):
            raise ApiError(403, "FORBIDDEN", "이 페이지를 옮길 권한이 없습니다.")
        if body.new_parent_id is not None:
            target = load_page(conn, body.new_parent_id, viewer=user)
            to_project, to_personal = target["project_id"], target["personal_of"]
            # FR-07 — 자기 자신이나 자기 하위 아래로는 못 옮긴다
            chain = {a["id"] for a in ancestors(conn, body.new_parent_id)} | {body.new_parent_id}
            if page_id in chain:
                raise ApiError(400, "MOVE_CYCLE", "자기 자신이나 하위 페이지 아래로는 옮길 수 없습니다.")
            if len(chain) + _height(conn, page_id) > PAGE_DEPTH_MAX:
                raise ApiError(409, "TOO_DEEP", "페이지는 {max}단계까지 내려 만들 수 있습니다.", params={"max": PAGE_DEPTH_MAX})
        elif body.new_project_id is not None:
            target = load_project(conn, body.new_project_id, viewer=user)
            to_project, to_personal = target["id"], target["personal_of"]
        else:
            to_project, to_personal = p["project_id"], p["personal_of"]
        from_project, old_parent = p["project_id"], p["parent_id"]
        # 다른 부모 · 스페이스로 옮기기는 작성자 · 관리자만 (2026-12-08 요청자 결정, 보안 점검 F20).
        # 편집 권한만 받은 사람이 자기가 쓴 페이지 아래로 옮기면 그 위에서 물려받는 권한을 자기가 나눠 줄 수 있게 되고,
        # 작성자가 권한을 회수해도 남았다. 같은 부모 안의 순서 바꾸기는 편집 가능자도 그대로 할 수 있다
        if (body.new_parent_id, to_project) != (old_parent, from_project) and not (user.is_admin or p["author_id"] == user.id):
            raise ApiError(403, "MOVE_AUTHOR_ONLY", "다른 위치로 옮기는 것은 작성자나 관리자만 할 수 있습니다. 같은 위치 안의 순서는 바꿀 수 있습니다.")
        moved = [page_id]
        if to_project != from_project and to_personal is not None:
            # 개인 스페이스로는 내 개인 스페이스에, 내가 쓴 글만 옮긴다 — 남의 글을 숨기지 못하게 (FR-145)
            if to_personal != user.id:
                raise ApiError(403, "FORBIDDEN", "다른 사람의 개인 스페이스로는 옮길 수 없습니다.")
            ids = subtree_ids(conn, page_id)
            marks = ",".join("?" * len(ids))
            if conn.execute(f"SELECT 1 FROM pages WHERE id IN ({marks}) AND author_id != ? LIMIT 1",
                            (*ids, user.id)).fetchone():
                raise ApiError(409, "NOT_ALL_MINE", "다른 사람이 쓴 페이지가 섞여 있어 개인 스페이스로 옮길 수 없습니다.")
            # 페이지에 딸린 남의 글(댓글 · 올린 파일 · 고친 버전)도 함께 옮겨져 그 사람이 볼 수도 지울 수도 없게 됐다 —
            # 남의 것이 하나라도 있으면 옮기지 않는다 (보안 점검 2차 F14, trash.restore 와 같은 규칙)
            if conn.execute(
                f"""SELECT 1 FROM page_comments WHERE page_id IN ({marks}) AND author_id != ?
                    UNION ALL SELECT 1 FROM images WHERE page_id IN ({marks}) AND uploaded_by != ?
                    UNION ALL SELECT 1 FROM page_versions WHERE page_id IN ({marks}) AND created_by != ? LIMIT 1""",
                    (*ids, user.id, *ids, user.id, *ids, user.id)).fetchone():
                raise ApiError(409, "OTHERS_CONTENT",
                               "다른 사람이 쓴 댓글 · 올린 파일 · 고친 내용이 있어 개인 스페이스로 옮길 수 없습니다.")
        if to_project != from_project:
            # 하위까지 함께 옮긴다. 옮겨 갈 프로젝트에 같은 제목이 있으면 하나도 옮기지 않는다 (D-38)
            moved = subtree_ids(conn, page_id)
            marks = ",".join("?" * len(moved))
            clash = conn.execute(
                f"""SELECT m.title FROM pages m JOIN pages o ON o.project_id = ? AND lower(o.title) = lower(m.title)
                    AND o.deleted_at IS NULL WHERE m.id IN ({marks}) ORDER BY m.title""",
                (to_project, *moved)).fetchall()
            if clash:
                titles = [r[0] for r in clash]
                raise ApiError(409, "DUPLICATE_TITLE",
                               "옮겨 갈 스페이스에 같은 제목의 페이지가 있어 옮길 수 없습니다: {titles}", {"titles": titles},
                               params={"titles": ", ".join(f"'{t}'" for t in titles)})
            conn.execute(f"UPDATE pages SET project_id = ? WHERE id IN ({marks})", (to_project, *moved))
        siblings = [i for i in live_children(conn, body.new_parent_id, to_project) if i != page_id]
        pos = max(0, min(body.new_position, len(siblings)))
        siblings.insert(pos, page_id)
        conn.execute("UPDATE pages SET parent_id = ? WHERE id = ?", (body.new_parent_id, page_id))
        renumber(conn, body.new_parent_id, siblings)
        if (old_parent, from_project) != (body.new_parent_id, to_project):
            renumber(conn, old_parent, live_children(conn, old_parent, from_project))
        detail = {"from_parent_id": old_parent, "to_parent_id": body.new_parent_id, "position": pos}
        if to_project != from_project:
            detail |= {"from_project_id": from_project, "to_project_id": to_project, "page_ids": moved}
        audit.append(conn, at=at, action="page.move", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="page", target_id=page_id, detail=detail, client_ip=client_ip(request))
    if to_project != from_project:  # 커밋 뒤에 옮긴다. 실패해도 이미지를 열 때 locate 가 다시 옮긴다
        image_store.settle(conn, request.app.state.settings.uploads_dir, moved)
    return {"ok": True}


# ---------- 버전 이력 (FR-31~33) ----------

@router.get("/{page_id}/versions")
def list_versions(page_id: int, user: CurrentUser = Depends(current_user),
                  conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    p = load_page(conn, page_id, viewer=user)
    _audit_private_view(conn, user, p, at)  # 버전마다의 제목이 나간다 — 페이지를 연 것과 같이 남긴다 (FR-145)
    rows = conn.execute(
        """SELECT v.version_no, v.title, v.created_at, u.display_name AS created_by_name, v.source_author,
                  r.version_no AS restored_from
           FROM page_versions v JOIN users u ON u.id = v.created_by
           LEFT JOIN page_versions r ON r.id = v.restored_from_version_id
           WHERE v.page_id = ? ORDER BY v.version_no DESC""",
        (page_id,),
    )
    return {
        "page": {"id": p["id"], "title": p["title"], "ancestors": ancestors(conn, p["parent_id"]),
                 "version_no": p["version_no"], "can_restore": can_restore(user, p)},
        "versions": [dict(r) for r in rows],
    }


@router.get("/{page_id}/versions/{version_no}")
def get_version(page_id: int, version_no: int, user: CurrentUser = Depends(current_user),
                conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    p = load_page(conn, page_id, viewer=user)
    _audit_private_view(conn, user, p, at, version_no)
    v = conn.execute(
        """SELECT v.version_no, v.title, v.body_json, v.created_at, u.display_name AS created_by_name
           FROM page_versions v JOIN users u ON u.id = v.created_by
           WHERE v.page_id = ? AND v.version_no = ?""",
        (page_id, version_no),
    ).fetchone()
    if v is None:
        raise ApiError(404, "VERSION_NOT_FOUND", "버전을 찾을 수 없습니다.")
    return {
        "page": {"id": p["id"], "title": p["title"], "ancestors": ancestors(conn, p["parent_id"]),
                 "version_no": p["version_no"], "can_restore": can_restore(user, p)},
        "version_no": v["version_no"],
        "title": v["title"],
        "body": json.loads(v["body_json"]),
        "created_at": v["created_at"],
        "created_by_name": v["created_by_name"],
    }


class RestoreBody(BaseModel):
    base_version_no: int


@router.post("/{page_id}/versions/{version_no}/restore")
def restore_version(page_id: int, version_no: int, body: RestoreBody, request: Request,
                    user: CurrentUser = Depends(current_user), conn: sqlite3.Connection = Depends(get_conn),
                    at: datetime = Depends(now)):
    with tx(conn):
        p = load_page(conn, page_id, viewer=user)
        if not can_restore(user, p):  # 되돌리기는 등록자만 (D-27)
            raise ApiError(403, "FORBIDDEN", "이 페이지를 되돌릴 권한이 없습니다.")
        if p["version_no"] != body.base_version_no:
            raise ApiError(409, "VERSION_CONFLICT", "다른 곳에서 먼저 저장되었습니다.",
                           {"current_version_no": p["version_no"]})
        v = conn.execute("SELECT * FROM page_versions WHERE page_id = ? AND version_no = ?",
                         (page_id, version_no)).fetchone()
        if v is None:
            raise ApiError(404, "VERSION_NOT_FOUND", "버전을 찾을 수 없습니다.")
        ensure_title_free(conn, v["title"], p["project_id"], page_id)  # 그 사이 다른 페이지가 옛 제목을 가져갔을 수 있다
        # 기존 버전을 덮어쓰지 않고 새 버전으로 쌓는다 (FR-33)
        no = add_version(conn, page_id, v["title"], v["body_json"], v["body_text"], user.id, at, restored_from=v["id"])
        collab.reset(conn, page_id, at)  # 되돌린 내용이 공동 초안의 새 출발점이 된다
        audit.append(conn, at=at, action="page.restore", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="page", target_id=page_id, detail={"from_version_no": version_no, "version_no": no},
                     client_ip=client_ip(request))
    collab.notify_reset(request.app.state.settings, request.app.state.collab_secret, page_id)
    return {"version_no": no}


# ---------------------------------------------------------------- 전달용 내보내기 기록

class ExportLogBody(BaseModel):
    page_ids: list[int]
    format: str  # html · docx · pdf · md
    layout: str  # per-page · single


@router.post("/export-log")
def export_log(body: ExportLogBody, request: Request, user: CurrentUser = Depends(current_user),
               conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    """전달용 내보내기(HTML · Word · PDF · MD)는 브라우저가 만든다 — 서버는 무엇을 내보냈는지만 남긴다 (2026-11-21 요청자 지시).
    본문은 이미 GET /api/pages/{id} 로 받은 것이고, 여기서 다시 볼 수 있는지 확인한다 (못 보는 것이 섞이면 404).
    감사 로그에는 페이지 번호 · 수 · 형식만 — 제목은 남기지 않는다 (개인 스페이스 제목 금지, FR-145)."""
    if body.format not in ("html", "docx", "pdf", "md") or body.layout not in ("per-page", "single"):
        raise ApiError(400, "INVALID_EXPORT", "내보내기 형식이 올바르지 않습니다.")
    ids = list(dict.fromkeys(body.page_ids))  # 순서 유지 · 중복 제거
    if not ids or len(ids) > EXPORT_PAGES_MAX:
        raise ApiError(400, "INVALID_EXPORT", "페이지는 1~{max}개를 내보낼 수 있습니다.", params={"max": EXPORT_PAGES_MAX})
    projects = {load_page(conn, pid, viewer=user)["project_id"] for pid in ids}
    with tx(conn):
        audit.append(conn, at=at, action="page.export", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="page", target_id=ids[0],
                     detail={"format": body.format, "layout": body.layout, "count": len(ids),
                             "projects": sorted(projects), "page_ids": ids},
                     client_ip=client_ip(request))
    return {"ok": True}
