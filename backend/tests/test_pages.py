from __future__ import annotations

import pytest

from app.content import clean_body
from app.errors import ApiError
from tests.helpers import doc, login, new_page, setup_with_member


@pytest.fixture
def w(env):
    return setup_with_member(env)


def tree(client):
    return {r["id"]: (r["parent_id"], r["position"], r["title"]) for r in client.get("/api/pages/tree").json()}


# ---------- 생성 · 트리 · 보기 ----------

def test_create_and_view(w):
    client, _, _ = w
    a = new_page(client, "  개발   가이드 ")
    b = new_page(client, "배포", a)
    t = tree(client)
    assert t[a] == (None, 0, "개발 가이드") and t[b] == (a, 0, "배포")
    p = client.get(f"/api/pages/{b}").json()
    assert p["ancestors"] == [{"id": a, "title": "개발 가이드"}]
    assert p["version_no"] == 1 and p["can_edit"] and p["author"]["name"] == "관리자"


def test_title_rules(w):
    client, _, _ = w
    assert client.post("/api/pages", json={"title": "   ", "project_id": 1}).status_code == 400
    assert client.post("/api/pages", json={"title": "x" * 201, "project_id": 1}).status_code == 400
    assert client.post("/api/pages", json={"title": "x"}).json()["code"] == "PROJECT_REQUIRED"
    assert client.post("/api/pages", json={"title": "x", "project_id": 999}).status_code == 404
    assert client.post("/api/pages", json={"title": "x", "parent_id": 999}).status_code == 404


def test_login_required(w):
    client, _, _ = w
    client.cookies.clear()
    assert client.get("/api/pages/tree").status_code == 401


# ---------- 저장 · 권한 (FR-51) ----------

def test_only_author_can_edit(w):
    client, _, _ = w
    pid = new_page(client, "관리자 글")
    login(client, "kim")
    p = client.get(f"/api/pages/{pid}").json()
    assert p["can_edit"] is False and p["can_delete"] is False
    r = client.put(f"/api/pages/{pid}", json={"base_version_no": 1, "title": "x", "body": doc("x")})
    assert r.status_code == 403
    mine = new_page(client, "김 글")
    login(client, "chief")
    # primary-owner 는 모든 페이지를 편집한다 (D-29). owner 의 경우는 test_access.py
    p = client.get(f"/api/pages/{mine}").json()
    assert p["can_edit"] is True and p["can_delete"] is True and p["can_move"] is True
    r = client.put(f"/api/pages/{mine}", json={"base_version_no": 1, "title": "x", "body": doc("x")})
    assert r.status_code == 200


def test_save_creates_version_and_detects_conflict(w):
    client, _, _ = w
    pid = new_page(client, "문서")
    r = client.put(f"/api/pages/{pid}", json={"base_version_no": 1, "title": "문서 v2", "body": doc("안녕")})
    assert r.json() == {"version_no": 2}
    r = client.put(f"/api/pages/{pid}", json={"base_version_no": 1, "title": "옛 창", "body": doc("x")})
    assert r.status_code == 409 and r.json()["current_version_no"] == 2
    p = client.get(f"/api/pages/{pid}").json()
    assert p["title"] == "문서 v2" and p["body"]["content"][0]["content"][0]["text"] == "안녕"


# ---------- 본문 검사 (NFR-05) ----------

@pytest.mark.parametrize("href,kept", [
    ("https://example.com/a", True),
    ("http://example.com", True),
    ("/pages/3", True),
    ("javascript:alert(1)", False),
    ("JaVaScRiPt:alert(1)", False),
    ("//evil.example", False),
    ("data:text/html,x", False),
    (" javascript:alert(1)", False),
])
def test_link_href_filter(href, kept):
    body = {"type": "doc", "content": [{"type": "paragraph", "content": [
        {"type": "text", "text": "a", "marks": [{"type": "link", "attrs": {"href": href}}]}]}]}
    if kept:
        cleaned, _, _ = clean_body(body)
        assert cleaned["content"][0]["content"][0]["marks"][0]["attrs"]["href"] == href
    else:
        with pytest.raises(ApiError):
            clean_body(body)


def test_unknown_node_and_attrs():
    with pytest.raises(ApiError):
        clean_body({"type": "doc", "content": [{"type": "iframe", "attrs": {"src": "https://x"}}]})
    cleaned, _, _ = clean_body({"type": "doc", "content": [
        {"type": "paragraph", "attrs": {"onclick": "alert(1)", "style": "x"}}]})
    assert "attrs" not in cleaned["content"][0]


