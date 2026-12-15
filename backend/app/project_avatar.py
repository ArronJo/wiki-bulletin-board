"""프로젝트 아바타 — 고를 수 있는 색 · 아이콘 (FR-132, D-51).

값은 이름(키)만 저장한다. 화면은 frontend/src/lib/projectAvatar.ts 에서 같은 키를 색 · 아이콘으로 바꾼다.
두 목록이 같은지는 tests/test_project_avatar.py 가 확인한다.
None 은 기본값 — 색은 프로젝트 번호로, 아이콘 자리에는 이름 첫 글자.
"""

from __future__ import annotations

from .errors import ApiError

COLORS = ("blue", "emerald", "violet", "amber", "rose", "cyan", "indigo", "teal", "orange", "slate")

ICONS = (
    "book-open", "folder", "file-text", "lightbulb", "rocket", "briefcase", "shield", "landmark", "wallet",
    "chart-line", "users", "code", "server", "database", "megaphone", "calendar-days", "graduation-cap",
    "wrench", "globe", "heart-handshake",
)


def check(color: object, icon: object) -> tuple[str | None, str | None]:
    """화면 · API 에서 받은 값. 목록 밖이면 400."""
    if color is not None and color not in COLORS:
        raise ApiError(400, "INVALID_AVATAR", "고를 수 없는 색입니다.")
    if icon is not None and icon not in ICONS:
        raise ApiError(400, "INVALID_AVATAR", "고를 수 없는 아이콘입니다.")
    return color, icon  # type: ignore[return-value]


def lenient(value: object) -> tuple[str | None, str | None]:
    """가져온 파일의 값 — 목록 밖이면 거부하지 않고 기본값으로 (다른 버전에서 내보낸 파일)."""
    v = value if isinstance(value, dict) else {}
    color, icon = v.get("color"), v.get("icon")
    return (color if color in COLORS else None, icon if icon in ICONS else None)


def as_dict(row) -> dict:
    return {"color": row["avatar_color"], "icon": row["avatar_icon"]}
