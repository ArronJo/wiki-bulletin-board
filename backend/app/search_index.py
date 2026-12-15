"""검색 색인 — 페이지 제목 · 본문을 두 색인에 함께 넣고 뺀다 (search_api 가 찾는다).

| 표 | 내용 | 찾는 법 |
|---|---|---|
| `pages_fts` | 원문 그대로 (trigram) | 문구 그대로 찾기 (FR-91) |
| `pages_compact_fts` | 띄어쓰기 · 문장부호 · 기호를 뺀 글자 (`compact`, trigram) | 띄어쓰기 무시 찾기 (FR-92-1) |

`pages_compact_fts` 는 저장할 때 한 번 만든다. 예전에는 검색할 때마다 모든 페이지 본문에 파이썬 함수(wiki_compact)를 불러
검색 한 번이 전체 본문 길이만큼 걸렸다 — 큰 본문 몇 개로 모든 사람의 검색과 API 전체를 느리게 할 수 있었다 (보안 점검 F10).
색인을 쓰는 곳은 모두 이 모듈의 put · drop 을 부른다. 두 표가 어긋나면 기동 때 ensure 가 다시 만든다.
"""

from __future__ import annotations

import re
import sqlite3
import sys
import unicodedata
from itertools import islice


def _skippable(ch: str) -> bool:
    """띄어쓰기 무시 검색(FR-92-1)에서 건너뛰는 글자 — 줄바꿈을 뺀 공백, 문장부호(P*) · 기호(S*), 법령의 가운뎃점 'ㆍ'.
    'ㆍ'(U+318D)는 유니코드에서 한글 글자(아래아)로 분류돼 따로 넣는다 — '수립운용' 으로 '수립ㆍ운용' 이 찾힌다 (2026-11-25 요청자 지시).
    줄바꿈은 문단 · 표 칸의 경계라 넘어서 잇지 않는다. 화면 짝: frontend/src/lib/searchMatch.ts"""
    if ch == "\n":
        return False
    return ch.isspace() or ch == "\u318d" or unicodedata.category(ch)[0] in "PS"


# 빠르게: 자주 나오는 건너뛸 글자는 짧은 문자 묶음 하나로 먼저 지우고, 남은 '글자 · 숫자가 아닌 글자'(드물다)만 하나씩 판정한다.
# 규칙은 _skippable 하나다 — 아래 묶음은 속도를 위한 것일 뿐이다. (큰 문자 묶음 · 글자마다 표 찾기는 법령 본문 7.8MB 에
# 0.6 ~ 1.5초가 걸렸다, 2026-11-25 실측)
_COMMON_SKIP = re.compile(r"[^\S\n]+|[\u318d\u00b7.,:;!?'\"()\[\]{}<>「」『』〈〉《》〔〕【】‘’“”\-‐–—~*&%#@+=|\\/^_`$※·…]+")
_OTHER = re.compile(r"[^\w\n]")  # 남은 글자 중 글자 · 숫자가 아닌 것 (문장부호 · 기호 후보)


# 건너뛸 글자 전체를 지우는 표 — _skippable 로 모든 유니코드 글자를 한 번 판정해 만든다 (기동 때 약 0.1초).
# str.translate 는 C 에서 글자마다 표를 찾는다. 예전처럼 남은 글자마다 파이썬 lambda 를 부르면 기호(예: '¬')로 채운 본문이
# 검색 한 번마다 글자 수만큼 파이썬 호출을 만든다 (보안 점검 F10, 2026-12-08).
_SKIP_TABLE = dict.fromkeys(cp for cp in range(sys.maxunicode + 1) if _skippable(chr(cp)))
_OTHER_FEW = 256  # 남은 기호가 이보다 적으면 그것만 하나씩 지우는 편이 표로 전체를 훑는 것보다 빠르다 (법령처럼 기호가 드문 큰 본문)


def compact(text: str | None) -> str:
    """건너뛸 글자를 없앤 비교용 글자 (FR-92-1) — '보안 일치' → '보안일치', '수립ㆍ운용' → '수립운용'.
    글자마다 따로 정해지므로 원문을 어디서 잘라 붙여도 결과가 같다 (_locate 가 이것에 기댄다)."""
    t = _COMMON_SKIP.sub("", text or "")
    if _OTHER.search(t):
        if sum(1 for _ in islice(_OTHER.finditer(t), _OTHER_FEW)) < _OTHER_FEW:
            t = _OTHER.sub(lambda m: "" if _skippable(m.group()) else m.group(), t)  # 많아야 _OTHER_FEW 번
        else:
            t = t.translate(_SKIP_TABLE)
    return t.casefold()



def put(conn: sqlite3.Connection, page_id: int, title: str, body_text: str) -> None:
    """한 페이지를 두 색인에 넣는다 (있으면 바꾼다). 쓰기 트랜잭션 안에서 부른다."""
    drop(conn, [page_id])
    conn.execute("INSERT INTO pages_fts (rowid, title, body_text) VALUES (?, ?, ?)", (page_id, title, body_text))
    conn.execute("INSERT INTO pages_compact_fts (rowid, title, body) VALUES (?, ?, ?)",
                 (page_id, compact(title), compact(body_text)))


def drop(conn: sqlite3.Connection, page_ids: list[int]) -> None:
    """두 색인에서 뺀다 (휴지통 · 버리기)."""
    if not page_ids:
        return
    marks = ",".join("?" * len(page_ids))
    conn.execute(f"DELETE FROM pages_fts WHERE rowid IN ({marks})", page_ids)
    conn.execute(f"DELETE FROM pages_compact_fts WHERE rowid IN ({marks})", page_ids)


def ensure(conn: sqlite3.Connection) -> int:
    """기동할 때 부른다. pages_compact_fts 가 pages_fts 와 다르면(처음 · 옛 DB 복원) pages_fts 에서 다시 만든다.
    다시 만든 행 수를 돌려준다 (같으면 0)."""
    a = conn.execute("SELECT COUNT(*) FROM pages_fts").fetchone()[0]
    b = conn.execute("SELECT COUNT(*) FROM pages_compact_fts").fetchone()[0]
    if a == b and not conn.execute(
            "SELECT 1 FROM pages_fts f WHERE f.rowid NOT IN (SELECT rowid FROM pages_compact_fts) LIMIT 1").fetchone():
        return 0
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("DELETE FROM pages_compact_fts")
        n = 0
        for r in conn.execute("SELECT rowid, title, body_text FROM pages_fts").fetchall():
            conn.execute("INSERT INTO pages_compact_fts (rowid, title, body) VALUES (?, ?, ?)",
                         (r[0], compact(r[1]), compact(r[2])))
            n += 1
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
    return n