def test_image_keeps_width_only():
    src = "/api/images/" + "a" * 32 + ".png"
    body = {"type": "doc", "content": [{"type": "image", "attrs": {"src": src, "width": 320, "height": 180}}]}
    cleaned, _, _ = clean_body(body)
    assert cleaned["content"][0]["attrs"] == {"src": src, "width": 320}  # 세로는 비율로 — 저장하지 않는다
    body["content"][0]["attrs"]["width"] = 320.6  # 끌어서 바꾸면 소수로 온다
    assert clean_body(body)[0]["content"][0]["attrs"]["width"] == 321
    for bad in (0, 99999, "320px", True):
        body["content"][0]["attrs"]["width"] = bad
        assert "width" not in clean_body(body)[0]["content"][0]["attrs"]


def test_image_caption_kept_and_searchable():
    """FR-143 — 이미지 아래 설명글. 평문 · 글자 수 상한 · 검색 평문에 들어간다."""
    from app.policy import IMAGE_CAPTION_MAX_CHARS
    src = "/api/images/" + "a" * 32 + ".png"
    body = {"type": "doc", "content": [{"type": "image", "attrs": {"src": src, "caption": "3분기 매출 그래프"}}]}
    cleaned, _, plain = clean_body(body)
    assert cleaned["content"][0]["attrs"]["caption"] == "3분기 매출 그래프"
    assert "3분기 매출 그래프" in plain
    for bad in ("x" * (IMAGE_CAPTION_MAX_CHARS + 1), 3, ["a"]):
        body["content"][0]["attrs"]["caption"] = bad
        assert "caption" not in clean_body(body)[0]["content"][0]["attrs"]


def test_image_src_must_be_local():
    bad = {"type": "doc", "content": [{"type": "image", "attrs": {"src": "https://evil/x.png"}}]}
    with pytest.raises(ApiError):
        clean_body(bad)
    ok = {"type": "doc", "content": [{"type": "image", "attrs": {"src": "/api/images/" + "a" * 32 + ".png"}}]}
    clean_body(ok)


def test_child_pages_block_keeps_no_attrs_or_content():
    cleaned, _, plain = clean_body({"type": "doc", "content": [
        {"type": "childPages", "attrs": {"pageId": 7, "onclick": "x"}}]})
    assert cleaned["content"] == [{"type": "childPages"}]
    assert plain == ""


def test_child_pages_block_saved_via_api(w):
    client, _, _ = w
    pid = new_page(client, "문서")
    body = {"type": "doc", "content": [{"type": "childPages"}]}
    r = client.put(f"/api/pages/{pid}", json={"base_version_no": 1, "title": "문서", "body": body})
    assert r.status_code == 200
    assert client.get(f"/api/pages/{pid}").json()["body"] == body


def test_plain_text_extraction():
    _, _, plain = clean_body(doc("첫 줄", "둘째 줄"))
    assert plain == "첫 줄\n둘째 줄"


