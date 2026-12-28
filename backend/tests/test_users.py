from __future__ import annotations

import pytest

from app.db import connect, iso
from app.passwords import check_password_rule, generate_temp_password
from app.policy import TEMP_PASSWORD_LENGTH
from tests.conftest import GOOD_PW, do_setup
from tests.helpers import add_user, login, new_page, setup_with_member


@pytest.fixture
def admin(env):
    client, clock, console, settings = env
    do_setup(client, console)
    return client, settings


def create(client, login_id, role="member"):
    return client.post("/api/admin/users", json={"login_id": login_id, "display_name": login_id, "role": role})


def users(client, include_deleted=False):
    r = client.get(f"/api/admin/users?include_deleted={'true' if include_deleted else 'false'}").json()
    return {u["login_id"]: u for u in r}


def test_temp_password_is_random_and_meets_rule():
    seen = {generate_temp_password() for _ in range(200)}
    assert len(seen) == 200  # 고정값이 아니다 (FR-64)
    for pw in seen:
        assert len(pw) == TEMP_PASSWORD_LENGTH and check_password_rule(pw) == []


def test_create_user_issues_temp_password(admin):
    client, settings = admin
    r = create(client, "kim")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    temp = r.json()["temp_password"]
    assert r.json()["temp_password_expires_at"] == "2026-11-13T00:00:00Z"  # 발급 + 24시간
    assert users(client)["kim"]["status"] == "temp_password"
    # 평문은 DB · 감사 로그 어디에도 없다
    conn = connect(settings.db_path)
    dump = "\n".join(conn.iterdump())
    conn.close()
    assert temp not in dump

    login(client, "kim", temp)
    assert client.get("/api/auth/me").json()["must_change_password"] is True
    assert client.get("/api/pages/tree").status_code == 403  # 바꾸기 전엔 막힌다 — 규칙을 만족하는 값이라도
    r = client.post("/api/auth/password", json={"current_password": temp, "new_password": "weak"})
    assert r.status_code == 400 and r.json()["code"] == "PASSWORD_RULE"
    assert client.post("/api/auth/password", json={"current_password": temp,
                                                   "new_password": GOOD_PW}).status_code == 200
    assert client.get("/api/pages/tree").status_code == 200
    assert users_as_admin(client)["kim"]["temp_password_expires_at"] is None


def users_as_admin(client):
    login(client, "chief")
    return users(client)


def test_temp_password_expires(env):
    client, clock, console, settings = env
    do_setup(client, console)
    temp = create(client, "kim").json()["temp_password"]
    clock.advance(hours=24)
    client.cookies.clear()
    r = client.post("/api/auth/login", json={"login_id": "kim", "password": temp})
    assert r.status_code == 401 and r.json()["code"] == "TEMP_PASSWORD_EXPIRED"
    # 틀린 비밀번호에는 만료를 알려 주지 않는다
    r = client.post("/api/auth/login", json={"login_id": "kim", "password": "Wrong123!x"})
    assert r.json()["code"] == "LOGIN_FAILED"
    # 다시 발급하면 된다
    login(client, "chief")
    uid = users(client)["kim"]["id"]
    temp2 = client.post(f"/api/admin/users/{uid}/reset-password").json()["temp_password"]
    assert temp2 != temp
    login(client, "kim", temp2)


def test_session_from_before_expiry_cannot_change_password(admin):
    """만료 전에 얻은 세션이 남아 있어도 만료 뒤에는 바꾸지 못한다."""
    client, settings = admin
    r = create(client, "kim").json()
    login(client, "kim", r["temp_password"])
    conn = connect(settings.db_path)
    conn.execute("UPDATE users SET temp_password_expires_at = '2026-11-11T00:00:00Z' WHERE id = ?", (r["id"],))
    conn.close()
    r = client.post("/api/auth/password", json={"current_password": r["temp_password"], "new_password": GOOD_PW})
    assert r.status_code == 401 and r.json()["code"] == "TEMP_PASSWORD_EXPIRED"


def test_legacy_fixed_initial_password_is_expired(admin):
    """만료 시각이 없는 옛 초기 비밀번호 계정 — 모두가 아는 값이므로 로그인시키지 않는다."""
    client, settings = admin
    uid = create(client, "kim").json()["id"]
    from app.passwords import hasher
    conn = connect(settings.db_path)
    conn.execute("UPDATE users SET password_hash = ?, temp_password_expires_at = NULL WHERE id = ?",
                 (hasher.hash("hlihli1!"), uid))
    conn.close()
    client.cookies.clear()
    r = client.post("/api/auth/login", json={"login_id": "kim", "password": "hlihli1!"})
    assert r.json()["code"] == "TEMP_PASSWORD_EXPIRED"


