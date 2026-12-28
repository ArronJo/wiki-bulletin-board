from __future__ import annotations

import pytest

from tests.helpers import doc, login, new_page, setup_with_member


@pytest.fixture
def w(env):
    client, _, _ = setup_with_member(env)
    a = new_page(client, "배포 가이드")
    client.put(f"/api/pages/{a}", json={"base_version_no": 1, "title": "배포 가이드",
                                        "body": doc("계정계획서 작성 안내", "50% 할인_코드")})
    b = new_page(client, "회의록")
    client.put(f"/api/pages/{b}", json={"base_version_no": 1, "title": "회의록", "body": doc("배포 일정을 정했다")})
    return client, a, b


def ids(client, q):
    return [r["id"] for r in client.get("/api/search", params={"q": q}).json()["results"]]


def test_substring_search_three_chars_or_more(w):
    client, a, _ = w
    assert ids(client, "계정계") == [a]          # 글자 일부 (trigram)
    assert ids(client, "획서 작성") == [a]


def test_short_query_uses_like(w):
    client, a, _ = w
    assert ids(client, "계정") == [a]            # 2글자 — 색인으로는 못 찾는 길이 (docs/design/01 §3-10)


def test_title_matches_first(w):
    client, a, b = w
    assert ids(client, "배포") == [a, b]


def test_special_chars_are_literal(w):
    client, a, _ = w
    assert ids(client, "50%") == [a]
    assert ids(client, "%") == [a]
    assert ids(client, "_코") == [a]
    assert ids(client, '"') == []
    assert client.get("/api/search", params={"q": 'a" OR "b'}).status_code == 200


def test_trashed_pages_excluded_and_restored(w):
    client, a, _ = w
    client.delete(f"/api/pages/{a}")
    assert ids(client, "계정계") == []
    batch = client.get("/api/admin/trash").json()[0]["batch"]
    client.post(f"/api/admin/trash/{batch}/restore")
    assert ids(client, "계정계") == [a]


def test_login_required_and_member_can_search(w):
    client, a, _ = w
    login(client, "kim")
    assert ids(client, "계정계") == [a]
    client.cookies.clear()
    assert client.get("/api/search", params={"q": "x"}).status_code == 401


def _save(client, title, *paragraphs):
    p = new_page(client, title)
    r = client.put(f"/api/pages/{p}", json={"base_version_no": 1, "title": title, "body": doc(*paragraphs)})
    assert r.status_code == 200, r.text
    return p


def test_ignores_spaces_and_keeps_exact_first(w):  # FR-92-1
    client, _, _ = w
    spaced = _save(client, "띄어 쓴 글", "이 문서는 보안 일치 항목이다")
    exact = _save(client, "붙여 쓴 글", "보안일치 항목")
    assert ids(client, "안일") == [exact, spaced]
    assert ids(client, "보안일치") == [exact, spaced]
    assert ids(client, "보 안 일 치") == [exact, spaced]
    assert ids(client, "어쓴") == [spaced]  # 제목도 띄어쓰기를 무시한다
    row = next(r for r in client.get("/api/search", params={"q": "안일"}).json()["results"] if r["id"] == spaced)
    assert "보안 일치" in row["snippet"]


def test_spaces_ignored_but_not_across_paragraphs(w):  # FR-92-1
    client, _, _ = w
    _save(client, "문단 나눔", "끝나는 말은 보안", "일치로 시작한다")
    assert ids(client, "보안일치") == []


def test_ignores_punctuation_and_middle_dots(w):  # FR-92-1 (2026-11-25 요청자 지시)
    client, _, _ = w
    p = _save(client, "보호대책", "정보보호대책을 수립ㆍ운용하여야 한다", "「전자금융거래법」(이하 \"법\") 제21조")
    q = _save(client, "가운뎃점", "계획 수립·운용 절차")  # U+00B7 가운뎃점
    assert sorted(ids(client, "수립운용")) == sorted([p, q])  # ㆍ(U+318D) · ·(U+00B7) 둘 다
    assert ids(client, "전자금융거래법이하법") == [p]   # 괄호 · 따옴표 · 낫표를 건너뛴다
    row = next(r for r in client.get("/api/search", params={"q": "수립운용"}).json()["results"] if r["id"] == p)
    assert "수립ㆍ운용" in row["snippet"]               # 미리보기는 원문 그대로 보인다
    assert client.get("/api/search", params={"q": "()「」"}).json()["results"] == []  # 문장부호뿐인 검색어는 다 찾지 않는다


def test_compact_search_hides_trash_and_others_personal(w):
    client, _, _ = w
    p = _save(client, "지울 글", "숨은 비밀 문구")
    assert ids(client, "은비") == [p]
    assert client.delete(f"/api/pages/{p}").status_code == 200
    assert ids(client, "은비") == []
    login(client, "kim")
    space = client.post("/api/projects/personal", json={}).json()["id"]
    q = new_page(client, "개인 글", project_id=space)
    client.put(f"/api/pages/{q}", json={"base_version_no": 1, "title": "개인 글", "body": doc("사적 메모 내용")})
    assert ids(client, "적메") == [q]
    login(client, "chief")
    assert ids(client, "적메") == []


