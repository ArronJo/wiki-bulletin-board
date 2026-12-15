"""스페이스 별표 (FR-138) — 사람마다 따로, 지우면 함께 사라진다."""

from __future__ import annotations

from app.db import connect
from tests.helpers import login, setup_with_member


def _starred(client) -> set[int]:
    return {p["id"] for p in client.get("/api/projects").json()["projects"] if p["starred"]}


def test_star_is_per_user_and_idempotent(env):
    client, clock, settings = setup_with_member(env)
    assert _starred(client) == set()
    assert client.put("/api/projects/1/star").json() == {"starred": True}
    assert client.put("/api/projects/1/star").status_code == 200  # 두 번 붙여도 하나
    assert _starred(client) == {1}
    assert client.get("/api/projects/1").json()["starred"] is True
    login(client, "kim")
    assert _starred(client) == set()  # 남의 별표는 안 보인다
    assert client.put("/api/projects/1/star").status_code == 200
    assert client.delete("/api/projects/1/star").json() == {"starred": False}
    assert client.delete("/api/projects/1/star").status_code == 200
    login(client, "chief")
    assert _starred(client) == {1}


def test_star_missing_locked_and_delete(env):
    client, clock, settings = setup_with_member(env)
    assert client.put("/api/projects/999/star").status_code == 404
    pid = client.post("/api/projects", json={"name": "빈 곳"}).json()["id"]
    conn = connect(settings.db_path)
    conn.execute("UPDATE projects SET lock_job = 'j', lock_kind = 'export' WHERE id = ?", (pid,))
    conn.close()
    assert client.put(f"/api/projects/{pid}/star").status_code == 200  # 잠겨 있어도 별표는 된다
    conn = connect(settings.db_path)
    conn.execute("UPDATE projects SET lock_job = NULL, lock_kind = NULL WHERE id = ?", (pid,))
    conn.close()
    assert client.request("DELETE", f"/api/projects/{pid}", json={"confirm_name": "빈 곳"}).status_code == 200
    conn = connect(settings.db_path)
    assert conn.execute("SELECT COUNT(*) FROM project_stars WHERE project_id = ?", (pid,)).fetchone()[0] == 0
    conn.close()
    client.cookies.clear()
    assert client.put("/api/projects/1/star").status_code == 401


def test_visit_is_per_user_and_overwrites(env):
    """스페이스에 들어간 때 (FR-142) — 사람마다 스페이스당 한 줄, 다시 들어가면 시각만 바뀐다."""
    client, clock, settings = setup_with_member(env)
    pid = client.post("/api/projects", json={"name": "둘째"}).json()["id"]
    visited = lambda: {p["id"]: p["visited_at"] for p in client.get("/api/projects").json()["projects"]}
    assert set(visited().values()) == {None}
    assert client.put("/api/projects/1/visit").status_code == 200
    clock.advance(minutes=1)
    assert client.put(f"/api/projects/{pid}/visit").status_code == 200
    first = visited()
    assert first[pid] > first[1]
    clock.advance(minutes=1)
    client.put("/api/projects/1/visit")
    assert visited()[1] > first[pid]
    conn = connect(settings.db_path)
    assert conn.execute("SELECT COUNT(*) FROM project_visits").fetchone()[0] == 2  # 쌓지 않는다
    conn.close()
    login(client, "kim")
    assert set(visited().values()) == {None}
    assert client.put("/api/projects/999/visit").status_code == 404