def test_login_id_never_reused(admin):
    client, _ = admin
    uid = create(client, "kim").json()["id"]
    client.delete(f"/api/admin/users/{uid}?posts=keep")
    r = create(client, "kim")
    assert r.status_code == 409 and r.json()["code"] == "LOGIN_ID_TAKEN"


@pytest.mark.parametrize("login_id", [
    "admin", "admin001", "admin.kim", "admin-2", "administrator", "root", "root001", "root-1", "0root",
    "system", "sys.admin", "test01", "user1", "guest", "owner", "primary-owner", "member", "webmaster9",
    "rooted", "users", "testa", "tester01", "systems.kim", "members", "guest-kim", "1root",
])
def test_reserved_login_id_is_rejected(admin, login_id):
    client, _ = admin
    r = create(client, login_id)
    assert r.status_code == 400 and r.json()["code"] == "RESERVED_LOGIN_ID"
    assert login_id not in users(client, include_deleted=True)


@pytest.mark.parametrize("login_id", ["kim", "kim001", "jwjo", "badmin", "kim.root", "my-test", "rooney"])
def test_non_reserved_login_id_is_accepted(admin, login_id):
    client, _ = admin
    assert create(client, login_id).status_code == 200


def test_reserved_login_id_rejected_at_setup(env):
    client, _, console, _ = env
    for login_id in ("admin", "admin001", "root01"):
        r = do_setup(client, console, login_id=login_id)
        assert r.status_code == 400 and r.json()["code"] == "RESERVED_LOGIN_ID"
    assert do_setup(client, console, login_id="chief").status_code == 200


def test_existing_reserved_account_can_still_log_in(admin):
    """규칙을 넣기 전에 만든 계정 (예: 최초 설정의 admin) 은 그대로 로그인한다."""
    client, settings = admin
    add_user(settings, "admin", role="owner")
    login(client, "admin")  # 200 이 아니면 helpers.login 이 실패시킨다
    assert client.get("/api/auth/me").json()["login_id"] == "admin"


def test_scope_table(admin):
    """docs/design/01 §3-9 표."""
    client, settings = admin
    owner_id = create(client, "own", "owner").json()["id"]
    member_id = create(client, "mem").json()["id"]
    other_owner = create(client, "own2", "owner").json()["id"]
    # owner 로 로그인하려고 비밀번호를 규칙에 맞는 값으로 바꿔 둔다
    from app.passwords import hasher
    conn = connect(settings.db_path)
    conn.execute("UPDATE users SET password_hash = ?, must_change_password = 0 WHERE id = ?",
                 (hasher.hash(GOOD_PW), owner_id))
    conn.close()

    login(client, "own")
    # owner → member 만
    assert create(client, "mem2").status_code == 200
    assert create(client, "own3", "owner").status_code == 403
    assert client.post(f"/api/admin/users/{member_id}/reset-password").status_code == 200
    assert client.post(f"/api/admin/users/{other_owner}/reset-password").status_code == 403
    assert client.delete(f"/api/admin/users/{other_owner}?posts=keep").status_code == 403
    assert client.delete("/api/admin/users/1?posts=keep").status_code == 403  # primary-owner

    login(client, "chief")
    # primary-owner → owner · member, 자신은 안 됨 (FR-84)
    assert client.post(f"/api/admin/users/{other_owner}/unlock").status_code == 200
    assert client.delete("/api/admin/users/1?posts=keep").status_code == 403
    assert client.delete(f"/api/admin/users/{other_owner}?posts=keep").status_code == 200


def test_member_cannot_use_admin_api(admin):
    client, settings = admin
    add_user(settings, "kim")
    login(client, "kim")
    assert client.get("/api/admin/users").status_code == 403
    assert create(client, "x").status_code == 403


def test_delete_user_keep_posts_makes_them_read_only(admin):
    client, settings = admin
    uid = add_user(settings, "kim")
    login(client, "kim")
    pid = new_page(client, "김 글")
    login(client, "chief")
    client.delete(f"/api/admin/users/{uid}?posts=keep")
    p = client.get(f"/api/pages/{pid}").json()
    # FR-83-1 — 읽기 전용. 다만 primary-owner 는 편집할 수 있다 (D-29). 다른 사람의 경우는 test_access.py
    assert p["read_only"] is True and p["can_edit"] is True and p["can_delete"] is True
    assert p["author"]["deleted"] is True
    # 삭제된 사용자는 로그인 못 한다
    client.cookies.clear()
    assert client.post("/api/auth/login", json={"login_id": "kim", "password": GOOD_PW}).status_code == 401


