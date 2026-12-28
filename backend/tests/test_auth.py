from __future__ import annotations

import sqlite3

import pytest

from app import audit
from app.db import connect
from app.passwords import check_password_rule
from tests.conftest import GOOD_PW, ORIGIN, do_setup


# ---------- 비밀번호 규칙 (FR-62) ----------

@pytest.mark.parametrize("pw,expected", [
    ("Abcdef1!", []),
    ("Abcde1!", ["LENGTH"]),                      # 7자
    ("A" + "b" * 60 + "1!c", []),                 # 64자
    ("A" + "b" * 61 + "1!c", ["LENGTH"]),          # 65자
    ("abcdef1!", ["UPPER"]),
    ("ABCDEF1!", ["LOWER"]),
    ("Abcdefg!", ["DIGIT"]),
    ("Abcdefg1", ["SPECIAL"]),
    ("Abc def1!", ["WHITESPACE"]),
    ("Abcdef1!\ud800", ["ENCODING"]),              # 짝 없는 서로게이트 — UTF-8 로 바꿀 수 없다 (보안 점검 F2)
])
def test_password_rule(pw, expected):
    assert check_password_rule(pw) == expected


# ---------- 최초 설정 (FR-71~79) ----------

def test_token_printed_on_startup_and_not_in_api(env):
    client, _, console, settings = env
    token = console.last_token()
    status = client.get("/api/setup/status").json()
    assert status["needs_setup"] is True
    assert token.replace("-", "") not in client.get("/api/setup/status").text
    assert token.replace("-", "") not in client.post("/api/setup/token").text
    log = (settings.logs_dir / "app.log").read_text(encoding="utf-8")
    assert token not in log and token.replace("-", "") not in log


def test_setup_requires_token(env):
    client, _, console, _ = env
    r = client.post("/api/setup", json={"token": "WRONG-WRONG-WRON", "login_id": "chief",
                                        "display_name": "관리자", "password": GOOD_PW})
    assert r.status_code == 400 and r.json()["code"] == "SETUP_TOKEN_INVALID"
    r = do_setup(client, console)
    assert r.status_code == 200
    assert r.json()["role"] == "primary-owner"
    assert client.get("/api/auth/me").json()["login_id"] == "chief"
    assert client.get("/api/setup/status").json()["needs_setup"] is False


def test_token_accepts_lowercase_without_hyphens(env):
    client, _, console, _ = env
    token = console.last_token().replace("-", "").lower()
    r = client.post("/api/setup", json={"token": token, "login_id": "chief",
                                        "display_name": "관리자", "password": GOOD_PW})
    assert r.status_code == 200


def test_token_expires_after_ttl(env):
    client, clock, console, _ = env
    token = console.last_token()
    clock.advance(minutes=5)
    r = client.post("/api/setup", json={"token": token, "login_id": "chief",
                                        "display_name": "관리자", "password": GOOD_PW})
    assert r.json()["code"] == "SETUP_TOKEN_EXPIRED"
    # 새로 발급하면 콘솔에 새 토큰
    client.post("/api/setup/token")
    assert console.last_token() != token
    assert do_setup(client, console).status_code == 200


def test_token_revoked_after_too_many_failures(env):
    client, _, console, _ = env
    good = console.last_token()
    for _ in range(5):
        client.post("/api/setup", json={"token": "x", "login_id": "chief",
                                        "display_name": "관리자", "password": GOOD_PW})
    r = client.post("/api/setup", json={"token": good, "login_id": "chief",
                                        "display_name": "관리자", "password": GOOD_PW})
    assert r.json()["code"] == "SETUP_TOKEN_EXPIRED"


def test_setup_closed_after_first_owner(env):
    client, _, console, _ = env
    token = console.last_token()
    assert do_setup(client, console).status_code == 200
    r = client.post("/api/setup", json={"token": token, "login_id": "evil",
                                        "display_name": "x", "password": GOOD_PW})
    assert r.status_code == 409
    assert client.post("/api/setup/token").status_code == 409


def test_setup_enforces_password_rule(env):
    client, _, console, _ = env
    r = do_setup(client, console, password="short")
    assert r.status_code == 400 and r.json()["code"] == "PASSWORD_RULE"
    assert "short" not in r.text


# ---------- 로그인 · 잠금 · 세션 (FR-61~69) ----------

