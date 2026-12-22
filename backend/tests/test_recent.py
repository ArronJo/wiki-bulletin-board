"""첫 화면 "최근 작업" (FR-136) — 내가 저장한 페이지만, 최근 순, 휴지통 · 잠긴 프로젝트 제외."""

from __future__ import annotations

from app.db import connect
from app.policy import RECENT_WORK_LIMIT
from tests.helpers import add_user, doc, login, new_page, setup_with_member


def _recent(client):
    r = client.get("/api/recent")
    assert r.status_code == 200, r.text
    return r.json()["pages"]


def test_only_my_saves_newest_first(env):
    client, clock, settings = setup_with_member(env)
    a = new_page(client, "가")
    clock.advance(minutes=1)
    b = new_page(client, "나")
    assert [p["id"] for p in _recent(client)] == [b, a]
    assert _recent(client)[0]["i_created"] is True and _recent(client)[0]["project_name"]

    # 다른 사람이 고친 것은 내 목록 순서를 바꾸지 않는다
    conn = connect(settings.db_path)
    kim = conn.execute("SELECT id FROM users WHERE login_id = 'kim'").fetchone()[0]
    conn.close()
    assert client.post(f"/api/pages/{a}/editors", json={"user_id": kim}).status_code == 200
    login(client, "kim")
    assert _recent(client) == []
    clock.advance(minutes=1)
    r = client.put(f"/api/pages/{a}", json={"base_version_no": 1, "title": "가", "body": doc("김")})
    assert r.status_code == 200, r.text
    mine = _recent(client)
    assert [p["id"] for p in mine] == [a] and mine[0]["i_created"] is False

    login(client, "chief")
    rows = _recent(client)
    assert [p["id"] for p in rows] == [b, a]
    assert rows[1]["updated_by_name"] == "kim"  # 마지막으로 고친 사람은 따로 보인다

    # 내가 다시 고치면 맨 위로
    clock.advance(minutes=1)
    assert client.put(f"/api/pages/{a}", json={"base_version_no": 2, "title": "가", "body": doc("다시")}).status_code == 200
    assert [p["id"] for p in _recent(client)] == [a, b]


def test_excludes_trash_and_locked_projects(env):
    client, clock, settings = setup_with_member(env)
    a = new_page(client, "지울 것")
    b = new_page(client, "남길 것")
    assert client.delete(f"/api/pages/{a}").status_code == 200
    assert [p["id"] for p in _recent(client)] == [b]
    conn = connect(settings.db_path)
    conn.execute("UPDATE projects SET lock_job = 'j1', lock_kind = 'export' WHERE id = 1")
    conn.close()
    assert _recent(client) == []


def test_limit_and_login_required(env):
    client, clock, settings = setup_with_member(env)
    for i in range(RECENT_WORK_LIMIT + 3):
        new_page(client, f"p{i}")
        clock.advance(seconds=1)
    rows = _recent(client)
    assert len(rows) == RECENT_WORK_LIMIT and rows[0]["title"] == f"p{RECENT_WORK_LIMIT + 2}"
    client.cookies.clear()
    assert client.get("/api/recent").status_code == 401


# ---------- 최신 업데이트 살펴보기 (FR-137) ----------

def _updates(client):
    r = client.get("/api/recent/updates")
    assert r.status_code == 200, r.text
    return r.json()["pages"]


def test_updates_show_others_not_me(env):
    client, clock, settings = setup_with_member(env)
    a = new_page(client, "가")
    clock.advance(minutes=1)
    b = new_page(client, "나")
    assert _updates(client) == []  # 내 것은 안 나온다
    login(client, "kim")
    rows = _updates(client)
    assert [r["id"] for r in rows] == [b, a]
    assert rows[0]["by_name"] == "관리자" and rows[0]["created"] is True and rows[0]["project_name"]
    assert "excerpt" in rows[0]

    # 같은 페이지를 여러 번 고쳐도 한 줄, 가장 최근 저장으로
    login(client, "chief")
    clock.advance(minutes=1)
    assert client.put(f"/api/pages/{a}", json={"base_version_no": 1, "title": "가", "body": doc("둘")}).status_code == 200
    login(client, "kim")
    rows = _updates(client)
    assert [r["id"] for r in rows] == [a, b] and rows[0]["created"] is False
    assert rows[0]["excerpt"] == "둘"  # 지금 버전 본문 앞부분

    # 휴지통 · 잠긴 프로젝트는 빠진다
    login(client, "chief")
    assert client.delete(f"/api/pages/{b}").status_code == 200
    login(client, "kim")
    assert [r["id"] for r in _updates(client)] == [a]
    conn = connect(settings.db_path)
    conn.execute("UPDATE projects SET lock_job = 'j1', lock_kind = 'export' WHERE id = 1")
    conn.close()
    assert _updates(client) == []


