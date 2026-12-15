"""비밀번호 변경 주기 안내 (auth_api.password_reminder, 회사 내부 지침 3개월)."""

from __future__ import annotations

from datetime import timedelta

from app.db import connect, iso
from tests.conftest import GOOD_PW
from tests.helpers import add_user, login, setup_with_member


def me(client):
    return client.get("/api/auth/me").json()


def test_reminder_after_90_days_and_later_lasts_one_login(env):
    client, clock, settings = setup_with_member(env)
    assert me(client)["password_change_due"] is False
    clock.advance(days=89)
    login(client, "chief")
    assert me(client)["password_change_due"] is False
    clock.advance(days=1)
    login(client, "chief")
    m = me(client)
    assert m["password_change_due"] is True and m["password_age_days"] == 90 and m["password_change_remind_days"] == 90
    assert client.post("/api/auth/password-reminder/later").status_code == 200
    assert me(client)["password_change_due"] is False      # 이번 로그인 동안은 다시 안 띄운다
    login(client, "chief")
    assert me(client)["password_change_due"] is True       # 다음 로그인에 다시
    assert client.post("/api/auth/password", json={"current_password": GOOD_PW, "new_password": "Newpass2@"}).status_code == 200
    assert me(client)["password_change_due"] is False      # 바꾸면 다시 센다
    conn = connect(settings.db_path)
    assert conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'auth.password_reminder_later'").fetchone()[0] == 1
    conn.close()


def test_user_without_change_record_counts_from_creation(env):
    client, clock, settings = setup_with_member(env)
    conn = connect(settings.db_path)
    assert conn.execute("SELECT password_changed_at FROM users WHERE login_id = 'kim'").fetchone()[0] is None
    # 오래전에 만든 계정 (시계를 넘기면 장기 미사용 잠금이 먼저 걸리므로 만든 때를 옮긴다)
    conn.execute("UPDATE users SET created_at = '2020-01-01T00:00:00Z', last_login_at = ? WHERE login_id = 'kim'", (iso(clock()),))
    conn.close()
    login(client, "kim")
    assert me(client)["password_change_due"] is True


def test_temp_password_user_is_not_reminded(env):
    client, clock, settings = setup_with_member(env)
    add_user(settings, "lee")
    conn = connect(settings.db_path)
    conn.execute("UPDATE users SET must_change_password = 1, temp_password_expires_at = ?, created_at = '2020-01-01T00:00:00Z',"
                 " last_login_at = ? WHERE login_id = 'lee'", (iso(clock() + timedelta(hours=1)), iso(clock())))
    conn.close()
    login(client, "lee")
    assert me(client)["password_change_due"] is False  # 어차피 바꿔야 한다


def test_system_settings_show_account_policy(env):
    client, _, _ = setup_with_member(env)
    assert client.get("/api/admin/settings").json()["account_policy"] == {
        "password_remind_days": 90, "inactive_days": 30, "dormant_lock_days": 90,
        "ranges": {"password_remind_days": [30, 365], "inactive_days": [7, 365], "dormant_lock_days": [30, 365]}}


def put(client, key, value):
    return client.put(f"/api/admin/settings/{key}", json={"value": str(value)})


def test_account_policy_editable_by_primary_owner_only(env):
    client, clock, settings = setup_with_member(env)
    assert put(client, "password_remind_days", 29).status_code == 400   # 범위 밖
    assert put(client, "inactive_days", 90).status_code == 400          # 잠금(90)보다 짧아야 한다
    assert put(client, "dormant_lock_days", 30).status_code == 400      # 표시(30)보다 길어야 한다
    assert put(client, "password_remind_days", 60).status_code == 200
    add_user(settings, "boss", role="owner")
    login(client, "boss")
    assert put(client, "password_remind_days", 90).status_code == 403   # owner 는 보기만
    login(client, "chief")
    # 바꾼 값이 안내에 바로 쓰인다
    clock.advance(days=60)
    login(client, "chief")
    m = me(client)
    assert m["password_change_due"] is True and m["password_change_remind_days"] == 60


def test_dormant_lock_days_applies_and_impact_counts(env):
    client, clock, settings = setup_with_member(env)
    conn = connect(settings.db_path)
    conn.execute("UPDATE users SET last_login_at = ?, created_at = '2020-01-01T00:00:00Z' WHERE login_id = 'kim'",
                 (iso(clock() - timedelta(days=50)),))
    conn.close()
    assert client.get("/api/admin/settings/dormant_lock_days/impact?days=45").json() == {"days": 45, "users": 1}
    assert client.get("/api/admin/settings/dormant_lock_days/impact?days=60").json()["users"] == 0
    assert put(client, "dormant_lock_days", 45).status_code == 200
    client.cookies.clear()
    r = client.post("/api/auth/login", json={"login_id": "kim", "password": GOOD_PW})
    assert r.status_code == 401  # 50일 미사용 > 45일 — 로그인 전에 잠긴다 (잠김은 '틀림' 으로 답한다, 보안 점검 2차 F1)
    login(client, "chief")
    rows = {u["login_id"]: u for u in client.get("/api/admin/users").json()}
    assert rows["kim"]["status"] == "dormant"