def test_delete_user_with_posts_lifts_others(admin):
    client, settings = admin
    uid = add_user(settings, "kim")
    login(client, "kim")
    r = new_page(client, "김 루트")
    login(client, "chief")
    x = new_page(client, "관리자 하위", r)
    login(client, "kim")
    new_page(client, "김 하위", x)
    login(client, "chief")
    res = client.delete(f"/api/admin/users/{uid}?posts=delete").json()
    assert len(res["trashed_page_ids"]) == 2
    tree = {t["title"]: t["parent_id"] for t in client.get("/api/pages/tree").json()}
    assert tree == {"관리자 하위": None}


def test_user_sessions_killed_on_delete_and_reset(admin):
    client, settings = admin
    uid = add_user(settings, "kim")
    login(client, "kim")
    sid = client.cookies.get("wiki_session")
    login(client, "chief")
    client.post(f"/api/admin/users/{uid}/reset-password")
    client.cookies.clear()
    assert client.get("/api/auth/me", headers={"Cookie": f"wiki_session={sid}"}).status_code == 401


def test_author_pages_and_bulk_delete(admin):
    client, settings = admin
    uid = add_user(settings, "kim")
    login(client, "kim")
    a = new_page(client, "A")
    b = new_page(client, "B")
    login(client, "chief")
    client.delete(f"/api/admin/users/{uid}?posts=keep")
    listed = client.get(f"/api/admin/users/{uid}/pages").json()
    assert listed["user"]["deleted"] is True and {p["id"] for p in listed["pages"]} == {a, b}
    assert client.post("/api/admin/pages/bulk-delete", json={"page_ids": [a, b, a, 999]}).json() == {"deleted": [a, b]}
    assert client.get(f"/api/admin/users/{uid}/pages").json()["pages"] == []


def test_inactive_users_marked_after_30_days_without_login(env):
    """장기 미사용 (FR-86-1) — 마지막 로그인(없으면 만든 날)에서 30일. 서버 시각으로 판정한다"""
    client, clock, console, settings = env
    do_setup(client, console)
    kim_temp = create(client, "kim").json()["temp_password"]
    create(client, "lee")  # 한 번도 로그인하지 않는다
    clock.advance(hours=1)  # 임시 비밀번호가 살아 있을 때
    client.cookies.clear()
    login(client, "kim", kim_temp)
    clock.advance(days=29, hours=23)
    client.cookies.clear()
    login(client, "chief")
    u = users(client)
    assert u["kim"]["last_login_at"] is not None and u["kim"]["inactive"] is False  # 로그인한 지 29일 23시간
    assert u["lee"]["last_login_at"] is None and u["lee"]["inactive"] is True       # 만든 지 딱 30일
    assert u["chief"]["inactive"] is False
    clock.advance(hours=1)
    login(client, "chief")  # 미사용 로그아웃(30분)이 지났다
    assert users(client)["kim"]["inactive"] is True                                 # 딱 30일
    uid = users(client)["kim"]["id"]
    temp2 = client.post(f"/api/admin/users/{uid}/reset-password").json()["temp_password"]
    client.cookies.clear()
    login(client, "kim", temp2)  # 다시 로그인하면 풀린다
    client.cookies.clear()
    login(client, "chief")
    assert users(client)["kim"]["inactive"] is False


def test_dormant_users_locked_after_90_days(env):
    """장기 미사용 자동 잠금 (FR-86-2) — 주기 작업 · 로그인 시도 둘 다 잠근다. primary-owner 는 잠그지 않는다"""
    from app.jobs import run_cleanup
    client, clock, console, settings = env
    do_setup(client, console)
    create(client, "kim")
    create(client, "lee")
    clock.advance(days=89, hours=23)
    assert run_cleanup(settings, clock())["dormant_locked"] == 0  # 아직 90일 전
    clock.advance(hours=1)
    # lee 는 주기 작업이 돌기 전에 로그인을 시도한다 — 비밀번호를 보기 전에 잠근다
    client.cookies.clear()
    r = client.post("/api/auth/login", json={"login_id": "lee", "password": "Wrong123!x"})
    # 비밀번호가 틀리면 잠김을 드러내지 않는다 (보안 점검 F5) — 잠금은 아래 목록 · 감사 로그로 확인한다
    assert r.status_code == 401 and r.json()["code"] == "LOGIN_FAILED"
    assert run_cleanup(settings, clock())["dormant_locked"] == 1  # kim
    login(client, "chief")  # primary-owner 는 90일이 지나도 잠그지 않는다
    u = users(client)
    assert u["kim"]["status"] == "dormant" and u["lee"]["status"] == "dormant"
    with connect(settings.db_path) as conn:
        reasons = [r[0] for r in conn.execute(
            "SELECT json_extract(detail_json, '$.reason') FROM audit_logs WHERE action = 'auth.lock'")]
    assert reasons.count("dormant") == 2
    # 잠금을 풀면 미사용 기간을 다시 센다 — 바로 다시 잠기지 않는다
    assert client.post(f"/api/admin/users/{u['kim']['id']}/unlock").status_code == 200
    assert run_cleanup(settings, clock())["dormant_locked"] == 0
    u = users(client)
    assert u["kim"]["status"] == "temp_password" and u["kim"]["inactive"] is False