@pytest.fixture
def owner(env):
    client, clock, console, settings = env
    do_setup(client, console)
    client.post("/api/auth/logout")
    return client, clock, settings


def test_login_logout(owner):
    client, _, _ = owner
    assert client.get("/api/auth/me").status_code == 401
    r = client.post("/api/auth/login", json={"login_id": "CHIEF", "password": GOOD_PW})
    assert r.status_code == 200
    assert client.get("/api/auth/me").status_code == 200
    client.post("/api/auth/logout")
    assert client.get("/api/auth/me").status_code == 401


def test_login_failure_message_is_uniform(owner):
    client, _, _ = owner
    a = client.post("/api/auth/login", json={"login_id": "chief", "password": "Wrong123!"})
    b = client.post("/api/auth/login", json={"login_id": "nobody", "password": "Wrong123!"})
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json()


def test_lock_after_five_failures(owner):
    client, _, settings = owner
    for _ in range(5):
        client.post("/api/auth/login", json={"login_id": "chief", "password": "Wrong123!"})
    r = client.post("/api/auth/login", json={"login_id": "chief", "password": GOOD_PW})
    # chief 는 primary-owner — 잠기지 않고 대기에 들어간다. 대기 중에는 비밀번호를 확인하지 않아 '틀림' (2026-12-08)
    assert r.status_code == 401 and r.json()["code"] == "LOGIN_FAILED"
    assert _admin_row(settings)["login_retry_after"] is not None


def test_success_resets_failure_count(owner):
    client, _, _ = owner
    for _ in range(4):
        client.post("/api/auth/login", json={"login_id": "chief", "password": "Wrong123!"})
    assert client.post("/api/auth/login", json={"login_id": "chief", "password": GOOD_PW}).status_code == 200
    client.post("/api/auth/logout")
    for _ in range(4):
        client.post("/api/auth/login", json={"login_id": "chief", "password": "Wrong123!"})
    assert client.post("/api/auth/login", json={"login_id": "chief", "password": GOOD_PW}).status_code == 200


def test_session_status_does_not_extend_session(owner):
    client, clock, _ = owner
    client.post("/api/auth/login", json={"login_id": "chief", "password": GOOD_PW})
    clock.advance(minutes=10)
    r = client.get("/api/auth/session").json()
    assert r["idle_timeout_seconds"] == 30 * 60
    assert r["idle_remaining_seconds"] == 20 * 60  # 조회만 했으니 10분 전 사용 기준 그대로
    clock.advance(minutes=19)
    assert client.get("/api/auth/session").json()["idle_remaining_seconds"] == 60
    clock.advance(minutes=1, seconds=1)  # 조회를 계속해도 미사용 로그아웃된다
    r = client.get("/api/auth/session")
    assert r.status_code == 401 and r.json()["code"] == "SESSION_EXPIRED"


def test_session_status_resets_after_real_request(owner):
    client, clock, _ = owner
    client.post("/api/auth/login", json={"login_id": "chief", "password": GOOD_PW})
    clock.advance(minutes=10)
    client.get("/api/pages/tree")
    r = client.get("/api/auth/session").json()
    assert r["idle_remaining_seconds"] == 30 * 60
    assert r["max_remaining_seconds"] == 8 * 3600 - 10 * 60


def test_idle_timeout(owner):
    client, clock, _ = owner
    client.post("/api/auth/login", json={"login_id": "chief", "password": GOOD_PW})
    clock.advance(minutes=29)
    assert client.get("/api/auth/me").status_code == 200   # 사용하면 연장된다
    clock.advance(minutes=29)
    assert client.post("/api/auth/keepalive").status_code == 200
    clock.advance(minutes=30, seconds=1)
    r = client.get("/api/auth/me")
    assert r.status_code == 401 and r.json()["code"] == "SESSION_EXPIRED"


def test_password_change_rotates_sessions(owner):
    client, _, _ = owner
    client.post("/api/auth/login", json={"login_id": "chief", "password": GOOD_PW})
    old = client.cookies.get("wiki_session")
    r = client.post("/api/auth/password", json={"current_password": GOOD_PW, "new_password": "Newpass2@"})
    assert r.status_code == 200
    assert client.cookies.get("wiki_session") != old
    new = client.cookies.get("wiki_session")
    client.cookies.clear()
    assert client.get("/api/auth/me", headers={"Cookie": f"wiki_session={old}"}).status_code == 401
    assert client.get("/api/auth/me", headers={"Cookie": f"wiki_session={new}"}).status_code == 200
    assert client.post("/api/auth/login", json={"login_id": "chief", "password": "Newpass2@"}).status_code == 200


