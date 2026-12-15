"""프로젝트 잠금 판정 한 곳 (FR-127 · D-47).

내보내기 · 가져오기 작업이 도는 동안 그 프로젝트는 잠긴다. 잠긴 프로젝트의 페이지 · 이미지 · 프로젝트 정보는
누구에게도 열지 않는다 (423). 트리 · 검색 · 프로젝트 목록은 여기의 SQL 조건으로 거른다.
작업 자신은 이 판정을 거치지 않는 내부 함수로 읽고 쓴다.
"""

from __future__ import annotations

import sqlite3
from typing import Mapping

from .errors import ApiError
from .i18n import Msg

# 트리 · 검색이 쓰는 조건 — 열려 있는 프로젝트의 페이지만
OPEN_PROJECT_SQL = "SELECT id FROM projects WHERE lock_job IS NULL AND import_job IS NULL"

_KIND = {"export": Msg("내보내는 중"), "import": Msg("가져오는 중")}


def locked_error(kind: str | None) -> ApiError:
    return ApiError(423, "PROJECT_LOCKED",
                    "이 스페이스는 {kind}이라 잠시 쓸 수 없습니다. 작업이 끝나면 다시 열립니다.",
                    {"lock_kind": kind}, params={"kind": _KIND.get(kind or "", Msg("작업 중"))})


def ensure_open(project: Mapping) -> None:
    """projects 행(또는 lock_job · lock_kind · import_job 을 가진 행)이 잠겨 있으면 423."""
    if project["import_job"] is not None:
        raise ApiError(404, "PROJECT_NOT_FOUND", "스페이스를 찾을 수 없습니다.")  # 가져오는 중인 새 프로젝트는 없는 것으로
    if project["lock_job"] is not None:
        raise locked_error(project["lock_kind"])


def ensure_project_open(conn: sqlite3.Connection, project_id: int) -> None:
    row = conn.execute("SELECT lock_job, lock_kind, import_job FROM projects WHERE id = ?", (project_id,)).fetchone()
    if row is not None:
        ensure_open(row)
