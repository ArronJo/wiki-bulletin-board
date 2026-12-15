"""같은 요청 거르기 (NFR-14 · D-46)."""

from __future__ import annotations

import threading
import time
from dataclasses import replace

import pytest
from tests.pwenv import SealingClient as TestClient

from app.main import create_app
from tests.conftest import ORIGIN, Console, FakeClock
from tests.helpers import add_user, login


def make_page(client, title: str):
    return client.post("/api/pages", json={"title": title, "project_id": 1})


def test_same_write_twice_quickly_is_processed_once(env):
    client, _, console, settings = env
    from tests.conftest import do_setup
    do_setup(client, console)
    app = create_app(replace(settings, request_guard_ms=100), clock=FakeClock(), console=Console())
    with TestClient(app, headers={"Origin": ORIGIN}) as c:
        login(c, "chief")
        first, second = make_page(c, "한 번만"), make_page(c, "한 번만")
        assert first.status_code == 200
        assert second.status_code == 409 and second.json()["code"] == "DUPLICATE_REQUEST"
        titles = [p["title"] for p in c.get("/api/pages/tree").json()]
        assert titles.count("한 번만") == 1  # 두 번째는 처리하지 않았다
        assert make_page(c, "다른 제목").status_code == 200  # 본문이 다르면 다른 요청
        assert c.get("/api/pages/tree").status_code == 200 and c.get("/api/pages/tree").status_code == 200  # 읽기는 거르지 않는다
        time.sleep(0.15)  # 창(100ms)이 지나면 다시 처리한다 — 같은 제목이라 이번엔 제목 검사가 막는다
        assert make_page(c, "한 번만").json()["code"] == "DUPLICATE_TITLE"


def test_other_user_is_not_blocked(env):
    client, _, console, settings = env
    from tests.conftest import do_setup
    do_setup(client, console)
    add_user(settings, "kim")
    app = create_app(replace(settings, request_guard_ms=100), clock=FakeClock(), console=Console())
    with TestClient(app, headers={"Origin": ORIGIN}) as a, TestClient(app, headers={"Origin": ORIGIN}) as b:
        login(a, "chief")
        login(b, "kim")
        body = {"title": "같은 본문", "project_id": 1}
        assert a.post("/api/pages", json=body).status_code == 200
        r = b.post("/api/pages", json=body)  # 다른 사람이라 거르지 않는다 (제목이 겹쳐 제목 검사가 막는다)
        assert r.json()["code"] == "DUPLICATE_TITLE"


def test_simultaneous_duplicates_let_only_one_through(env):
    client, _, console, settings = env
    from tests.conftest import do_setup
    do_setup(client, console)
    app = create_app(replace(settings, request_guard_ms=1000), clock=FakeClock(), console=Console())
    with TestClient(app, headers={"Origin": ORIGIN}) as c:
        login(c, "chief")
        codes: list[int] = []
        threads = [threading.Thread(target=lambda: codes.append(make_page(c, "동시").status_code)) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert sorted(codes) == [200, 409, 409, 409, 409]


def test_guard_stores_no_session_id(env):
    client, _, console, settings = env
    from tests.conftest import do_setup
    from app.db import connect
    do_setup(client, console)
    app = create_app(replace(settings, request_guard_ms=100), clock=FakeClock(), console=Console())
    with TestClient(app, headers={"Origin": ORIGIN}) as c:
        login(c, "chief")
        make_page(c, "흔적")
        sid = c.cookies.get("wiki_session")
        rows = [r[0] for r in connect(settings.db_path).execute("SELECT key FROM request_guard")]
        assert rows and all(sid not in k and len(k) == 64 for k in rows)
