"""스페이스 레이블 (FR-139) — 판정 · 읽기를 이 파일 한 곳에 둔다.

- 꼴: 앞뒤 공백을 떼고 소문자로. 띄어쓰기는 쓸 수 없다 (한 낱말 — 검색 · 모아 보기 기준이 되게)
- 길이 · 개수는 policy.py PROJECT_LABEL_MAX_LENGTH · PROJECT_LABEL_MAX_COUNT
"""

from __future__ import annotations

import sqlite3
import unicodedata

from .errors import ApiError
from .policy import PROJECT_LABEL_INPUT_MAX, PROJECT_LABEL_MAX_COUNT, PROJECT_LABEL_MAX_LENGTH


def _one(raw: object) -> str | None:
    if not isinstance(raw, str):
        return None
    t = unicodedata.normalize("NFC", raw).strip().lower()
    if not (1 <= len(t) <= PROJECT_LABEL_MAX_LENGTH) or any(c.isspace() for c in t):
        return None
    if any(unicodedata.category(c).startswith("C") for c in t):  # 제어 문자
        return None
    return t


def check(labels: list[str]) -> list[str]:
    """화면에서 받은 목록. 하나라도 틀리면 400. 같은 것은 하나로, 넣은 순서대로."""
    if len(labels) > PROJECT_LABEL_INPUT_MAX:  # 판정 전에 개수부터 — 큰 목록을 하나씩 보지 않는다 (보안 점검 F7)
        _too_many()
    out: dict[str, None] = {}  # 넣은 순서를 지키는 중복 제거 (목록의 'in' 은 O(N²))
    for raw in labels:
        t = _one(raw)
        if t is None:
            raise ApiError(400, "INVALID_LABEL",
                           "레이블은 띄어쓰기 없이 1~{max}자입니다: '{label}'",
                           params={"max": PROJECT_LABEL_MAX_LENGTH, "label": str(raw)[:40]})
        out[t] = None
        if len(out) > PROJECT_LABEL_MAX_COUNT:
            _too_many()
    return list(out)


def _too_many() -> None:
    raise ApiError(400, "TOO_MANY_LABELS", "레이블은 {max}개까지 붙일 수 있습니다.", params={"max": PROJECT_LABEL_MAX_COUNT})


def lenient(raw: object) -> list[str]:
    """가져오기 — 틀린 것은 버리고 나머지만 (내보낸 파일 하나 때문에 가져오기를 막지 않는다)."""
    out: list[str] = []
    for r in raw if isinstance(raw, list) else []:
        t = _one(r)
        if t and t not in out and len(out) < PROJECT_LABEL_MAX_COUNT:
            out.append(t)
    return out


def get(conn: sqlite3.Connection, project_id: int) -> list[str]:
    return [r[0] for r in conn.execute("SELECT label FROM project_labels WHERE project_id = ? ORDER BY label", (project_id,))]


def put(conn: sqlite3.Connection, project_id: int, labels: list[str]) -> None:
    conn.execute("DELETE FROM project_labels WHERE project_id = ?", (project_id,))
    conn.executemany("INSERT INTO project_labels (project_id, label) VALUES (?, ?)", [(project_id, t) for t in labels])
