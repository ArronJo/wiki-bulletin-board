"""유출된 비밀번호 체크 (시스템 설정 password_breach_check · password_breach_login, pwned_check.py). 외부 접속은 가짜로 바꾼다."""

from __future__ import annotations

import hashlib

import pytest

from app import passwords, pwned_check
from tests.conftest import GOOD_PW
from tests.helpers import setup_with_member

BREACHED = "Summer2024!"  # 규칙(4종 · 길이)은 맞는 값


def _suffix(pw: str) -> str:
    return hashlib.sha1(pw.encode()).hexdigest().upper()[5:]


@pytest.fixture
def hibp(monkeypatch):
    """가짜 HIBP — 물은 앞 5자를 남기고, BREACHED 만 유출로 답한다 (채운 줄 0 도 섞는다)."""
    asked: list[str] = []

    def fake(prefix: str) -> bytes:
        asked.append(prefix)
        lines = ["0" * 35 + ":0"]
        if hashlib.sha1(BREACHED.encode()).hexdigest().upper().startswith(prefix):
            lines.append(_suffix(BREACHED).lower() + ":42")  # 대소문자 상관없이 맞춘다
        return "\r\n".join(lines).encode()

    monkeypatch.setattr(pwned_check, "_fetch", fake)
    return asked


def change(client, new):
    return client.post("/api/auth/password", json={"current_password": GOOD_PW, "new_password": new})


def test_off_by_default_then_on_blocks_breached(env, hibp):
    client, _, _ = setup_with_member(env)
    assert client.get("/api/admin/settings").json()["password_breach_check"] == "off"
    assert change(client, "Winter2024!x").status_code == 200
    assert hibp == []  # 꺼져 있으면 밖에 묻지 않는다
    assert client.put("/api/admin/settings/password_breach_check", json={"value": "on"}).status_code == 200
    r = client.post("/api/auth/password", json={"current_password": "Winter2024!x", "new_password": BREACHED})
    assert r.status_code == 400 and r.json()["code"] == "PASSWORD_BREACHED"
    assert all(len(p) == 5 for p in hibp)  # 앞 5자만 보낸다
    r = client.post("/api/auth/password", json={"current_password": "Winter2024!x", "new_password": "short"})
    assert r.json()["code"] == "PASSWORD_RULE"
    assert len(hibp) == 1  # 규칙 위반이면 밖에 묻지 않는다
    assert client.post("/api/auth/password", json={"current_password": "Winter2024!x", "new_password": "Autumn2025!y"}).status_code == 200


def test_lookup_failure_is_refused_not_passed(env, monkeypatch):
    client, _, _ = setup_with_member(env)
    assert client.put("/api/admin/settings/password_breach_check", json={"value": "on"}).status_code == 200

    def down(prefix: str) -> bytes:
        raise pwned_check.BreachCheckError("OSError")

    monkeypatch.setattr(pwned_check, "_fetch", down)
    r = change(client, "Winter2024!x")
    assert r.status_code == 503 and r.json()["code"] == "PASSWORD_BREACH_CHECK_FAILED"


def test_padding_rows_do_not_count(monkeypatch):
    monkeypatch.setattr(pwned_check, "_fetch", lambda p: f"{_suffix('Winter2024!x')}:0".encode())
    assert passwords.check_password_rule("Winter2024!x", breach_check=True) == []


def test_member_cannot_toggle(env):
    from tests.helpers import login
    client, _, _ = setup_with_member(env)
    login(client, "kim")
    assert client.put("/api/admin/settings/password_breach_check", json={"value": "on"}).status_code in (403, 404)


def _member_with(settings, pw: str) -> None:
    from tests.helpers import add_user
    add_user(settings, "lee", password=pw)


