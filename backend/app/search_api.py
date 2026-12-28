"""검색 (FR-91~93). 휴지통 페이지는 색인에서 빠져 있다 (trash.py)."""

from __future__ import annotations

import re
import sqlite3
import threading
import time
from bisect import bisect_right

from fastapi import APIRouter, Depends

from .deps import get_conn
from .errors import ApiError
from . import locks, privacy
from .pages_api import ancestors
from .search_index import _skippable, compact as _compact  # 시험 · _locate 가 쓰는 이름 그대로
from .policy import (SEARCH_INDEX_MIN_CHARS, SEARCH_LIMIT, SEARCH_QUERY_MAX_CHARS, SEARCH_SHORT_PARALLEL,
                     SEARCH_SHORT_SECONDS)
from .sessions import CurrentUser, current_user

router = APIRouter(prefix="/api")


_LOCATE_CHUNK = 2048  # _locate 가 원문을 자르는 단위. 파이썬으로 글자마다 도는 것은 찾은 자리가 든 조각 하나뿐이다
# 검색 한 번이 미리보기를 만들려고 공백을 건너뛰며 훑는 글자 수의 합 — 결과 50개마다 본문 전체(최대 약 2백만 자)를 조각마다
# 바꿔 훑어, 요청 하나가 수 초씩 API 를 붙잡았다 (6차 F14). 다 쓰면 남은 결과의 미리보기는 본문 앞부분이다 (검색 결과는 그대로)
_SNIPPET_SCAN_BUDGET = 2_000_000


def _origin(text: str, starts: list[int], k: int) -> int:
    """비교용 글자의 k 번째가 원문 몇 번째 글자에서 왔는지. starts[c] = c 번째 조각의 비교용 시작 위치."""
    c = bisect_right(starts, k) - 1
    pos = starts[c]
    s = c * _LOCATE_CHUNK
    for off, ch in enumerate(text[s:s + _LOCATE_CHUNK]):
        if _skippable(ch):
            continue
        pos += len(ch.casefold())  # 대소문자를 접으면 글자 수가 늘 수 있다 ('ß' → 'ss')
        if k < pos:
            return s + off
    raise AssertionError("unreachable")


def _locate(text: str, q: str, scan_max: int | None = None) -> tuple[int, int] | None:
    """원문에서 찾은 범위. 그대로 없으면 공백을 건너뛰고 찾는다.

    조각마다 _compact(C 수준)로 바꿔 이어 찾고, 찾으면 바로 멈춘다. 예전에는 본문 전체(최대 약 2백만 자)를
    파이썬으로 한 글자씩 돌아 검색 결과 50개마다 그만큼 걸렸다 (보안 점검 F9, 2026-12-08)."""
    i = text.lower().find(q.lower())
    if i >= 0:
        return i, i + len(q)
    needle = _compact(q)
    if not needle:
        return None
    keep = len(needle) - 1  # 조각 경계에 걸친 일치를 찾으려고 앞 조각 끝을 이만큼 남긴다
    starts: list[int] = []
    tail, base = "", 0  # tail 은 비교용 위치 base 부터 이어진 글자
    for s in range(0, len(text) if scan_max is None else min(len(text), scan_max), _LOCATE_CHUNK):
        part = _compact(text[s:s + _LOCATE_CHUNK])
        starts.append(base + len(tail))
        win = tail + part
        j = win.find(needle)
        if j >= 0:
            j += base
            return _origin(text, starts, j), _origin(text, starts, j + len(needle) - 1) + 1
        cut = max(0, len(win) - keep)
        base += cut
        tail = win[cut:]
    return None


def _snippet(raw: str, q: str, width: int = 60, scan_max: int | None = None) -> str:
    found = _locate(raw, q, scan_max)
    text = raw.replace("\n", " ")
    if found is None:
        return text[: width * 2]
    start = max(0, found[0] - width)
    end = found[1] + width
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")