def test_must_change_password_blocks_other_api(owner):
    client, _, settings = owner
    conn = connect(settings.db_path)
    conn.execute("UPDATE users SET must_change_password = 1, temp_password_expires_at = '2099-01-01T00:00:00Z'")
    conn.close()
    client.post("/api/auth/login", json={"login_id": "chief", "password": GOOD_PW})
    assert client.get("/api/auth/me").json()["must_change_password"] is True
    from app.sessions import current_user  # 일반 API 용 의존성이 막는지
    from fastapi import Depends
    app = client.app

    @app.get("/api/_probe")
    def probe(_=Depends(current_user)):
        return {"ok": True}

    r = client.get("/api/_probe")
    assert r.status_code == 403 and r.json()["code"] == "PASSWORD_CHANGE_REQUIRED"


def test_cookie_attributes(env):
    client, _, console, settings = env
    client.app.state.settings = settings.__class__(**{**settings.__dict__, "cookie_secure": True})
    r = do_setup(client, console)
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "secure" in cookie


# ---------- CSRF (03 §3-3) ----------

def test_origin_required_for_writes(owner):
    client, _, _ = owner
    r = client.post("/api/auth/login", json={"login_id": "chief", "password": GOOD_PW},
                    headers={"Origin": "http://evil.example"})
    assert r.status_code == 403 and r.json()["code"] == "ORIGIN_REJECTED"
    del client.headers["Origin"]
    r = client.post("/api/auth/login", json={"login_id": "chief", "password": GOOD_PW})
    assert r.status_code == 403
    client.headers["Origin"] = ORIGIN


# ---------- 감사 로그 (NFR-08 · 03 §7) ----------

def test_audit_chain_and_append_only(owner):
    client, _, settings = owner
    client.post("/api/auth/login", json={"login_id": "chief", "password": "Wrong123!"})
    conn = connect(settings.db_path)
    actions = [r["action"] for r in conn.execute("SELECT action FROM audit_logs ORDER BY id")]
    assert actions[:3] == ["setup.token_issue", "setup.complete", "auth.login"]
    assert "auth.login_fail" in actions
    assert audit.verify_chain(conn) is None
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE audit_logs SET action = 'x' WHERE id = 1")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM audit_logs")
    # 트리거를 우회해 고치면 사슬 검사가 잡는다
    conn.execute("DROP TRIGGER audit_logs_no_update")
    conn.execute("UPDATE audit_logs SET action = 'tampered' WHERE id = 2")
    assert audit.verify_chain(conn) == 2
    conn.close()


def test_audit_has_no_secrets(owner):
    client, _, settings = owner
    client.post("/api/auth/login", json={"login_id": "chief", "password": "Wrong123!"})
    conn = connect(settings.db_path)
    dump = "\n".join(str(tuple(r)) for r in conn.execute("SELECT * FROM audit_logs"))
    conn.close()
    assert GOOD_PW not in dump and "Wrong123!" not in dump


def test_unknown_login_id_is_not_stored(owner):
    """아이디 칸에 비밀번호를 친 경우 그 값이 지울 수 없는 감사 로그에 남으면 안 된다 (NFR-09)."""
    client, _, settings = owner
    client.post("/api/auth/login", json={"login_id": "Secret9!x", "password": "x"})
    client.post("/api/auth/login", json={"login_id": "a" * 100_000, "password": "x"})
    conn = connect(settings.db_path)
    dump = "\n".join(str(tuple(r)) for r in conn.execute("SELECT * FROM audit_logs"))
    conn.close()
    assert "secret9!x" not in dump.lower() and "a" * 100 not in dump


# ---------- 보안 점검 회귀 (동시 요청 · 비밀번호 변경) ----------