def test_login_check_forces_change(env, hibp):
    client, _, settings = setup_with_member(env)
    _member_with(settings, BREACHED)
    from tests.helpers import login
    client.put("/api/admin/settings/password_breach_check", json={"value": "on"})
    login(client, "lee", BREACHED)
    assert hibp == []  # 로그인 때마다 체크가 꺼져 있으면 로그인에서는 묻지 않는다
    assert client.get("/api/pages/1").status_code != 403

    login(client, "chief")
    assert client.put("/api/admin/settings/password_breach_login", json={"value": "on"}).status_code == 200
    login(client, "kim")  # 유출되지 않은 비밀번호 — 그대로 쓴다
    assert client.get("/api/auth/me").json()["must_change_password"] is False
    r = client.post("/api/auth/login", json={"login_id": "lee", "password": BREACHED})
    assert r.status_code == 200 and r.json()["must_change_password"] is True and r.json()["password_breached"] is True
    assert client.get("/api/pages/1").json()["code"] == "PASSWORD_CHANGE_REQUIRED"
    r = client.post("/api/auth/password", json={"current_password": BREACHED, "new_password": "Autumn2025!y"})
    assert r.status_code == 200
    me = client.get("/api/auth/me").json()
    assert me["must_change_password"] is False and me["password_breached"] is False


def test_login_check_lets_in_when_lookup_fails(env, monkeypatch):
    client, _, settings = setup_with_member(env)
    _member_with(settings, BREACHED)
    for k in ("password_breach_check", "password_breach_login"):
        client.put(f"/api/admin/settings/{k}", json={"value": "on"})

    def down(prefix: str) -> bytes:
        raise pwned_check.BreachCheckError("OSError")

    monkeypatch.setattr(pwned_check, "_fetch", down)
    r = client.post("/api/auth/login", json={"login_id": "lee", "password": BREACHED})
    assert r.status_code == 200 and r.json()["must_change_password"] is False


def test_login_setting_alone_does_nothing(env, hibp):
    client, _, settings = setup_with_member(env)
    _member_with(settings, BREACHED)
    client.put("/api/admin/settings/password_breach_login", json={"value": "on"})
    r = client.post("/api/auth/login", json={"login_id": "lee", "password": BREACHED})
    assert r.json()["must_change_password"] is False and hibp == []


def test_admin_reset_clears_breach_mark(env, hibp):
    client, _, settings = setup_with_member(env)
    _member_with(settings, BREACHED)
    for k in ("password_breach_check", "password_breach_login"):
        client.put(f"/api/admin/settings/{k}", json={"value": "on"})
    from tests.helpers import login
    login(client, "lee", BREACHED)
    login(client, "chief")
    from app.db import connect
    conn = connect(settings.db_path)
    uid = conn.execute("SELECT id FROM users WHERE login_id = 'lee'").fetchone()["id"]
    assert conn.execute("SELECT password_breached_at FROM users WHERE id = ?", (uid,)).fetchone()[0]
    assert client.post(f"/api/admin/users/{uid}/reset-password").status_code == 200
    assert conn.execute("SELECT password_breached_at FROM users WHERE id = ?", (uid,)).fetchone()[0] is None
    conn.close()


def test_connection_test_button(env, hibp, monkeypatch):
    """시스템 설정의 '연결 시험' — 알려진 유출 값은 유출, 난수는 아님이면 정상. 설정이 꺼져 있어도 된다."""
    from app import system_api
    monkeypatch.setattr(system_api, "BREACH_TEST_KNOWN", BREACHED)
    client, _, _ = setup_with_member(env)
    r = client.post("/api/admin/password-breach/test").json()
    assert r["ok"] is True and r["known_breached"] is True and r["random_breached"] is False and r["error"] is None
    assert len(hibp) == 2 and all(len(p) == 5 for p in hibp)
    assert client.get("/api/admin/settings").json()["password_breach_check"] == "off"  # 시험은 설정을 바꾸지 않는다


def test_connection_test_reports_failure(env, monkeypatch):
    def down(prefix: str) -> bytes:
        raise pwned_check.BreachCheckError("OSError")

    monkeypatch.setattr(pwned_check, "_fetch", down)
    client, _, _ = setup_with_member(env)
    r = client.post("/api/admin/password-breach/test")
    assert r.status_code == 200 and r.json()["ok"] is False and r.json()["error"] == "OSError"


def test_connection_test_primary_only(env, hibp):
    from tests.helpers import add_user, login
    client, _, settings = setup_with_member(env)
    add_user(settings, "boss", role="owner")
    login(client, "boss")
    assert client.post("/api/admin/password-breach/test").status_code == 403
    assert hibp == []
