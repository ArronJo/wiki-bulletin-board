"""페이지 권한 판정 한 곳 (docs/design/01 §3-6, FR-51 · 51-1 ~ 51-4, D-27).

| 할 일 | 누가 |
|---|---|
| 읽기 | 로그인한 모두 |
| 편집 · 이미지 올리기 | primary-owner (모든 페이지, 읽기 전용 포함), 등록자, 편집 권한을 받은 사람 (그 페이지 또는 상위 어느 페이지에서든 받은 것), 그 프로젝트의 편집자 (D-40) |
| 삭제 · 이동 | 관리자, 위의 편집할 수 있는 사람 |
| 지난 버전 되돌리기 · 편집 권한 주고 빼기 | 등록자만 |
| 복제 | primary-owner 만 |
| 프로젝트 만들기 · 이름 바꾸기 · 지우기 · 프로젝트 편집자 주고 빼기 | 관리자 (D-39) |

개인 스페이스(FR-145, privacy.py)는 위 표보다 앞선다 — 주인만 편집 · 삭제 · 이동한다. primary-owner 도 읽기만.
그래서 여기 판정 함수에 넘기는 page 행에는 personal_of(그 페이지 스페이스의 주인)가 있어야 한다.

primary-owner 를 뺀 관리자(owner)는 권한을 받아야 편집한다 (D-27 · D-29).
등록자가 삭제된 글(읽기 전용, FR-83-1)은 primary-owner 만 편집한다.
"""

from __future__ import annotations

import sqlite3
from typing import Mapping

from .sessions import CurrentUser


def is_read_only(page: Mapping) -> bool:
    return page["author_deleted_at"] is not None  # FR-83-1 — 등록자가 삭제됨


def is_author(user: CurrentUser, page: Mapping) -> bool:
    return page["author_id"] == user.id and not is_read_only(page)


def granted_on_chain(conn: sqlite3.Connection, page_id: int, user_id: int) -> bool:
    """그 페이지나 살아 있는 상위 어느 페이지에서 편집 권한을 받았는가 (상속, D-27)."""
    row = conn.execute(
        """WITH RECURSIVE up(id, parent_id) AS (
             SELECT id, parent_id FROM pages WHERE id = ?
             UNION
             SELECT p.id, p.parent_id FROM pages p JOIN up ON p.id = up.parent_id WHERE p.deleted_at IS NULL
           )
           SELECT 1 FROM page_editors e JOIN up ON e.page_id = up.id WHERE e.user_id = ? LIMIT 1""",
        (page_id, user_id),
    ).fetchone()
    return row is not None


def is_project_editor(conn: sqlite3.Connection, project_id: int, user_id: int) -> bool:
    return conn.execute("SELECT 1 FROM project_editors WHERE project_id = ? AND user_id = ?",
                        (project_id, user_id)).fetchone() is not None


def can_admin_projects(user: CurrentUser) -> bool:
    return user.is_admin


def _personal(user: CurrentUser, page: Mapping) -> bool | None:
    """개인 스페이스면 주인인지(True/False), 공개 스페이스면 None."""
    owner = page["personal_of"]
    return None if owner is None else owner == user.id


def can_edit(conn: sqlite3.Connection, user: CurrentUser, page: Mapping) -> bool:
    mine = _personal(user, page)
    if mine is not None:
        return mine and not is_read_only(page)
    if user.role == "primary-owner":  # 모든 페이지 (2026-11-18 요청자 결정, D-29)
        return True
    if is_read_only(page):
        return False
    return (page["author_id"] == user.id or is_project_editor(conn, page["project_id"], user.id)
            or granted_on_chain(conn, page["id"], user.id))


def can_manage(conn: sqlite3.Connection, user: CurrentUser, page: Mapping) -> bool:
    """삭제 · 이동."""
    if _personal(user, page) is not None:
        return can_edit(conn, user, page)
    return user.is_admin or can_edit(conn, user, page)


def can_restore(user: CurrentUser, page: Mapping) -> bool:
    return is_author(user, page)


def can_grant(user: CurrentUser, page: Mapping) -> bool:
    return is_author(user, page)


def can_duplicate(user: CurrentUser, page: Mapping | None = None) -> bool:
    if page is not None and _personal(user, page) is not None:
        return False  # 개인 스페이스의 글은 복제하지 않는다 (복제본이 어디에 생기든 공개될 수 있다)
    return user.role == "primary-owner"


def editable_ids(conn: sqlite3.Connection, user: CurrentUser, rows: list[Mapping]) -> set[int]:
    """여러 페이지를 한 번에 판정한다 (트리 · 삭제 계획). rows 에는 id · parent_id · author_id · author_deleted · personal_of 가 있어야 한다.
    상위 페이지는 rows 밖에 있을 수 있으므로 살아 있는 전체 트리로 거슬러 본다."""
    parent = {r[0]: r[1] for r in conn.execute("SELECT id, parent_id FROM pages WHERE deleted_at IS NULL")}
    granted = {r[0] for r in conn.execute("SELECT page_id FROM page_editors WHERE user_id = ?", (user.id,))}
    out: set[int] = set()
    rest = []
    for r in rows:
        mine = _personal(user, r)
        if mine is None:
            rest.append(r)
        elif mine and not r["author_deleted"]:
            out.add(r["id"])
    rows = rest
    if user.role == "primary-owner":
        return out | {r["id"] for r in rows}
    memo: dict[int, bool] = {}
    my_projects = {r[0] for r in conn.execute("SELECT project_id FROM project_editors WHERE user_id = ?", (user.id,))}
    project_of = {r[0]: r[1] for r in conn.execute("SELECT id, project_id FROM pages")} if my_projects else {}
    for r in rows:
        if r["author_deleted"]:
            continue
        if r["author_id"] == user.id or project_of.get(r["id"]) in my_projects:
            out.add(r["id"])
            continue
        if _granted_up(r["id"], parent, granted, memo):
            out.add(r["id"])
    return out


def _granted_up(page_id: int, parent: dict, granted: set[int], memo: dict[int, bool]) -> bool:
    """그 페이지나 위 페이지 중 하나에 편집자로 지정됐는가. 지나간 페이지의 답을 memo 에 남긴다 — 페이지마다 맨 위까지 따로 걸으면
    깊이의 제곱만큼 돌아, 깊게 쌓은 페이지 하나로 모두의 트리 열기가 느려졌다 (6차 F11)"""
    path: list[int] = []
    on_path: set[int] = set()
    cur, ans = page_id, False
    while cur is not None:
        if cur in memo:
            ans = memo[cur]
            break
        if cur in granted:
            ans = True
            break
        if cur in on_path:  # 고리 — 지정된 위 페이지가 없다
            break
        path.append(cur)
        on_path.add(cur)
        cur = parent.get(cur)
    for p in path:
        memo[p] = ans
    return ans
