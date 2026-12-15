"""페이지별 편집 권한 · 상속 · 복제 (FR-51-1 ~ 51-4, D-27)."""

from __future__ import annotations

import pytest

from tests.helpers import add_user, doc, login, new_page, setup_with_member
from tests.test_images import png_bytes


@pytest.fixture
def w(env):
    """admin(primary-owner) · kim(member) · lee(member) · boss(owner). kim 으로 로그인한 상태."""
    client, clock, settings = setup_with_member(env)
    ids = {r["login_id"]: r["id"] for r in client.get("/api/users").json()}
    ids["lee"] = add_user(settings, "lee")
    ids["boss"] = add_user(settings, "boss", role="owner")
    login(client, "kim")
    return client, ids, settings


def save(client, pid, title="x", body=None):
    base = client.get(f"/api/pages/{pid}").json()["version_no"]
    return client.put(f"/api/pages/{pid}", json={"base_version_no": base, "title": title, "body": body or doc("본문")})


def grant(client, pid, uid):
    return client.post(f"/api/pages/{pid}/editors", json={"user_id": uid})


def test_grant_lets_user_edit_but_not_restore_or_grant(w):
    client, ids, _ = w
    a = new_page(client, "kim 글")
    login(client, "lee")
    assert save(client, a, "lee 수정").status_code == 403
    login(client, "kim")
    assert grant(client, a, ids["lee"]).status_code == 200
    login(client, "lee")
    page = client.get(f"/api/pages/{a}").json()
    assert page["can_edit"] and page["can_delete"] and page["can_move"] and not page["can_grant"]
    assert save(client, a, "lee 수정").status_code == 200
    # 되돌리기 · 권한 주기는 등록자만
    assert client.post(f"/api/pages/{a}/versions/1/restore", json={"base_version_no": 2}).status_code == 403
    assert grant(client, a, ids["chief"]).status_code == 403


def test_grant_inherits_to_all_descendants_including_others_pages(w):
    client, ids, _ = w
    top = new_page(client, "kim 상위")
    login(client, "chief")
    child = new_page(client, "admin 하위", top)  # 다른 사람이 등록한 하위
    grandchild = new_page(client, "admin 손자", child)
    login(client, "kim")
    grant(client, top, ids["lee"])
    login(client, "lee")
    assert save(client, grandchild, "lee 가 고침").status_code == 200
    r = client.get(f"/api/pages/{grandchild}/editors").json()
    assert [e["login_id"] for e in r["inherited"]] == ["lee"] and r["inherited"][0]["from_page"]["id"] == top
    # 트리의 끌기 가능 표시도 상속을 따른다
    movable = {t["id"]: t["can_move"] for t in client.get("/api/pages/tree").json()}
    assert movable[top] and movable[child] and movable[grandchild]


def test_moving_out_of_granted_branch_drops_inherited_right(w):
    client, ids, _ = w
    top = new_page(client, "가지")
    other = new_page(client, "다른 가지")
    sub = new_page(client, "옮길 글", top)
    grant(client, top, ids["lee"])
    login(client, "lee")
    assert save(client, sub, "옮길 글").status_code == 200
    login(client, "kim")
    assert client.post(f"/api/pages/{sub}/move", json={"new_parent_id": other, "new_position": 0}).status_code == 200
    login(client, "lee")
    assert save(client, sub, "옮길 글").status_code == 403


def test_revoke_removes_right(w):
    client, ids, _ = w
    a = new_page(client, "글")
    grant(client, a, ids["lee"])
    assert client.delete(f"/api/pages/{a}/editors/{ids['lee']}").status_code == 200
    login(client, "lee")
    assert save(client, a, "글").status_code == 403


def test_owner_needs_grant_but_primary_owner_edits_all(w):
    client, ids, _ = w
    a = new_page(client, "kim 글")
    login(client, "boss")  # owner — 권한을 받아야 편집 (D-27)
    page = client.get(f"/api/pages/{a}").json()
    assert not page["can_edit"] and page["can_delete"]  # 삭제 · 이동은 지금처럼 관리자도
    assert save(client, a, "관리자 수정").status_code == 403
    login(client, "chief")  # primary-owner — 모든 페이지 편집 (D-29). 되돌리기 · 권한 주기는 여전히 등록자만
    page = client.get(f"/api/pages/{a}").json()
    assert page["can_edit"] and not page["can_grant"]
    assert save(client, a, "primary-owner 수정").status_code == 200
    assert client.post(f"/api/pages/{a}/versions/1/restore", json={"base_version_no": 2}).status_code == 403
    assert {t["id"]: t["can_move"] for t in client.get("/api/pages/tree").json()}[a]
    login(client, "kim")
    grant(client, a, ids["boss"])
    login(client, "boss")
    assert save(client, a, "권한 받은 관리자").status_code == 200