def test_updates_scan_past_chunk_with_same_timestamp(env):
    """같은 시각 저장이 한 번에 읽는 양보다 많아도(가져오기) 빠뜨리지 않고 상한까지 채운다."""
    from app import recent_api
    from app.policy import RECENT_UPDATES_LIMIT
    client, clock, settings = setup_with_member(env)
    first = new_page(client, "첫")
    conn = connect(settings.db_path)
    pid = conn.execute("SELECT id FROM pages WHERE id = ?", (first,)).fetchone()[0]
    admin = conn.execute("SELECT id FROM users WHERE login_id = 'chief'").fetchone()[0]
    # 한 페이지에 같은 시각 버전을 잔뜩 — 나머지 페이지는 그보다 옛날
    for no in range(2, recent_api._SCAN_CHUNK + 50):
        conn.execute("""INSERT INTO page_versions (page_id, version_no, title, body_json, body_text, created_at, created_by)
                        VALUES (?, ?, '첫', '{}', '', '2026-11-12T00:00:00Z', ?)""", (pid, no, admin))
    conn.close()
    clock.advance(seconds=-60)
    ids = [new_page(client, f"옛{i}") for i in range(RECENT_UPDATES_LIMIT)]
    login(client, "kim")
    rows = _updates(client)
    assert rows[0]["id"] == first and len(rows) == RECENT_UPDATES_LIMIT
    assert set(r["id"] for r in rows[1:]) <= set(ids)



def test_updates_ignore_save_spam_in_personal_space(env):
    """한 사람이 남이 못 보는 페이지를 수없이 저장해도 다른 사람의 최신 업데이트가 버전 수만큼 느려지지 않는다
    (보안 점검 2차 F4). 버전이 아니라 페이지를 훑으므로 도배한 페이지는 한 번만 본다 (개인 스페이스라 걸러진다)."""
    from types import SimpleNamespace
    from app import recent_api
    from app.policy import RECENT_UPDATES_LIMIT
    client, clock, settings = setup_with_member(env)
    login(client, "kim")
    shown = [new_page(client, f"보이는 글{i}") for i in range(RECENT_UPDATES_LIMIT)]
    conn = connect(settings.db_path)
    kim = conn.execute("SELECT id FROM users WHERE login_id = 'kim'").fetchone()[0]
    chief = conn.execute("SELECT id FROM users WHERE login_id = 'chief'").fetchone()[0]
    proj = conn.execute("INSERT INTO projects (name, personal_of, created_at, updated_at) VALUES ('kim 개인', ?, '2026-11-12T00:00:00Z', '2026-11-12T00:00:00Z')",
                        (kim,)).lastrowid
    spam = conn.execute("""INSERT INTO pages (project_id, parent_id, position, title, author_id, created_at, updated_at, updated_by)
                           VALUES (?, NULL, 0, '도배', ?, '2099-01-01T00:00:00Z', '2099-01-01T00:00:00Z', ?)""",
                        (proj, kim, kim)).lastrowid
    conn.executemany("""INSERT INTO page_versions (page_id, version_no, title, body_json, body_text, created_at, created_by)
                        VALUES (?, ?, '도배', '{}', '', '2099-01-01T00:00:00Z', ?)""",
                     [(spam, no, kim) for no in range(1, 5001)])
    statements: list[str] = []
    conn.set_trace_callback(statements.append)
    got = recent_api.recent_updates(user=SimpleNamespace(id=chief), conn=conn)
    conn.set_trace_callback(None)
    conn.close()
    assert sorted(r["id"] for r in got["pages"]) == sorted(shown)
    # 페이지 한 묶음 + 페이지마다 한 줄 + 본문 앞부분 — 도배 버전 5000줄을 묶음마다 다시 읽지 않는다
    assert len(statements) <= 1 + RECENT_UPDATES_LIMIT * 2 + 2, len(statements)


# ---------- 스페이스 대시보드의 최근 업데이트 (FR-173) ----------

def test_space_recent(env):
    client, clock, settings = setup_with_member(env)
    a = new_page(client, "가")
    clock.advance(minutes=1)
    b = new_page(client, "나")
    clock.advance(minutes=1)
    other = client.post("/api/projects", json={"name": "다른 곳"}).json()["id"]
    new_page(client, "다른 스페이스 글", project_id=other)
    clock.advance(minutes=1)
    assert client.put(f"/api/pages/{a}", json={"base_version_no": 1, "title": "가", "body": doc("고침")}).status_code == 200

    rows = client.get("/api/projects/1/recent").json()["pages"]
    assert [(r["id"], r["created"]) for r in rows] == [(a, False), (b, True)]  # 내 저장도, 이 스페이스 것만
    assert rows[0]["by_name"] == "관리자"

    assert client.delete(f"/api/pages/{b}").status_code == 200
    assert [r["id"] for r in client.get("/api/projects/1/recent").json()["pages"]] == [a]

    conn = connect(settings.db_path)
    conn.execute("UPDATE projects SET lock_job = 'j1', lock_kind = 'export' WHERE id = 1")
    conn.close()
    assert client.get("/api/projects/1/recent").status_code == 423


def test_space_recent_personal_is_hidden(env):
    client, clock, settings = setup_with_member(env)
    add_user(settings, "lee")
    login(client, "kim")
    space = client.post("/api/projects/personal", json={}).json()["id"]
    pid = new_page(client, "비밀", project_id=space)
    assert [r["id"] for r in client.get(f"/api/projects/{space}/recent").json()["pages"]] == [pid]
    login(client, "lee")
    assert client.get(f"/api/projects/{space}/recent").status_code == 404
    client.cookies.clear()
    assert client.get(f"/api/projects/{space}/recent").status_code == 401