def test_parallel_wrong_passwords_are_capped(owner):
    """동시에 틀린 비밀번호를 보내도 실제로 비밀번호를 확인하는 횟수는 상한까지만이고 계정이 잠긴다."""
    import threading
    from app.policy import LOGIN_MAX_FAILURES

    client, _, settings = owner
    from tests.helpers import add_user
    add_user(settings, "kim")  # 잠기는 계정 (primary-owner 는 잠그지 않는다 — FR-68-2)
    from app.signup_api import SignupThrottle
    client.app.state.login_id_throttle = SignupThrottle(1000)  # 이 시험은 계정 잠금을 본다 — 주소 + 아이디 상한(2차 F12)은 따로
    n = 30
    barrier = threading.Barrier(n)

    def hit(i):
        barrier.wait()
        client.post("/api/auth/login", json={"login_id": "kim", "password": f"Wrong{i}!x"})

    threads = [threading.Thread(target=hit, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    conn = connect(settings.db_path)
    row = conn.execute("SELECT failed_login_count, locked_at FROM users WHERE login_id = 'kim'").fetchone()
    verified = conn.execute(
        "SELECT COUNT(*) FROM audit_logs WHERE action = 'auth.login_fail' AND detail_json LIKE '%bad_password%'"
    ).fetchone()[0]
    conn.close()
    assert verified == LOGIN_MAX_FAILURES
    assert row["locked_at"] is not None
    # 잠긴 계정은 맞는 비밀번호도 '틀림' 이다 (보안 점검 2차 F1)
    assert client.post("/api/auth/login", json={"login_id": "kim", "password": GOOD_PW}).status_code == 401


def test_wrong_current_password_counts_toward_lock(owner):
    client, _, settings = owner
    from tests.helpers import add_user
    add_user(settings, "kim")
    client.post("/api/auth/login", json={"login_id": "kim", "password": GOOD_PW})
    codes = [client.post("/api/auth/password", json={"current_password": "Wrong123!", "new_password": "Newpass2@"}).status_code
             for _ in range(5)]
    assert codes == [400, 400, 400, 400, 423]
    assert client.get("/api/auth/me").status_code == 401  # 잠기면 세션도 끊긴다


def test_correct_current_password_resets_count(owner):
    client, _, settings = owner
    client.post("/api/auth/login", json={"login_id": "chief", "password": GOOD_PW})
    for _ in range(4):
        client.post("/api/auth/password", json={"current_password": "Wrong123!", "new_password": "Newpass2@"})
    r = client.post("/api/auth/password", json={"current_password": GOOD_PW, "new_password": "Newpass2@"})
    assert r.status_code == 200
    conn = connect(settings.db_path)
    assert conn.execute("SELECT failed_login_count FROM users").fetchone()[0] == 0
    conn.close()


def test_client_ip_uses_nearest_hop(owner):
    """nginx 가 덮어쓴 값만 믿는다. 값이 여럿이면 가장 뒤(가장 가까운 앞단)를 쓴다 (03 §2-5)."""
    client, _, settings = owner
    client.post("/api/auth/login", json={"login_id": "chief", "password": GOOD_PW},
                headers={"X-Forwarded-For": "203.0.113.66, 10.0.0.5"})
    conn = connect(settings.db_path)
    ip = conn.execute("SELECT client_ip FROM audit_logs WHERE action = 'auth.login' ORDER BY id DESC").fetchone()[0]
    conn.close()
    assert ip == "10.0.0.5"


def test_unknown_id_locks_like_existing_id(owner):
    """있는 아이디와 없는 아이디의 응답이 같다 — 틀린 비밀번호는 잠긴 뒤에도 '틀림' 이다 (보안 점검 F5)."""
    client, _, settings = owner
    from tests.helpers import add_user
    add_user(settings, "kim")
    known = [client.post("/api/auth/login", json={"login_id": "kim", "password": "bad"}) for _ in range(6)]
    unknown = [client.post("/api/auth/login", json={"login_id": "nobody", "password": "bad"}) for _ in range(6)]
    assert [r.status_code for r in known] == [r.status_code for r in unknown] == [401] * 6
    assert {str(r.json()) for r in known + unknown} == {str(known[0].json())}
    # kim 은 실제로 잠겼다 — 맞는 비밀번호를 줘도 '틀림' 이라 응답으로는 알 수 없다 (보안 점검 2차 F1)
    r = client.post("/api/auth/login", json={"login_id": "kim", "password": GOOD_PW})
    assert r.status_code == 401 and str(r.json()) == str(known[0].json())
    conn = connect(settings.db_path)
    assert conn.execute("SELECT locked_at FROM users WHERE login_id = 'kim'").fetchone()[0] is not None
    conn.close()


def test_unknown_login_counter_is_bounded(monkeypatch):
    from app import unknown_logins as m
    monkeypatch.setattr(m, "MAX_ENTRIES", 3)
    c = m.UnknownLoginFailures()
    for i in range(10):
        c.fail(f"id{i}")
    assert len(c._counts) == 3


def test_session_max_lifetime(owner):
    """계속 써도 로그인 후 최대 유지 시간(01 §7)이 지나면 다시 로그인해야 한다."""
    from app.policy import SESSION_IDLE_TIMEOUT, SESSION_MAX_LIFETIME
    client, clock, _ = owner
    client.post("/api/auth/login", json={"login_id": "chief", "password": GOOD_PW})
    r = client.post("/api/auth/keepalive")
    assert r.json()["session_expires_at"] == "2026-11-12T08:00:00Z"  # FakeClock 시작 + 8시간
    step = SESSION_IDLE_TIMEOUT / 2
    elapsed = step
    while elapsed < SESSION_MAX_LIFETIME:
        clock.advance(seconds=step.total_seconds())
        assert client.post("/api/auth/keepalive").status_code == 200
        elapsed += step
    clock.advance(seconds=step.total_seconds())
    r = client.get("/api/auth/me")
    assert r.status_code == 401 and r.json()["code"] == "SESSION_MAX_AGE"


# ---------- primary-owner 는 잠그지 않고 기다리게 한다 (FR-68-2) ----------

def _admin_row(settings):
    conn = connect(settings.db_path)
    row = conn.execute("SELECT failed_login_count, locked_at, login_retry_after FROM users WHERE login_id = 'chief'").fetchone()
    conn.close()
    return row


def test_primary_owner_is_throttled_not_locked(owner):
    from app.policy import LOGIN_MAX_FAILURES, LOGIN_THROTTLE_FIRST
    client, clock, settings = owner
    bad = {"login_id": "chief", "password": "Wrong123!"}
    codes = [client.post("/api/auth/login", json=bad).status_code for _ in range(LOGIN_MAX_FAILURES)]
    assert codes == [401] * LOGIN_MAX_FAILURES  # 대기에 들어가도 틀린 비밀번호는 '틀림' (보안 점검 F5)
    row = _admin_row(settings)
    assert row["locked_at"] is None and row["login_retry_after"] is not None
    # 기다리는 동안은 비밀번호를 확인하지 않는다 — 맞는 비밀번호도 '틀림' (2026-12-08 요청자 결정, 대입 방지)
    r = client.post("/api/auth/login", json={"login_id": "chief", "password": GOOD_PW})
    assert r.status_code == 401 and r.json()["code"] == "LOGIN_FAILED"
    clock.advance(seconds=LOGIN_THROTTLE_FIRST.total_seconds())
    assert client.post("/api/auth/login", json={"login_id": "chief", "password": GOOD_PW}).status_code == 200
    row = _admin_row(settings)
    assert row["failed_login_count"] == 0 and row["login_retry_after"] is None


def test_primary_owner_wait_doubles_up_to_cap(owner):
    from app.policy import LOGIN_MAX_FAILURES, LOGIN_THROTTLE_FIRST, LOGIN_THROTTLE_MAX
    from app.db import parse_iso
    client, clock, settings = owner
    bad = {"login_id": "chief", "password": "Wrong123!"}
    for _ in range(LOGIN_MAX_FAILURES):
        client.post("/api/auth/login", json=bad)
    waits = []
    for _ in range(6):
        retry = parse_iso(_admin_row(settings)["login_retry_after"])
        waits.append(retry - clock())
        clock.t = retry
        assert client.post("/api/auth/login", json=bad).status_code == 401  # 틀린 비밀번호는 '틀림' (보안 점검 F5)
    assert waits[0] == LOGIN_THROTTLE_FIRST and waits[1] == LOGIN_THROTTLE_FIRST * 2
    assert max(waits) <= LOGIN_THROTTLE_MAX and waits[-1] == LOGIN_THROTTLE_MAX


def test_primary_owner_response_looks_like_lock(owner):
    """primary-owner 의 대기 응답이 다른 계정의 잠김 응답과 같다 — 어느 아이디가 primary-owner 인지 드러나지 않게."""
    client, _, settings = owner
    from tests.helpers import add_user
    add_user(settings, "kim")
    a = [client.post("/api/auth/login", json={"login_id": "chief", "password": "bad"}) for _ in range(6)]
    b = [client.post("/api/auth/login", json={"login_id": "kim", "password": "bad"}) for _ in range(6)]
    assert [r.status_code for r in a] == [r.status_code for r in b]
    assert a[-1].json() == b[-1].json()


def test_primary_owner_parallel_attempts_are_capped(owner):
    import threading
    from app.policy import LOGIN_MAX_FAILURES
    client, _, settings = owner
    n = 30
    barrier = threading.Barrier(n)

    def hit(i):
        barrier.wait()
        client.post("/api/auth/login", json={"login_id": "chief", "password": f"Wrong{i}!x"})

    threads = [threading.Thread(target=hit, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    conn = connect(settings.db_path)
    verified = conn.execute(
        "SELECT COUNT(*) FROM audit_logs WHERE action = 'auth.login_fail' AND detail_json LIKE '%bad_password%'"
    ).fetchone()[0]
    conn.close()
    assert verified == LOGIN_MAX_FAILURES
    assert _admin_row(settings)["locked_at"] is None


# ---------- 잠김은 비밀번호를 맞혔을 때만 알려 준다 (보안 점검 F5) ----------

def test_wrong_password_answers_alike_in_every_state(owner, monkeypatch):
    """틀린 비밀번호의 응답이 계정 상태와 관계없이 같고, 해시 계산도 언제나 한 번이다."""
    from app.passwords import hasher
    from app.policy import LOGIN_MAX_FAILURES
    from tests.helpers import add_user

    client, _, settings = owner
    for name in ("below", "edge", "admlock", "faillock", "sleepy"):
        add_user(settings, name)
    conn = connect(settings.db_path)
    conn.execute("UPDATE users SET failed_login_count = ? WHERE login_id = 'edge'", (LOGIN_MAX_FAILURES - 1,))
    conn.execute("UPDATE users SET locked_at = '2026-11-12T00:00:00Z' WHERE login_id = 'admlock'")  # 관리자 잠금
    conn.execute("UPDATE users SET locked_at = '2026-11-12T00:00:00Z', lock_reason = 'too_many_failures',"
                 " failed_login_count = ? WHERE login_id = 'faillock'", (LOGIN_MAX_FAILURES,))
    conn.execute("UPDATE users SET created_at = '2020-01-01T00:00:00Z', last_login_at = '2020-01-01T00:00:00Z'"
                 " WHERE login_id = 'sleepy'")  # 장기 미사용 — 로그인 시도에서 잠긴다
    conn.execute("UPDATE users SET failed_login_count = ?, login_retry_after = '2099-01-01T00:00:00Z'"
                 " WHERE login_id = 'chief'", (LOGIN_MAX_FAILURES,))  # primary-owner 대기
    conn.close()

    hasher.dummy_verify("warm-up")  # 시간 맞추기용 해시를 미리 만들어 둔다 (처음 한 번만 만든다)
    calls = []
    real = hasher._argon2_verify
    monkeypatch.setattr(hasher, "_argon2_verify", lambda *a: calls.append(1) or real(*a))

    answers = {}
    for name in ("nobody", "below", "edge", "admlock", "faillock", "sleepy", "chief"):
        calls.clear()
        r = client.post("/api/auth/login", json={"login_id": name, "password": "Wrong123!"})
        assert len(calls) == 1, (name, calls)  # 어느 길이든 Argon2 확인 한 번
        answers[name] = (r.status_code, r.json())
    assert len(set(map(str, answers.values()))) == 1, answers
    assert answers["nobody"][0] == 401 and answers["nobody"][1]["code"] == "LOGIN_FAILED"

    conn = connect(settings.db_path)
    st = {r["login_id"]: r for r in conn.execute("SELECT login_id, locked_at, lock_reason, failed_login_count FROM users")}
    reasons = [r[0] for r in conn.execute(
        "SELECT json_extract(detail_json, '$.reason') FROM audit_logs WHERE action = 'auth.login_fail'")]
    locks = [r[0] for r in conn.execute(
        "SELECT json_extract(detail_json, '$.reason') FROM audit_logs WHERE action = 'auth.lock'")]
    conn.close()
    # 상태 변화는 그대로 — 상한에 닿은 계정은 잠기고, 장기 미사용은 잠기고, 잠긴 계정의 시도도 감사 로그에 남는다
    assert st["edge"]["locked_at"] and st["edge"]["lock_reason"] == "too_many_failures"
    assert st["sleepy"]["locked_at"] and st["sleepy"]["lock_reason"] == "dormant"
    assert st["below"]["locked_at"] is None and st["below"]["failed_login_count"] == 1
    assert sorted(locks) == ["dormant", "too_many_failures"]
    assert reasons.count("locked") == 3 and reasons.count("wait") == 1 and reasons.count("unknown_user") == 1
    assert reasons.count("bad_password") == 2


def test_locked_accounts_never_check_password(owner):
    """잠김 · 장기 미사용 · primary-owner 대기 모두 비밀번호를 확인하지 않고 '틀림' 으로 답한다 (보안 점검 2차 F1).
    확인해 주면 실패를 세지 않는 잠긴 계정에 무제한으로 맞혀 볼 수 있었다."""
    from app.policy import LOGIN_MAX_FAILURES
    from tests.helpers import add_user

    client, _, settings = owner
    for name in ("faillock", "sleepy"):
        add_user(settings, name)
    conn = connect(settings.db_path)
    conn.execute("UPDATE users SET locked_at = '2026-11-12T00:00:00Z', lock_reason = 'too_many_failures'"
                 " WHERE login_id = 'faillock'")
    conn.execute("UPDATE users SET created_at = '2020-01-01T00:00:00Z', last_login_at = '2020-01-01T00:00:00Z'"
                 " WHERE login_id = 'sleepy'")
    conn.execute("UPDATE users SET failed_login_count = ?, login_retry_after = '2099-01-01T00:00:00Z'"
                 " WHERE login_id = 'chief'", (LOGIN_MAX_FAILURES,))
    conn.close()
    got = [client.post("/api/auth/login", json={"login_id": n, "password": GOOD_PW})
           for n in ("faillock", "sleepy", "chief")]
    assert [r.status_code for r in got] == [401, 401, 401]
    assert got[0].json() == got[1].json() == got[2].json() and got[0].json()["code"] == "LOGIN_FAILED"
    conn = connect(settings.db_path)
    oks = [r[0] for r in conn.execute(
        "SELECT json_extract(detail_json, '$.password_ok') FROM audit_logs WHERE action = 'auth.login_fail'")]
    conn.close()
    assert oks == [None, None, None]  # 어느 경우도 확인하지 않았다


def test_login_flood_is_refused_not_queued(owner, monkeypatch):
    """동시 로그인 상한을 넘으면 줄 세우지 않고 바로 503 — 실패 횟수 · 감사 기록도 남기지 않는다 (보안 점검 2차 F3)"""
    from app import auth_api
    from app.policy import LOGIN_PARALLEL_MAX
    client, _, settings = owner
    held = 0
    while auth_api._login_gate.acquire(blocking=False):  # 다른 로그인들이 자리를 모두 차지한 상태
        held += 1
    try:
        assert held == LOGIN_PARALLEL_MAX
        r = client.post("/api/auth/login", json={"login_id": "chief", "password": "Wrong123!x"})
        assert r.status_code == 503 and r.json()["code"] == "SERVER_BUSY"
    finally:
        for _ in range(held):
            auth_api._login_gate.release()
    conn = connect(settings.db_path)
    assert conn.execute("SELECT failed_login_count FROM users WHERE login_id = 'chief'").fetchone()[0] == 0
    conn.close()
    assert client.post("/api/auth/login", json={"login_id": "chief", "password": GOOD_PW}).status_code == 200


def test_login_limits_are_per_id_and_password_key_is_unlimited(owner):
    """같은 주소에서 한 아이디를 쏟아부어도 다른 아이디의 로그인과 봉투 키 받기는 막히지 않는다 (보안 점검 2차 F12)"""
    from app.policy import LOGIN_ID_IP_REQUESTS
    client, _, settings = owner
    codes = [client.post("/api/auth/login", json={"login_id": "nobody", "password": "Wrong123!x"}).status_code
             for _ in range(LOGIN_ID_IP_REQUESTS + 1)]
    assert codes[-1] == 429 and set(codes[:-1]) == {401}
    # 같은 주소의 다른 아이디는 그대로
    assert client.post("/api/auth/login", json={"login_id": "chief", "password": GOOD_PW}).status_code == 200
    # 봉투 키는 상한이 없다 — 같은 주소에서 누가 많이 받아 가도 다른 사람이 받는다
    client.cookies.clear()
    assert {client.get("/api/auth/password-key").status_code for _ in range(200)} == {200}


def test_unauthenticated_failures_are_merged_in_audit(owner):
    """없는 아이디로 쏟아부어도 감사 로그는 주소 · 까닭마다 정해진 시간에 한 줄 — 건너뛴 수는 다음 줄에 (보안 점검 2차 F18)"""
    from app import auth_api
    client, _, settings = owner
    for i in range(5):
        assert client.post("/api/auth/login", json={"login_id": f"ghost{i}", "password": "Wrong123!x"}).status_code == 401
    conn = connect(settings.db_path)
    rows = conn.execute("SELECT detail_json FROM audit_logs WHERE action = 'auth.login_fail'").fetchall()
    conn.close()
    assert len(rows) == 1
    log_ = client.app.state.login_fail_log
    for slot in log_._seen.values():
        slot[0] -= auth_api.LOGIN_FAIL_LOG_SECONDS + 1  # 시간이 지났다
    client.post("/api/auth/login", json={"login_id": "ghost9", "password": "Wrong123!x"})
    conn = connect(settings.db_path)
    last = conn.execute("SELECT detail_json FROM audit_logs WHERE action = 'auth.login_fail' ORDER BY id DESC").fetchone()[0]
    conn.close()
    assert '"merged": 4' in last


def test_failed_login_answers_no_earlier_than_the_floor(env, monkeypatch):
    """없는 아이디 · 틀린 비밀번호 모두 하한 시간보다 일찍 답하지 않는다 — 응답 시간으로 아이디가 있는지 알 수 없게 (6차 F37)"""
    import time
    from app import auth_api
    from tests.helpers import setup_with_member
    monkeypatch.setattr(auth_api, "LOGIN_FAIL_MIN_SECONDS", 0.3)
    client, _, _ = setup_with_member(env)
    client.post("/api/auth/logout")
    for login_id in ("kim", "nobody"):
        t = time.monotonic()
        r = client.post("/api/auth/login", json={"login_id": login_id, "password": "Wrong123!"})
        assert r.json()["code"] == "LOGIN_FAILED" and time.monotonic() - t >= 0.3


def _reset_during(monkeypatch, settings, name):
    """auth_api.<name> 이 불린 순간 다른 곳에서 관리자가 kim 의 비밀번호를 초기화한 상황을 만든다"""
    from app import auth_api
    from app.db import connect
    real = getattr(auth_api, name)

    def wrapped(*a, **k):
        r = real(*a, **k)
        c = connect(settings.db_path)
        c.execute("UPDATE users SET password_hash = 'reset-by-admin', must_change_password = 1 WHERE login_id = 'kim'")
        c.execute("DELETE FROM sessions")
        c.close()
        return r
    monkeypatch.setattr(auth_api, name, wrapped)


def test_admin_reset_wins_over_running_login_and_change(env, monkeypatch):
    """확인하는 사이 관리자가 초기화하면 옛 비밀번호로 들어오거나 새 비밀번호로 덮지 못한다 (2026-12-28)"""
    from app.db import connect
    from tests.helpers import login, setup_with_member
    client, _, settings = setup_with_member(env)
    login(client, "kim")
    with monkeypatch.context() as m:
        _reset_during(m, settings, "_check_password")
        r = client.post("/api/auth/password", json={"current_password": GOOD_PW, "new_password": "Newpass1!"})
        assert r.status_code == 409 and r.json()["code"] == "PASSWORD_CHANGED"
    c = connect(settings.db_path)
    assert c.execute("SELECT password_hash FROM users WHERE login_id = 'kim'").fetchone()[0] == "reset-by-admin"
    from app.passwords import hasher
    c.execute("UPDATE users SET password_hash = ?, must_change_password = 0 WHERE login_id = 'kim'", (hasher.hash(GOOD_PW),))
    with monkeypatch.context() as m:
        _reset_during(m, settings, "_verify")
        client.cookies.clear()
        assert client.post("/api/auth/login", json={"login_id": "kim", "password": GOOD_PW}).status_code == 401
    assert c.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
    c.close()