def test_cannot_grant_author_or_unknown_user(w):
    client, ids, _ = w
    a = new_page(client, "글")
    assert grant(client, a, ids["kim"]).status_code == 400
    assert grant(client, a, 9999).status_code == 404


def test_editor_delete_with_children_takes_editable_pages_only(w):
    client, ids, _ = w
    top = new_page(client, "kim 상위")
    mine = new_page(client, "kim 하위", top)
    login(client, "chief")
    admins = new_page(client, "admin 하위", top)
    other_branch = new_page(client, "admin 다른 가지")
    hidden = new_page(client, "admin 다른 가지 하위", other_branch)
    login(client, "kim")
    grant(client, top, ids["lee"])
    login(client, "lee")
    # lee 는 상속으로 top 아래 전부 편집 가능 → 하위도 삭제하면 모두 휴지통
    pv = client.get(f"/api/pages/{top}/delete-preview").json()
    assert {p["id"] for p in pv["with_children"]["trashed"]} == {top, mine, admins}
    assert client.delete(f"/api/pages/{top}?children=delete").status_code == 200
    assert client.get(f"/api/pages/{hidden}").status_code == 200


def test_read_only_page_ignores_grants(w):
    client, ids, settings = w
    from app.db import connect
    a = new_page(client, "글")
    grant(client, a, ids["lee"])
    conn = connect(settings.db_path)
    conn.execute("UPDATE users SET deleted_at = '2026-11-12T00:00:00Z' WHERE login_id = 'kim'")
    conn.close()
    login(client, "lee")
    assert save(client, a, "글").status_code == 403  # FR-83-1 — 등록자가 삭제된 글은 권한을 받았어도 편집하지 못한다
    login(client, "boss")
    assert save(client, a, "글").status_code == 403
    login(client, "chief")
    assert save(client, a, "primary-owner 가 고침").status_code == 200  # 예외: primary-owner (D-29)


def test_only_primary_owner_can_duplicate(w):
    client, ids, _ = w
    a = new_page(client, "원본")
    assert client.post(f"/api/pages/{a}/duplicate").status_code == 403
    login(client, "boss")
    assert client.post(f"/api/pages/{a}/duplicate").status_code == 403
    login(client, "chief")
    r = client.post(f"/api/pages/{a}/duplicate")
    assert r.status_code == 200 and r.json()["title"] == "원본 (복사본)"
    copy = client.get(f"/api/pages/{r.json()['id']}").json()
    assert copy["can_edit"] and copy["author"]["name"] == "관리자"
    assert client.post(f"/api/pages/{a}/duplicate").json()["title"] == "원본 (복사본 2)"
    # 원본 바로 뒤에 놓인다
    order = [t["title"] for t in sorted(client.get("/api/pages/tree").json(), key=lambda t: t["position"])]
    assert order[:2] == ["원본", "원본 (복사본 2)"]


def test_duplicate_copies_images_to_new_page(w):
    client, ids, settings = w
    a = new_page(client, "그림 글")
    up = client.post(f"/api/pages/{a}/images", files={"file": ("a.png", png_bytes(), "image/png")}).json()
    body = {"type": "doc", "content": [{"type": "image", "attrs": {"src": up["url"]}}]}
    assert save(client, a, "그림 글", body).status_code == 200
    login(client, "chief")
    new_id = client.post(f"/api/pages/{a}/duplicate").json()["id"]
    src = client.get(f"/api/pages/{new_id}").json()["body"]["content"][0]["attrs"]["src"]
    assert src != up["url"] and client.get(src).status_code == 200
    assert len([f for f in settings.uploads_dir.rglob("*") if f.is_file()]) == 2


def test_grantee_cannot_rehome_page_but_can_reorder(w):
    """편집 권한만 받은 사람은 남의 페이지를 자기 페이지 아래로 옮겨 권한을 퍼뜨리지 못한다 — 순서는 바꿀 수 있다 (F20)"""
    client, ids, _ = w
    p = new_page(client, "kim 글")
    sib = new_page(client, "kim 옆 글")
    grant(client, p, ids["lee"])
    login(client, "lee")
    mine = new_page(client, "lee 글")
    r = client.post(f"/api/pages/{p}/move", json={"new_parent_id": mine, "new_position": 0})
    assert r.status_code == 403 and r.json()["code"] == "MOVE_AUTHOR_ONLY"
    assert client.post(f"/api/pages/{p}/move", json={"new_parent_id": None, "new_position": 5}).status_code == 200  # 같은 자리 순서
    login(client, "kim")
    assert client.post(f"/api/pages/{p}/move", json={"new_parent_id": sib, "new_position": 0}).status_code == 200  # 작성자는 옮긴다
    assert sib