# 색인을 쓰지 못하는 짧은 검색(1~2글자)은 보이는 모든 페이지의 제목 · 본문을 훑는다 (보안 점검 2차 F5).
# 동시에 몇 개까지 받을지와 한 번에 쓸 수 있는 시간을 정해, 짧은 검색을 쏟아부어도 다른 요청이 멈추지 않게 한다.
# 넘으면 줄 세우지 않고 바로 503 — 더 길게 입력하면 색인으로 찾는다.
_slow_gate = threading.BoundedSemaphore(SEARCH_SHORT_PARALLEL)
_PROGRESS_STEPS = 10_000  # SQLite 가 이만큼 일할 때마다 시간을 본다
SLOW_BUSY_MESSAGE = "짧은 검색어 검색이 몰려 있습니다. 잠시 후 다시 시도하거나 세 글자 이상으로 검색하세요."
SLOW_TIMEOUT_MESSAGE = "검색어가 짧아 시간이 너무 오래 걸립니다. 세 글자 이상으로 검색하세요."


# 지금 짧은 검색을 하고 있는 사용자 — 한 사람이 자리를 하나만 쓴다. 한 사람이 짧은 검색을 이어 보내 전체 자리를 다 붙잡아
# 다른 사람의 짧은 검색이 모두 503 이 되었다 (6차 F33). 이미 하나 하고 있으면 그 사람만 503 이다
_slow_users: set[int] = set()
_slow_users_lock = threading.Lock()


def _find_slow(conn: sqlite3.Connection, q: str, user_id: int) -> list:
    with _slow_users_lock:
        if user_id in _slow_users:
            raise ApiError(503, "SEARCH_BUSY", SLOW_BUSY_MESSAGE)
        _slow_users.add(user_id)
    try:
        return _find_slow_gated(conn, q, user_id)
    finally:
        with _slow_users_lock:
            _slow_users.discard(user_id)


def _find_slow_gated(conn: sqlite3.Connection, q: str, user_id: int) -> list:
    if not _slow_gate.acquire(blocking=False):
        raise ApiError(503, "SEARCH_BUSY", SLOW_BUSY_MESSAGE)
    deadline = time.monotonic() + SEARCH_SHORT_SECONDS
    conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, _PROGRESS_STEPS)
    try:
        return _find(conn, q, user_id)
    except sqlite3.OperationalError:
        if time.monotonic() <= deadline:  # 시간 상한으로 멈춘 것이 아니다
            raise
        # 멈춘 곳에 따라 'interrupted' 가 아니라 'vtable constructor failed' 로 올라오기도 한다
        raise ApiError(503, "SEARCH_TIMEOUT", SLOW_TIMEOUT_MESSAGE) from None
    finally:
        conn.set_progress_handler(None, 0)
        _slow_gate.release()


