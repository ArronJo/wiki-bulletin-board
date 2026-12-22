"""첫 화면 — "최근 작업"(내가 저장한 페이지, FR-136) · "최신 업데이트"(다른 사람이 저장한 페이지, FR-137).

- 기준은 내가 남긴 버전(page_versions.created_by)이다. 본 것 · 임시 저장은 세지 않는다 (열람 기록을 따로 남기지 않는다)
- 휴지통에 있는 페이지, 내보내기 · 가져오기로 잠긴 프로젝트의 페이지는 뺀다 (FR-127)
"""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends

from . import locks, privacy
from .deps import get_conn
from .pages_api import load_project
from .policy import RECENT_UPDATES_LIMIT, RECENT_WORK_LIMIT, STARRED_PAGES_LIMIT
from .sessions import CurrentUser, current_user

router = APIRouter(prefix="/api")


@router.get("/recent")
def recent_work(user: CurrentUser = Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    rows = conn.execute(
        """SELECT p.id, p.title, p.project_id, pr.name AS project_name,
                  MAX(v.created_at) AS my_saved_at, MIN(v.version_no) = 1 AS i_created,
                  p.updated_at, u.display_name AS updated_by_name
           FROM page_versions v
           JOIN pages p ON p.id = v.page_id
           JOIN projects pr ON pr.id = p.project_id
           JOIN users u ON u.id = p.updated_by
           WHERE v.created_by = ? AND p.deleted_at IS NULL AND p.import_job IS NULL
             AND p.project_id IN (""" + locks.OPEN_PROJECT_SQL + """)
             AND p.project_id IN (""" + privacy.LISTED_SQL + """)
           GROUP BY p.id ORDER BY my_saved_at DESC, p.id DESC LIMIT ?""",
        (user.id, user.id, RECENT_WORK_LIMIT),
    ).fetchall()
    return {"pages": [
        {"id": r["id"], "title": r["title"], "project_id": r["project_id"], "project_name": r["project_name"],
         "my_saved_at": r["my_saved_at"], "i_created": bool(r["i_created"]),
         "updated_at": r["updated_at"], "updated_by_name": r["updated_by_name"]}
        for r in rows
    ], "limit": RECENT_WORK_LIMIT}


@router.get("/favorites")
def favorites(user: CurrentUser = Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    """내가 별표한 페이지, 최근 별표 순 (FR-156). 지금 열 수 없는 페이지(휴지통 · 잠김 · 볼 수 없는 스페이스)는 뺀다."""
    rows = conn.execute(
        """SELECT p.id, p.title, p.project_id, pr.name AS project_name, s.starred_at
           FROM page_stars s
           JOIN pages p ON p.id = s.page_id
           JOIN projects pr ON pr.id = p.project_id
           WHERE s.user_id = ? AND p.deleted_at IS NULL AND p.import_job IS NULL
             AND p.project_id IN (""" + locks.OPEN_PROJECT_SQL + """)
             AND p.project_id IN (""" + privacy.LISTED_SQL + """)
           ORDER BY s.starred_at DESC, p.id DESC LIMIT ?""",
        (user.id, user.id, STARRED_PAGES_LIMIT),
    ).fetchall()
    return {"pages": [dict(r) for r in rows], "limit": STARRED_PAGES_LIMIT}


_EXCERPT_CHARS = 300  # 최신 업데이트 줄에 보낼 본문 앞부분 글자 수 (화면은 2~3줄)
_SCAN_CHUNK = 200  # 최신 업데이트를 훑을 때 한 번에 읽는 페이지 수
_SCAN_PAGES_MAX = 2000  # 최신 업데이트를 위해 훑는 페이지 수의 상한 — 넘으면 찾은 만큼만 보여 준다


@router.get("/recent/updates")
def recent_updates(user: CurrentUser = Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    """다른 사람이 최근에 저장한 페이지. 페이지마다 다른 사람의 가장 최근 저장 하나만.

    버전이 아니라 페이지를 마지막 수정 순(pages_updated 색인)으로 훑는다 (보안 점검 2차 F4) — 한 사람이 같은 페이지를
    수십만 번 저장해도 그 페이지는 한 줄이라 다른 사람의 첫 화면이 느려지지 않는다. 페이지마다 '나 아닌 사람의 마지막
    저장' 은 (page_id, version_no) 색인을 따라 한 줄만 읽는다. 다른 사람의 저장 시각은 그 페이지의 마지막 수정 시각보다
    늦을 수 없으므로, 모은 것 중 가장 늦은 12번째보다 마지막 수정이 이른 페이지가 나오면 거기서 멈춘다.
    """
    found: list[dict] = []
    before: tuple[str, int] = ("9999", 2**62)
    scanned = 0
    while scanned < _SCAN_PAGES_MAX:
        pages = conn.execute(
            """SELECT p.id, p.title, p.project_id, p.updated_at, pr.name AS project_name
               FROM pages p JOIN projects pr ON pr.id = p.project_id
               WHERE (p.updated_at < ? OR (p.updated_at = ? AND p.id < ?))
                 AND p.deleted_at IS NULL AND p.import_job IS NULL
                 AND p.project_id IN (""" + locks.OPEN_PROJECT_SQL + """)
                 AND (pr.personal_of IS NULL OR pr.personal_of = ?)
               ORDER BY p.updated_at DESC, p.id DESC LIMIT ?""",
            (before[0], before[0], before[1], user.id, _SCAN_CHUNK),
        ).fetchall()
        if not pages:
            break
        done = False
        for p in pages:
            scanned += 1
            if len(found) >= RECENT_UPDATES_LIMIT and p["updated_at"] < found[RECENT_UPDATES_LIMIT - 1]["saved_at"]:
                done = True  # 이 뒤 페이지는 다른 사람의 저장도 이보다 이르다
                break
            v = conn.execute(
                """SELECT v.version_no, v.created_at, u.display_name AS by_name
                   FROM page_versions v JOIN users u ON u.id = v.created_by
                   WHERE v.page_id = ? AND v.created_by != ? ORDER BY v.version_no DESC LIMIT 1""",
                (p["id"], user.id),
            ).fetchone()
            if v is not None:
                found.append({"id": p["id"], "title": p["title"], "project_id": p["project_id"],
                              "project_name": p["project_name"], "saved_at": v["created_at"], "by_name": v["by_name"],
                              "created": v["version_no"] == 1})
                found.sort(key=lambda x: (x["saved_at"], x["id"]), reverse=True)
                del found[RECENT_UPDATES_LIMIT:]
        before = (pages[-1]["updated_at"], pages[-1]["id"])
        if done or len(pages) < _SCAN_CHUNK:
            break
    out = found
    # 본문 앞부분 — 지금 버전의 검색용 글자(body_text, 이미지는 파일 이름으로 들어 있다). 화면이 3줄로 자른다
    for item in out:
        row = conn.execute(
            """SELECT substr(v.body_text, 1, ?) FROM pages p JOIN page_versions v ON v.id = p.current_version_id
               WHERE p.id = ?""", (_EXCERPT_CHARS, item["id"])).fetchone()
        item["excerpt"] = " ".join((row[0] if row else "").split())
    return {"pages": out, "limit": RECENT_UPDATES_LIMIT}


@router.get("/projects/{project_id}/recent")
def space_recent(project_id: int, user: CurrentUser = Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    """스페이스 대시보드의 최근 업데이트 (FR-173) — 누가 저장했든 마지막 수정 순.

    본문은 보내지 않는다. 남의 개인 스페이스 본문은 페이지를 열 때 감사 로그(page.view_private)를 남기고 보여 준다 (FR-145).
    """
    load_project(conn, project_id, viewer=user)  # 못 보면 404, 잠겼으면 423
    rows = conn.execute(
        """SELECT p.id, p.title, p.updated_at, u.display_name AS by_name, v.version_no = 1 AS created
           FROM pages p JOIN users u ON u.id = p.updated_by JOIN page_versions v ON v.id = p.current_version_id
           WHERE p.project_id = ? AND p.deleted_at IS NULL AND p.import_job IS NULL
           ORDER BY p.updated_at DESC, p.id DESC LIMIT ?""", (project_id, RECENT_UPDATES_LIMIT)).fetchall()
    return {"pages": [dict(r) | {"created": bool(r["created"])} for r in rows], "limit": RECENT_UPDATES_LIMIT}
