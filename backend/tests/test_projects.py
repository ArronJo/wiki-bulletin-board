"""프로젝트 (FR-110 ~ 116, D-36 ~ 40)."""

from __future__ import annotations

import pytest

from app.db import connect
from tests.helpers import add_user, doc, login, new_page, setup_with_member


@pytest.fixture
def w(env):
    client, clock, settings = setup_with_member(env)
    add_user(settings, "boss", role="owner")
    add_user(settings, "lee")
    return client, settings


def project(client, name: str) -> int:
    r = client.post("/api/projects", json={"name": name})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def save(client, page_id: int, text: str = "본문"):
    p = client.get(f"/api/pages/{page_id}").json()
    return client.put(f"/api/pages/{page_id}", json={"base_version_no": p["version_no"], "title": p["title"], "body": doc(text)})


def test_default_project_and_listing(w):
    client, _ = w
    new_page(client, "가")
    r = client.get("/api/projects").json()
    assert r["can_admin"] is True
    assert [(p["id"], p["name"], p["page_count"]) for p in r["projects"]] == [(1, "기본", 1)]
    login(client, "kim")
    r = client.get("/api/projects").json()
    assert r["can_admin"] is False and len(r["projects"]) == 1  # 읽기는 모두 (D-36)


def test_only_admins_manage_projects(w):
    client, _ = w
    login(client, "kim")
    assert client.post("/api/projects", json={"name": "A"}).status_code == 403
    assert client.patch("/api/projects/1", json={"name": "A"}).status_code == 403
    assert client.request("DELETE", "/api/projects/1", json={"confirm_name": "기본"}).status_code == 403
    assert client.post("/api/projects/1/editors", json={"user_id": 2}).status_code == 403
    login(client, "boss")  # owner 도 관리한다 (D-39)
    pid = project(client, "보험")
    assert client.post("/api/projects", json={"name": "보험 "}).json()["code"] == "DUPLICATE_NAME"
    assert client.patch(f"/api/projects/{pid}", json={"name": "보험상품"}).status_code == 200
    assert client.get(f"/api/projects/{pid}").json()["name"] == "보험상품"
    assert client.post("/api/projects", json={"name": " "}).status_code == 400