def _find(conn: sqlite3.Connection, q: str, user_id: int) -> list:
    if len(q) >= SEARCH_INDEX_MIN_CHARS:
        # 문구 그대로 찾기 — 큰따옴표를 두 번 써서 FTS 문법을 막는다
        phrase = '"' + q.replace('"', '""') + '"'
        rows = conn.execute(
            """SELECT f.rowid AS id, f.title, f.body_text,
                      (f.title LIKE '%' || ? || '%' ESCAPE '\\') AS in_title
               FROM pages_fts f WHERE pages_fts MATCH ?
                 AND f.rowid IN (SELECT id FROM pages WHERE project_id IN (""" + locks.OPEN_PROJECT_SQL + """)
                                 AND project_id IN (""" + privacy.LISTED_SQL + """))
               ORDER BY in_title DESC, bm25(pages_fts) LIMIT ?""",
            (re.sub(r"([%_\\])", r"\\\1", q), phrase, user_id, SEARCH_LIMIT),
        ).fetchall()
    else:
        like = "%" + re.sub(r"([%_\\])", r"\\\1", q) + "%"
        rows = conn.execute(
            """SELECT f.rowid AS id, f.title, f.body_text, (f.title LIKE ? ESCAPE '\\') AS in_title
               FROM pages_fts f WHERE (f.title LIKE ? ESCAPE '\\' OR f.body_text LIKE ? ESCAPE '\\')
                 AND f.rowid IN (SELECT id FROM pages WHERE project_id IN (""" + locks.OPEN_PROJECT_SQL + """)
                                 AND project_id IN (""" + privacy.LISTED_SQL + """))
               ORDER BY in_title DESC, f.rowid DESC LIMIT ?""",
            (like, like, like, user_id, SEARCH_LIMIT),
        ).fetchall()

    # 띄어쓰기를 무시하고 더 찾는다 (FR-92-1). 그대로 일치한 결과를 앞에 두고 뒤에 잇는다
    needle = _compact(q)
    if len(rows) < SEARCH_LIMIT and needle:  # 검색어가 문장부호 · 기호뿐이면 건너뛴다 (빈 글자는 모든 페이지에 들어 있다)
        seen = {r["id"] for r in rows}
        # 저장할 때 만들어 둔 띄어쓰기 무시 색인(pages_compact_fts)에서 찾는다 — 검색마다 본문을 다시 계산하지 않는다 (F10).
        # 3자 이상은 trigram 색인으로, 그보다 짧으면 instr(C 수준 글자 찾기)로 훑는다
        if len(needle) >= 3:
            cond, args = "pages_compact_fts MATCH ?", ['"' + needle.replace('"', '""') + '"']
        else:
            cond, args = "(instr(c.title, ?) > 0 OR instr(c.body, ?) > 0)", [needle, needle]
        extra = conn.execute(
            """SELECT c.rowid AS id, f.title, f.body_text, instr(c.title, ?) > 0 AS in_title
               FROM pages_compact_fts c JOIN pages_fts f ON f.rowid = c.rowid
               WHERE """ + cond + """
                 AND c.rowid IN (SELECT id FROM pages WHERE project_id IN (""" + locks.OPEN_PROJECT_SQL + """)
                                 AND project_id IN (""" + privacy.LISTED_SQL + """))
               ORDER BY in_title DESC, c.rowid DESC LIMIT ?""",
            (needle, *args, user_id, SEARCH_LIMIT + len(seen)),
        ).fetchall()
        rows = [*rows, *(r for r in extra if r["id"] not in seen)][:SEARCH_LIMIT]
    return rows


@router.get("/search")
def search(q: str, user: CurrentUser = Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    q = " ".join(q.replace("\x00", " ").split())  # NUL 이 있으면 FTS5 가 문구를 거기서 자르고 오류를 낸다
    if not q:
        return {"query": q, "results": []}
    if len(q) > SEARCH_QUERY_MAX_CHARS:
        raise ApiError(400, "QUERY_TOO_LONG", "검색어는 {max}자까지입니다.", params={"max": SEARCH_QUERY_MAX_CHARS})

    needle = _compact(q)
    if len(q) >= SEARCH_INDEX_MIN_CHARS and (not needle or len(needle) >= 3):
        rows = _find(conn, q, user.id)
    else:
        rows = _find_slow(conn, q, user.id)

    results = []
    seen: dict = {}  # 결과들이 같은 위 페이지를 다시 읽지 않게 (6차 F10)
    budget = _SNIPPET_SCAN_BUDGET
    for r in rows:
        parent = conn.execute(
            "SELECT p.parent_id, p.project_id, pr.name FROM pages p JOIN projects pr ON pr.id = p.project_id WHERE p.id = ?",
            (r["id"],)).fetchone()
        results.append({
            "id": r["id"],
            "title": r["title"],
            "project": {"id": parent["project_id"], "name": parent["name"]} if parent else None,
            "path": [a["title"] for a in ancestors(conn, parent["parent_id"] if parent else None, seen)],
            "snippet": _snippet(r["body_text"], q, scan_max=budget),
        })
        budget = max(0, budget - len(r["body_text"]))
    return {"query": q, "results": results}
