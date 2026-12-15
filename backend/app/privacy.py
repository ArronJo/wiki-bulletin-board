"""개인 스페이스 판정 한 곳 (FR-145).

개인 스페이스(projects.personal_of)는 주인과 primary-owner 만 볼 수 있다.

| 누가 | 볼 수 있나 | 고칠 수 있나 | 목록(검색 · 최근 · 모든 스페이스 · 사용자별 글)에 보이나 |
|---|---|---|---|
| 주인 | O | O (스페이스 관리까지) | O |
| primary-owner | O — 페이지를 열 때마다 감사 로그 `page.view_private` | X (읽기 전용) | X — 트리 · 휴지통 · `나만의 스페이스` 화면에서만 |
| 그 밖의 사람 (owner 포함) | X — 없는 것과 같다 (404) | X | X |

- 페이지 · 스페이스를 하나 읽는 길은 pages_api.load_page · load_project 의 viewer 로 여기를 거친다.
- 여러 개를 읽는 길(트리 · 검색 · 최근 · 휴지통 …)은 아래 SQL 조건을 쓴다.
- 개인 스페이스에는 편집 권한을 줄 수 없다 (나만 보는 공간이므로).
"""

from __future__ import annotations

from typing import Mapping

from .errors import ApiError
from .sessions import CurrentUser


def can_view(user: CurrentUser, personal_of: int | None) -> bool:
    return personal_of is None or personal_of == user.id or user.role == "primary-owner"


def is_others_personal(user: CurrentUser, personal_of: int | None) -> bool:
    """남의 개인 스페이스 — primary-owner 가 보는 경우. 읽기 전용이고 볼 때 감사 로그를 남긴다."""
    return personal_of is not None and personal_of != user.id


def ensure_can_view(user: CurrentUser | None, row: Mapping) -> None:
    """user=None 은 서버 내부 작업 (판정하지 않는다). 못 보면 없는 것과 같게 404."""
    if user is None:
        return
    if not can_view(user, row["personal_of"]):
        if "title" in row.keys() and "project_id" in row.keys():
            raise ApiError(404, "PAGE_NOT_FOUND", "페이지를 찾을 수 없습니다.")
        raise ApiError(404, "PROJECT_NOT_FOUND", "스페이스를 찾을 수 없습니다.")


def ensure_no_grants(row: Mapping) -> None:
    if row["personal_of"] is not None:
        raise ApiError(409, "PERSONAL_SPACE", "개인 스페이스에는 편집 권한을 줄 수 없습니다.")


# 목록용 — 공개 스페이스 + 내 개인 스페이스 (primary-owner 도 남의 것은 목록에 나오지 않는다). 인자: (user.id,)
LISTED_SQL = "SELECT id FROM projects WHERE personal_of IS NULL OR personal_of = ?"

# 트리 · 휴지통용 — 볼 수 있는 스페이스 전부. 인자: (user.id, user.role)
VIEWABLE_SQL = "SELECT id FROM projects WHERE personal_of IS NULL OR personal_of = ? OR ? = 'primary-owner'"