def test_delete_blocks_on_pages_but_purges_trash(w):
    """살아 있는 페이지가 있으면 못 지운다. 휴지통의 페이지는 막지 않고 함께 완전히 지운다 (2026-11-25 요청자 지시)."""
    client, settings = w
    pid = project(client, "임시")
    page = new_page(client, "글", project_id=pid)
    new_page(client, "글 아래", parent_id=page)
    assert client.request("DELETE", f"/api/projects/{pid}", json={"confirm_name": "임시"}).json()["code"] == "PROJECT_NOT_EMPTY"
    assert client.delete(f"/api/pages/{page}", params={"children": "delete"}).status_code == 200
    other = new_page(client, "다른 스페이스 글")  # 다른 스페이스의 휴지통은 그대로 남아야 한다
    client.delete(f"/api/pages/{other}")
    r = client.request("DELETE", f"/api/projects/{pid}", json={"confirm_name": "임시"})
    assert r.status_code == 200 and r.json()["purged_trash"] == 2
    assert client.get(f"/api/projects/{pid}").status_code == 404
    conn = connect(settings.db_path)
    assert conn.execute("SELECT COUNT(*) FROM pages WHERE project_id = ?", (pid,)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM pages WHERE id = ? AND deleted_at IS NOT NULL", (other,)).fetchone()[0] == 1
    reasons = [x[0] for x in conn.execute("SELECT json_extract(detail_json, '$.reason') FROM audit_logs WHERE action = 'trash.purge'")]
    assert reasons == ["스페이스 지우기", "스페이스 지우기"]
    conn.close()
    empty = project(client, "빈 것")
    assert client.request("DELETE", f"/api/projects/{empty}", json={"confirm_name": "빈것"}).json()["code"] == "CONFIRM_MISMATCH"
    assert client.request("DELETE", f"/api/projects/{empty}", json={"confirm_name": "빈 것"}).status_code == 200


def test_same_title_allowed_in_other_project(w):
    client, _ = w
    pid = project(client, "B")
    new_page(client, "개요")
    new_page(client, "개요", project_id=pid)  # 다른 프로젝트면 된다 (D-38)
    r = client.post("/api/pages", json={"title": "개요", "project_id": pid})
    assert r.json()["code"] == "DUPLICATE_TITLE"


def test_child_follows_parent_project_and_roots_are_per_project(w):
    client, _ = w
    pid = project(client, "B")
    a = new_page(client, "A1")
    b = new_page(client, "B1", project_id=pid)
    child = new_page(client, "B1-1", parent_id=b, project_id=1)  # 부모를 따른다
    tree = {r["id"]: r for r in client.get("/api/pages/tree").json()}
    assert tree[child]["project_id"] == pid
    assert tree[a]["position"] == 0 and tree[b]["position"] == 0  # 최상위 순서는 프로젝트마다
    assert client.get(f"/api/pages/{child}").json()["project"] == {"id": pid, "name": "B", "personal": False}


def test_move_to_other_project_takes_subtree_and_checks_titles(w):
    client, settings = w
    pid = project(client, "B")
    root = new_page(client, "루트")
    sub = new_page(client, "하위", parent_id=root)
    taken = new_page(client, "하위", project_id=pid)
    r = client.post(f"/api/pages/{root}/move", json={"new_project_id": pid, "new_position": 0})
    assert r.json()["code"] == "DUPLICATE_TITLE" and r.json()["titles"] == ["하위"]
    p = client.get(f"/api/pages/{taken}").json()
    client.put(f"/api/pages/{taken}", json={"base_version_no": p["version_no"], "title": "다른 이름", "body": doc("x")})
    assert client.post(f"/api/pages/{root}/move", json={"new_project_id": pid, "new_position": 0}).status_code == 200
    tree = {r["id"]: r for r in client.get("/api/pages/tree").json()}
    assert tree[root]["project_id"] == pid and tree[sub]["project_id"] == pid and tree[root]["parent_id"] is None
    # 다른 프로젝트의 페이지 아래로 옮기면 그 프로젝트로 간다
    other = new_page(client, "기본 쪽")
    assert client.post(f"/api/pages/{sub}/move", json={"new_parent_id": other, "new_position": 0}).status_code == 200
    assert client.get(f"/api/pages/{sub}").json()["project"]["id"] == 1


def test_project_editor_edits_every_page_in_project_only(w):
    client, settings = w
    pid = project(client, "B")
    inside = new_page(client, "안", project_id=pid)
    deep = new_page(client, "안의 안", parent_id=inside)
    outside = new_page(client, "밖")
    kim = connect(settings.db_path).execute("SELECT id FROM users WHERE login_id = 'kim'").fetchone()[0]
    r = client.post(f"/api/projects/{pid}/editors", json={"user_id": kim}).json()
    assert [e["login_id"] for e in r["editors"]] == ["kim"]
    login(client, "kim")
    assert client.get(f"/api/pages/{deep}").json()["can_edit"] is True
    assert save(client, deep).status_code == 200
    assert save(client, outside).status_code == 403
    tree = {r["id"]: r for r in client.get("/api/pages/tree").json()}
    assert tree[inside]["can_move"] and not tree[outside]["can_move"]
    assert client.get(f"/api/projects/{pid}").json()["is_editor"] is True
    login(client, "chief")
    client.delete(f"/api/projects/{pid}/editors/{kim}")
    login(client, "kim")
    assert save(client, deep).status_code == 403


def test_restore_goes_back_to_parents_current_project(w):
    client, _ = w
    pid = project(client, "B")
    parent = new_page(client, "부모")
    child = new_page(client, "자식", parent_id=parent)
    batch = client.delete(f"/api/pages/{child}", params={"mode": "delete"}).json()["batch"]
    client.post(f"/api/pages/{parent}/move", json={"new_project_id": pid, "new_position": 0})
    assert client.post(f"/api/admin/trash/{batch}/restore").status_code == 200
    got = client.get(f"/api/pages/{child}").json()
    assert got["parent_id"] == parent and got["project"]["id"] == pid


def test_duplicate_and_search_keep_project(w):
    client, _ = w
    pid = project(client, "B")
    src = new_page(client, "원본", project_id=pid)
    save(client, src, "찾을 낱말")
    new_page(client, "원본 (복사본)")  # 다른 프로젝트의 같은 이름은 상관없다
    dup = client.post(f"/api/pages/{src}/duplicate").json()
    assert dup["title"] == "원본 (복사본)"
    assert client.get(f"/api/pages/{dup['id']}").json()["project"]["id"] == pid
    hits = client.get("/api/search", params={"q": "찾을 낱말"}).json()["results"]
    assert hits[0]["project"] == {"id": pid, "name": "B"}


def test_project_actions_are_audited(w):
    client, settings = w
    pid = project(client, "B")
    client.patch(f"/api/projects/{pid}", json={"name": "C"})
    client.request("DELETE", f"/api/projects/{pid}", json={"confirm_name": "C"})
    c = connect(settings.db_path)
    acts = [r[0] for r in c.execute("SELECT action FROM audit_logs WHERE action LIKE 'project.%' ORDER BY id")]
    assert acts == ["project.create", "project.rename", "project.delete"]
