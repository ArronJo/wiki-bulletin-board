"""페이지 별표 · 즐겨찾기 (FR-156) — 사람마다 따로, 열 수 없는 페이지는 목록에서 뺀다."""

from __future__ import annotations

from app.db import connect
from tests.helpers import login, new_page, setup_with_member


def _ids(client) -> list[int]:
    r = client.get("/api/favorites")
    assert r.status_code == 200
    return [p["id"] for p in r.json()["pages"]]


def test_star_is_per_user_newest_first_and_idempotent(env):
    client, clock, settings = setup_with_member(env)
    a, b = new_page(client, "가"), new_page(client, "나")
    assert client.get(f"/api/pages/{a}").json()["starred"] is False
    assert client.put(f"/api/pages/{a}/star").json() == {"starred": True}
    clock.advance(minutes=1)
    assert client.put(f"/api/pages/{b}/star").status_code == 200
    assert client.put(f"/api/pages/{a}/star").status_code == 200  # 두 번 붙여도 하나
    assert _ids(client) == [b, a]
    assert client.get(f"/api/pages/{a}").json()["starred"] is True
    login(client, "kim")
    assert _ids(client) == []  # 남의 별표는 안 보인다
    assert client.get(f"/api/pages/{a}").json()["starred"] is False
    assert client.delete(f"/api/pages/{a}/star").json() == {"starred": False}
    login(client, "chief")
    assert _ids(client) == [b, a]
    assert client.delete(f"/api/pages/{a}/star").status_code == 200
    assert _ids(client) == [b]


def test_hidden_while_trashed_or_locked_and_removed_with_page(env):
    client, clock, settings = setup_with_member(env)
    a = new_page(client, "지울 것")
    client.put(f"/api/pages/{a}/star")
    assert client.delete(f"/api/pages/{a}").status_code == 200
    assert _ids(client) == []
    assert client.put(f"/api/pages/{a}/star").status_code == 404
    batch = client.get("/api/admin/trash").json()[0]["batch"]
    assert client.post(f"/api/admin/trash/{batch}/restore").status_code == 200
    assert _ids(client) == [a]  # 되살리면 다시 보인다
    conn = connect(settings.db_path)
    conn.execute("UPDATE projects SET lock_job = 'j', lock_kind = 'export' WHERE id = 1")
    conn.close()
    assert _ids(client) == []
    assert client.put(f"/api/pages/{a}/star").status_code == 200  # 잠겨 있어도 별표는 된다
    conn = connect(settings.db_path)
    conn.execute("UPDATE projects SET lock_job = NULL, lock_kind = NULL WHERE id = 1")
    assert conn.execute("SELECT COUNT(*) FROM page_stars WHERE page_id = ?", (a,)).fetchone()[0] == 1
    conn.close()


def test_personal_space_rules(env):
    client, clock, settings = setup_with_member(env)
    login(client, "kim")
    space = client.post("/api/projects/personal", json={}).json()["id"]
    mine = new_page(client, "내 글", project_id=space)
    assert client.get(f"/api/pages/{mine}").json()["can_star"] is True
    assert client.put(f"/api/pages/{mine}/star").status_code == 200
    assert _ids(client) == [mine]
    login(client, "chief")  # primary-owner 는 볼 수 있지만 목록에 두지 않는다
    assert client.get(f"/api/pages/{mine}").json()["can_star"] is False
    assert client.put(f"/api/pages/{mine}/star").status_code == 403
    assert _ids(client) == []


def test_login_required_and_missing(env):
    client, clock, settings = setup_with_member(env)
    assert client.put("/api/pages/99999/star").status_code == 404
    client.cookies.clear()
    assert client.get("/api/favorites").status_code == 401
    assert client.put("/api/pages/1/star").status_code == 401