def test_compact_and_locate_bounded(w):  # 보안 점검 F9 · F10
    import time
    from app.search_api import _compact, _locate, _snippet
    assert _compact("A ¬b∀ ㆍc_d") == "abcd" and _compact("Straße") == "strasse"
    text = "가" * 5000 + "보안 ¬ 일치" + "나" * 5000
    i, j = _locate(text, "보안일치")
    assert text[i:j] == "보안 ¬ 일치"  # 조각 경계를 넘어 찾은 자리도 원문 위치 그대로
    assert "보안 ¬ 일치" in _snippet(text, "보안일치")
    start = time.perf_counter()
    for _ in range(10):
        assert _locate("a" * 2_000_000 + "z q x", "zqx") == (2_000_000, 2_000_005)
        assert _locate("a" * 2_000_000, "zqx") is None  # 예전에는 한 번에 0.24초 (2026-12-08 실측)
        assert _compact("¬" * 1_000_000) == ""            # 예전에는 한 번에 0.16초
        assert _compact("가∀" * 500_000) == "가" * 500_000
    assert time.perf_counter() - start < 4  # 예전 구현이면 약 8초
    assert _locate("a" * 10_000 + "z q x", "zqx", scan_max=2048) is None  # 검색 한 번의 훑기 한도 (6차 F14)


def test_compact_index_follows_save_trash_restore_and_rebuilds(w):
    """띄어쓰기 무시 검색은 저장 때 만든 색인(pages_compact_fts)으로 찾는다 — 검색마다 본문을 계산하지 않는다 (F10)"""
    from app import search_index
    from app.db import connect
    client, _, _ = w
    settings = client.app.state.settings
    p = _save(client, "색인 글", "보안 일치 확인")
    assert ids(client, "안일") == [p]  # 2자 — instr
    assert ids(client, "보안일치") == [p]  # 3자 이상 — trigram
    _save_again = client.put(f"/api/pages/{p}", json={"base_version_no": 2, "title": "색인 글", "body": doc("바뀐 내용")})
    assert _save_again.status_code == 200
    assert ids(client, "보안일치") == [] and ids(client, "뀐내") == [p]  # 고치면 색인도 바뀐다
    assert client.delete(f"/api/pages/{p}").status_code == 200
    assert ids(client, "뀐내") == []
    t = client.get("/api/admin/trash").json()
    batch = (t["items"] if isinstance(t, dict) else t)[0]["batch"]
    assert client.post(f"/api/admin/trash/{batch}/restore").status_code == 200
    assert ids(client, "뀐내") == [p]  # 되살리면 색인에 돌아온다
    assert client.delete(f"/api/pages/{p}").status_code == 200
    conn = connect(settings.db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM pages_compact_fts WHERE rowid = ?", (p,)).fetchone()[0] == 0
        conn.execute("DELETE FROM pages_compact_fts")  # 옛 DB 를 복원한 것처럼 비운다
        assert search_index.ensure(conn) == conn.execute("SELECT COUNT(*) FROM pages_fts").fetchone()[0]
        assert search_index.ensure(conn) == 0  # 맞으면 다시 만들지 않는다
    finally:
        conn.close()


def test_short_search_is_bounded(w, monkeypatch):
    """색인을 못 쓰는 짧은 검색은 동시 실행 수와 시간에 상한이 있다 — 넘으면 줄 세우지 않고 503 (보안 점검 2차 F5)"""
    from app import search_api
    client, a, _ = w
    held = 0
    while search_api._slow_gate.acquire(blocking=False):
        held += 1
    try:
        r = client.get("/api/search", params={"q": "계정"})
        assert r.status_code == 503 and r.json()["code"] == "SEARCH_BUSY"
        assert ids(client, "계정계") == [a]  # 색인을 쓰는 검색은 상한과 상관없다
    finally:
        for _ in range(held):
            search_api._slow_gate.release()
    monkeypatch.setattr(search_api, "SEARCH_SHORT_SECONDS", -1)  # 시작하자마자 시간이 다 된 것처럼
    monkeypatch.setattr(search_api, "_PROGRESS_STEPS", 1)
    r = client.get("/api/search", params={"q": "계정"})
    assert r.status_code == 503 and r.json()["code"] == "SEARCH_TIMEOUT"
    monkeypatch.undo()
    assert ids(client, "계정") == [a]  # 상한이 풀리고 연결도 그대로 쓸 수 있다
    # 한 사람은 짧은 검색 자리를 하나만 쓴다 — 이미 하고 있으면 그 사람만 503 (6차 F33)
    me = client.get("/api/auth/me").json()["id"]
    search_api._slow_users.add(me)
    try:
        assert client.get("/api/search", params={"q": "계정"}).json()["code"] == "SEARCH_BUSY"
    finally:
        search_api._slow_users.discard(me)
    assert ids(client, "계정") == [a]


def test_nul_in_query_is_not_an_error(w):
    client = w[0]
    assert client.get("/api/search?q=abc%00def").status_code == 200
    assert client.get("/api/search?q=%00").json()["results"] == []
