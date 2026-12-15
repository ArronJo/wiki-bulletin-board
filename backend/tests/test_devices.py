"""한 사람 한 세션 (FR-158) · 디바이스 관리 (FR-159)."""

from __future__ import annotations

from app import ip_geo
from app.db import connect
from app.sessions import COOKIE_NAME
from tests.conftest import GOOD_PW
from tests.helpers import add_user, setup_with_member

UA_MAC = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
          "Chrome/142.0.0.0 Safari/537.36")
UA_WIN = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
          "Chrome/142.0.0.0 Safari/537.36 Edg/142.0.0.0")


def login_from(client, login_id: str, ua: str, ip: str) -> str:
    client.cookies.clear()
    r = client.post("/api/auth/login", json={"login_id": login_id, "password": GOOD_PW},
                    headers={"User-Agent": ua, "X-Forwarded-For": ip})
    assert r.status_code == 200, r.text
    return client.cookies[COOKIE_NAME]


def test_new_login_logs_out_other_device(env):
    client, _, settings = setup_with_member(env)
    first = login_from(client, "kim", UA_MAC, "10.0.0.5")
    second = login_from(client, "kim", UA_WIN, "8.8.4.4")

    client.cookies.clear()
    client.cookies.set(COOKIE_NAME, first)
    r = client.get("/api/auth/me")
    assert r.status_code == 401 and r.json()["code"] == "SESSION_REPLACED"  # 그냥 '로그인 필요' 가 아니라 이유를 알려 준다

    client.cookies.clear()
    client.cookies.set(COOKIE_NAME, second)
    assert client.get("/api/auth/me").status_code == 200

    conn = connect(settings.db_path)
    uid = conn.execute("SELECT id FROM users WHERE login_id = 'kim'").fetchone()[0]
    assert conn.execute("SELECT COUNT(*) FROM sessions WHERE user_id = ?", (uid,)).fetchone()[0] == 1
    rows = conn.execute("SELECT detail_json, client_ip FROM audit_logs WHERE action = 'auth.session_replaced'").fetchall()
    assert [(r[0], r[1]) for r in rows] == [('{"sessions": 1}', "8.8.4.4")]
    conn.close()


def test_other_users_sessions_stay(env):
    client, _, settings = setup_with_member(env)
    add_user(settings, "lee")
    kim = login_from(client, "kim", UA_MAC, "10.0.0.5")
    login_from(client, "lee", UA_WIN, "10.0.0.6")
    client.cookies.clear()
    client.cookies.set(COOKIE_NAME, kim)
    assert client.get("/api/auth/me").status_code == 200  # 다른 사람의 로그인은 내 세션을 끊지 않는다


def test_devices_shows_current_and_history(env):
    client, _, _ = setup_with_member(env)
    login_from(client, "kim", UA_MAC, "10.0.0.5")
    login_from(client, "kim", UA_WIN, "8.8.4.4")
    r = client.get("/api/me/devices")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["single_session"] is True
    cur = d["current"]
    assert (cur["ip"], cur["browser"], cur["os"]) == ("8.8.4.4", "Edge", "Windows")
    assert cur["location"]["scope"] == "public"
    kinds = [(h["kind"], h["ip"], h["current"]) for h in d["history"]]
    # 최신순: 지금 로그인 · 그 로그인이 끊은 기록 · 앞의 로그인
    assert kinds == [("login", "8.8.4.4", True), ("replaced", "8.8.4.4", False), ("login", "10.0.0.5", False)]
    assert d["history"][2]["os"] == "Mac OS X" and d["history"][2]["location"]["scope"] == "private"


def test_devices_only_mine(env):
    client, _, _ = setup_with_member(env)
    login_from(client, "chief", UA_MAC, "10.0.0.9")
    login_from(client, "kim", UA_WIN, "10.0.0.5")
    ips = {h["ip"] for h in client.get("/api/me/devices").json()["history"]}
    assert ips == {"10.0.0.5"}


def test_devices_requires_login(env):
    client, _, _ = setup_with_member(env)
    client.cookies.clear()
    assert client.get("/api/me/devices").status_code == 401


def test_locate_scopes():
    assert ip_geo.locate("127.0.0.1")["scope"] == "local"
    assert ip_geo.locate("::1")["scope"] == "local"
    assert ip_geo.locate("192.168.0.10")["scope"] == "private"
    assert ip_geo.locate("::ffff:10.1.2.3")["scope"] == "private"
    assert ip_geo.locate("8.8.8.8")["scope"] == "public"
    assert ip_geo.locate(None)["scope"] == "unknown"
    assert ip_geo.locate("not-an-ip")["scope"] == "unknown"



def test_session_before_028_takes_device_from_login_log(env):
    """schema_028 전에 로그인한 세션(기기 정보 없음)은 같은 시각의 로그인 기록에서 채운다."""
    client, _, settings = setup_with_member(env)
    login_from(client, "kim", UA_WIN, "10.0.0.5")
    conn = connect(settings.db_path)
    conn.execute("UPDATE sessions SET client_ip = NULL, user_agent = NULL, ua_platform_version = NULL")
    conn.close()
    d = client.get("/api/me/devices").json()
    assert (d["current"]["ip"], d["current"]["os"]) == ("10.0.0.5", "Windows")
    assert d["history"][0]["current"] is True


def test_recent_logins_previous_two(env):
    """계정 메뉴의 직전 · 전전 로그인 (2026-12-03) — 지금 로그인은 빼고, 앞선 두 번만 최신 먼저. 다른 사람 것은 섞이지 않는다"""
    client, clock, settings = setup_with_member(env)
    add_user(settings, "lee")
    login_from(client, "kim", UA_MAC, "10.0.0.5")
    clock.advance(minutes=1)
    login_from(client, "lee", UA_WIN, "10.0.0.9")
    clock.advance(minutes=1)
    login_from(client, "kim", UA_WIN, "8.8.4.4")
    assert [x["ip"] for x in client.get("/api/me/devices/recent-logins").json()["logins"]] == ["10.0.0.5"]
    clock.advance(minutes=1)
    login_from(client, "kim", UA_MAC, "10.0.0.7")
    clock.advance(minutes=1)
    login_from(client, "kim", UA_WIN, "8.8.8.8")
    got = client.get("/api/me/devices/recent-logins").json()["logins"]
    assert [(x["ip"], x["browser"], x["os"]) for x in got] == [("10.0.0.7", "Chrome", "Mac OS X"), ("8.8.4.4", "Edge", "Windows")]
    assert got[0]["location"]["scope"] == "private" and got[0]["at"] > got[1]["at"]  # 최신 먼저
    client.cookies.clear()
    assert client.get("/api/me/devices/recent-logins").status_code == 401