def test_dormant_unlock_issues_new_temp_password(env):
    """장기 미사용 잠금도 풀 때 임시 비밀번호를 새로 발급한다 — 잠긴 동안 알아낸 비밀번호로 들어오지 못하게 (보안 점검 2차 F1)"""
    client, clock, console, settings = env
    do_setup(client, console)
    old_pw = create(client, "kim").json()["temp_password"]
    with connect(settings.db_path) as conn:
        conn.execute("UPDATE users SET locked_at = ?, lock_reason = 'dormant' WHERE login_id = 'kim'", (iso(clock()),))
    kim = users(client)["kim"]
    r = client.post(f"/api/admin/users/{kim['id']}/unlock")
    assert r.status_code == 200 and r.json()["temp_password"] and r.json()["temp_password"] != old_pw
    client.cookies.clear()
    assert client.post("/api/auth/login", json={"login_id": "kim", "password": old_pw}).status_code == 401
    assert client.post("/api/auth/login", json={"login_id": "kim", "password": r.json()["temp_password"]}).status_code == 200


def test_password_failure_lock_shows_reason_and_count(env):
    """비밀번호 연속 오류 잠김 — 목록에 오류 횟수가 나오고 까닭이 남는다 (장기 미사용 잠김과 구분)"""
    from app.policy import LOGIN_MAX_FAILURES
    client, clock, console, settings = env
    do_setup(client, console)
    old_pw = create(client, "kim").json()["temp_password"]
    client.cookies.clear()
    for _ in range(LOGIN_MAX_FAILURES):
        client.post("/api/auth/login", json={"login_id": "kim", "password": "Wrong123!x"})
    # 잠긴 뒤에는 맞는 비밀번호도 '틀림' 이다 — 맞혀 볼 수 없다 (보안 점검 2차 F1)
    assert client.post("/api/auth/login", json={"login_id": "kim", "password": old_pw}).status_code == 401
    login(client, "chief")
    kim = users(client)["kim"]
    assert kim["status"] == "locked" and kim["failed_login_count"] == LOGIN_MAX_FAILURES
    with connect(settings.db_path) as conn:
        assert conn.execute("SELECT lock_reason FROM users WHERE login_id = 'kim'").fetchone()[0] == "too_many_failures"
    # 풀 때는 임시 비밀번호를 함께 발급한다 — 잠긴 동안 새어 나간 비밀번호로 들어오지 못하게 (보안 점검 F5)
    r = client.post(f"/api/admin/users/{kim['id']}/unlock")
    assert r.status_code == 200 and r.json()["temp_password"] and r.headers["cache-control"] == "no-store"
    assert users(client)["kim"]["status"] == "temp_password"
    client.cookies.clear()
    assert client.post("/api/auth/login", json={"login_id": "kim", "password": old_pw}).status_code == 401  # 맞혀 둔 옛 비밀번호는 끝났다
    login(client, "chief")
    assert "temp_password" not in client.post(f"/api/admin/users/{kim['id']}/unlock").json()  # 잠기지 않은 계정은 그대로


def test_cli_reset_restarts_dormant_period(env, monkeypatch):
    """비상 CLI 초기화도 화면 초기화처럼 장기 미사용 기간을 다시 센다 — 다음 주기 작업이 바로 다시 잠그지 않게 (FR-86-2)"""
    from app import cli
    from app.jobs import run_cleanup
    client, clock, console, settings = env
    do_setup(client, console)
    create(client, "kim")
    clock.advance(days=91)
    assert run_cleanup(settings, clock())["dormant_locked"] == 1
    monkeypatch.setenv("WIKI_DATA_DIR", str(settings.data_dir))
    monkeypatch.setenv("WIKI_KEY_DIR", str(settings.key_folder))
    monkeypatch.setattr(cli, "utc_now", clock)
    assert cli.reset_password("kim") == 0
    assert run_cleanup(settings, clock())["dormant_locked"] == 0