def test_plain_text_whitespace_is_linear():  # 보안 점검 F3
    import re
    import time
    from app.content import _squeeze_newlines
    old = lambda t: re.sub(r"[ \t]*\n[\s]*", "\n", t)  # 예전 정규식 — 결과가 같아야 한다
    for t in ["", "a", " a \t\n \n\t b \n", "a\r \n\x0b\n  b", "\n\n x\t\n", "가 \u3000\n\u3000나", "a \t"]:
        assert _squeeze_newlines(t) == old(t), repr(t)
    body = {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": " " * 200_000 + "x"}]}]}
    start = time.perf_counter()
    _, _, plain = clean_body(body)  # 예전에는 공백 2만 자에 0.28초 — 20만 자면 약 28초 (O(N²), 2026-12-08 실측)
    assert time.perf_counter() - start < 2 and plain == "x"


def test_body_checked_after_edit_right(w):  # 보안 점검 F3 — 권한이 없으면 본문을 보기 전에 거절한다
    client, _, _ = w
    pid = new_page(client, "관리자 글")
    login(client, "kim")
    bad = {"type": "doc", "content": [{"type": "script"}]}
    assert client.put(f"/api/pages/{pid}", json={"base_version_no": 1, "title": "x", "body": bad}).status_code == 403
    assert client.put("/api/pages/99999", json={"base_version_no": 1, "title": "x", "body": bad}).status_code == 404


def test_body_rejected_via_api(w):
    client, _, _ = w
    pid = new_page(client, "문서")
    bad = {"type": "doc", "content": [{"type": "script"}]}
    r = client.put(f"/api/pages/{pid}", json={"base_version_no": 1, "title": "x", "body": bad})
    assert r.status_code == 400 and r.json()["code"] == "INVALID_BODY"


# ---------- 이동 (FR-06~07) ----------

def test_move_reorder_and_reparent(w):
    client, _, _ = w
    a, b, c = new_page(client, "A"), new_page(client, "B"), new_page(client, "C")
    assert client.post(f"/api/pages/{c}/move", json={"new_parent_id": None, "new_position": 0}).status_code == 200
    t = tree(client)
    assert [t[i][1] for i in (c, a, b)] == [0, 1, 2]
    client.post(f"/api/pages/{b}/move", json={"new_parent_id": a, "new_position": 0})
    t = tree(client)
    assert t[b][0] == a and t[c][1] == 0 and t[a][1] == 1


def test_move_cycle_rejected(w):
    client, _, _ = w
    a = new_page(client, "A")
    b = new_page(client, "B", a)
    c = new_page(client, "C", b)
    r = client.post(f"/api/pages/{a}/move", json={"new_parent_id": c, "new_position": 0})
    assert r.status_code == 400 and r.json()["code"] == "MOVE_CYCLE"
    r = client.post(f"/api/pages/{a}/move", json={"new_parent_id": a, "new_position": 0})
    assert r.status_code == 400


def test_page_depth_is_limited_on_create_and_move(w, monkeypatch):
    """페이지 깊이 상한 (6차 F10 · F11) — 만들기 · 옮기기 모두"""
    from app import pages_api
    monkeypatch.setattr(pages_api, "PAGE_DEPTH_MAX", 3)
    client, _, _ = w
    a = new_page(client, "A")
    b = new_page(client, "B", a)
    c = new_page(client, "C", b)  # 3단계
    r = client.post("/api/pages", json={"title": "D", "parent_id": c})
    assert r.status_code == 409 and r.json()["code"] == "TOO_DEEP"
    x = new_page(client, "X")
    y = new_page(client, "Y", x)  # X 아래 2단계짜리 묶음
    r = client.post(f"/api/pages/{x}/move", json={"new_parent_id": b, "new_position": 0})
    assert r.status_code == 409 and r.json()["code"] == "TOO_DEEP"
    assert client.post(f"/api/pages/{x}/move", json={"new_parent_id": a, "new_position": 0}).status_code == 200
    assert y


def test_member_cannot_move_others_page(w):
    client, _, _ = w
    a = new_page(client, "관리자 글")
    login(client, "kim")
    assert client.post(f"/api/pages/{a}/move", json={"new_parent_id": None, "new_position": 0}).status_code == 403


# ---------- 버전 이력 (FR-31~33) ----------

def test_versions_and_restore(w):
    client, _, _ = w
    pid = new_page(client, "문서")
    client.put(f"/api/pages/{pid}", json={"base_version_no": 1, "title": "둘째", "body": doc("두 번째")})
    client.put(f"/api/pages/{pid}", json={"base_version_no": 2, "title": "셋째", "body": doc("세 번째")})
    vs = client.get(f"/api/pages/{pid}/versions").json()["versions"]
    assert [v["version_no"] for v in vs] == [3, 2, 1]
    assert client.get(f"/api/pages/{pid}/versions/2").json()["title"] == "둘째"

    r = client.post(f"/api/pages/{pid}/versions/2/restore", json={"base_version_no": 3})
    assert r.json() == {"version_no": 4}
    p = client.get(f"/api/pages/{pid}").json()
    assert p["title"] == "둘째" and p["body"]["content"][0]["content"][0]["text"] == "두 번째"
    vs = client.get(f"/api/pages/{pid}/versions").json()["versions"]
    assert vs[0]["restored_from"] == 2 and len(vs) == 4  # 지우지 않고 쌓였다
    # 옛 base 로는 충돌
    assert client.post(f"/api/pages/{pid}/versions/1/restore", json={"base_version_no": 3}).status_code == 409


def test_only_author_can_restore(w):
    client, _, _ = w
    pid = new_page(client, "문서")
    login(client, "kim")
    assert client.get(f"/api/pages/{pid}/versions").status_code == 200
    assert client.post(f"/api/pages/{pid}/versions/1/restore", json={"base_version_no": 1}).status_code == 403


def test_version_rows_cannot_change_through_api(w):
    # 이력 수정 API 가 없다 — 경로 목록으로 확인
    client, _, _ = w
    paths = {(m, r.path) for r in client.app.routes for m in getattr(r, "methods", set())}
    assert not any("versions" in p and m in ("PUT", "PATCH", "DELETE") for m, p in paths)


def test_tree_marks_never_saved_pages(env):  # FR-160-2
    client, _, _ = setup_with_member(env)
    p = new_page(client, "제목 없음")
    q = new_page(client, "빈 채로 저장")
    unsaved = lambda: {r["id"]: r["unsaved"] for r in client.get("/api/pages/tree").json()}
    assert unsaved()[p] is True and unsaved()[q] is True
    r = client.put(f"/api/pages/{p}", json={"base_version_no": 1, "title": "보고서", "body": doc("내용")})
    assert r.status_code == 200, r.text
    r = client.put(f"/api/pages/{q}", json={"base_version_no": 1, "title": "빈 채로 저장", "body": {"type": "doc", "content": [{"type": "paragraph"}]}})
    assert r.status_code == 200, r.text
    assert unsaved()[p] is False
    assert unsaved()[q] is False  # 빈 본문이라도 한 번 저장하면 '저장 전' 이 아니다