def test_reset_all_passwords(env):
    """비밀번호 일괄 초기화 — primary-owner 만, 비밀번호 재확인 뒤. 본인 빼고 모두 임시 비밀번호 · 로그아웃 (2026-12-09)"""
    from tests.pwenv import seal
    client, clock, console, settings = env
    do_setup(client, console)
    create(client, "kim")
    add_user(settings, "boss", role="owner")
    add_user(settings, "lee")
    body = lambda pw: {"password_envelope": seal(client, "reauth", {"password": pw})}  # noqa: E731
    URL = "/api/admin/users/reset-all-passwords"
    login(client, "boss")  # owner 는 못 한다
    assert client.post(URL, json=body(GOOD_PW)).json()["code"] == "PRIMARY_OWNER_ONLY"
    # primary-owner — 틀린 비밀번호면 아무것도 바꾸지 않는다
    login(client, "chief")
    assert client.post(URL, json=body("Wrong!pass1")).json()["code"] == "CURRENT_PASSWORD_WRONG"
    client.cookies.clear()
    assert client.post("/api/auth/login", json={"login_id": "lee", "password": GOOD_PW}).status_code == 200
    lee_cookie = dict(client.cookies)
    login(client, "chief")
    r = client.post(URL, json=body(GOOD_PW))
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    got = {u["login_id"]: u["temp_password"] for u in r.json()["users"]}
    assert set(got) == {"kim", "boss", "lee"}  # 본인(chief) 빼고 모두
    assert all(check_password_rule(p) == [] for p in got.values()) and len(set(got.values())) == 3
    assert client.get("/api/auth/me").status_code == 200  # 실행한 본인은 로그인 그대로
    # 다른 사람은 로그아웃 · 옛 비밀번호 거절 · 임시 비밀번호로 들어가 바꿔야 한다
    client.cookies.clear()
    client.cookies.update(lee_cookie)
    assert client.get("/api/auth/me").status_code == 401
    client.cookies.clear()
    assert client.post("/api/auth/login", json={"login_id": "lee", "password": GOOD_PW}).status_code == 401
    assert client.post("/api/auth/login", json={"login_id": "lee", "password": got["lee"]}).status_code == 200
    assert client.get("/api/auth/me").json()["must_change_password"] is True
    with connect(settings.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'user.password_reset' "
                            "AND json_extract(detail_json, '$.bulk')").fetchone()[0] == 3
        assert conn.execute("SELECT json_extract(detail_json, '$.count') FROM audit_logs "
                            "WHERE action = 'user.password_reset_all'").fetchone()[0] == 3
        assert not any(p in "\n".join(conn.iterdump()) for p in got.values())  # 임시 비밀번호는 어디에도 저장하지 않는다



def test_temp_password_never_starts_like_a_formula():
    """임시 비밀번호는 = + - @ 로 시작하지 않는다 — CSV 를 엑셀로 열면 수식이 된다 (보안 점검 2차 F11)"""
    from app.passwords import CSV_FORMULA_LEAD
    assert all(generate_temp_password()[0] not in CSV_FORMULA_LEAD for _ in range(2000))


def test_temp_password_hash_is_made_outside_write_transaction(env, monkeypatch):
    """느린 해시를 쓰기 트랜잭션 안에서 하면 그동안 모든 요청이 막힌다 (300명이면 7초 넘게) — 2026-12-28"""
    import sqlite3

    from app import users_api
    from app.db import connect
    from tests.pwenv import seal
    client, _, settings = setup_with_member(env)
    kim = next(u["id"] for u in client.get("/api/admin/users").json() if u["login_id"] == "kim")
    real, calls = users_api.issue_temp_password, []

    def issue(at):
        c = sqlite3.connect(settings.db_path, timeout=0, isolation_level=None)
        c.execute("BEGIN IMMEDIATE")  # 다른 쓰기가 열려 있으면 여기서 'database is locked'
        c.execute("ROLLBACK")
        c.close()
        calls.append(1)
        return real(at)
    monkeypatch.setattr(users_api, "issue_temp_password", issue)
    assert client.post(f"/api/admin/users/{kim}/reset-password").status_code == 200
    c = connect(settings.db_path)
    c.execute("UPDATE users SET locked_at = '2026-11-12T00:00:00Z' WHERE id = ?", (kim,))
    c.close()
    assert client.post(f"/api/admin/users/{kim}/unlock").json()["temp_password"]
    r = client.post("/api/admin/users/reset-all-passwords", json={"password_envelope": seal(client, "reauth", {"password": GOOD_PW})})
    assert r.status_code == 200 and len(r.json()["users"]) == 1
    assert len(calls) == 3
