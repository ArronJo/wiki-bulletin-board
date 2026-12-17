"""회원가입 요청 · 승인 (FR-87)."""
from __future__ import annotations

from app.db import connect
from app.policy import SIGNUP_IP_REQUESTS, SIGNUP_PENDING_EXPIRE, SIGNUP_PENDING_PER_SOURCE
from tests.conftest import do_setup
from tests.helpers import add_user, login

REQ = {"login_id": "newbie", "display_name": "신입", "department": "IT 기획팀", "email": "newbie@example.co.kr", "reason": "업무 문서 열람"}


def _setup(env, on=True):
    client, clock, console, settings = env
    do_setup(client, console)
    if on:
        assert client.put("/api/admin/settings/signup_request", json={"value": "on"}).status_code == 200
    client.cookies.clear()
    return client, settings


def test_off_by_default(env):
    client, settings = _setup(env, on=False)
    assert client.get("/api/signup/status").json() == {"enabled": False}
    r = client.post("/api/signup", json=REQ)
    assert r.status_code == 403 and r.json()["code"] == "SIGNUP_OFF"


def test_only_primary_owner_turns_it_on(env):
    client, clock, console, settings = env
    do_setup(client, console)
    add_user(settings, "boss", role="owner")
    login(client, "boss")
    r = client.put("/api/admin/settings/signup_request", json={"value": "on"})
    assert r.status_code == 403 and r.json()["code"] == "PRIMARY_OWNER_ONLY"


def test_request_approve_issues_temp_password_and_purges_pii(env):
    client, settings = _setup(env)
    assert client.get("/api/signup/status").json() == {"enabled": True}
    assert client.post("/api/signup", json=REQ).json() == {"ok": True}
    login(client, "chief")
    reqs = client.get("/api/admin/signup-requests").json()["requests"]
    assert len(reqs) == 1 and reqs[0]["email"] == REQ["email"] and reqs[0]["login_id_taken"] is False
    assert client.get("/api/admin/signup-requests/count").json() == {"pending": 1}
    r = client.post(f"/api/admin/signup-requests/{reqs[0]['id']}/approve")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    out = r.json()
    assert out["email"] == REQ["email"] and out["temp_password"]
    users = {u["login_id"]: u for u in client.get("/api/admin/users").json()}
    assert users["newbie"]["role"] == "member" and users["newbie"]["status"] == "temp_password"
    with connect(settings.db_path) as conn:
        row = conn.execute("SELECT status, email, reason, user_id FROM signup_requests").fetchone()
        assert row["status"] == "approved" and row["email"] is None and row["reason"] is None and row["user_id"] == out["id"]
        details = [r[0] for r in conn.execute("SELECT detail_json FROM audit_logs WHERE action LIKE 'signup.%'")]
    assert details and not any(REQ["email"] in (d or "") for d in details)  # 이메일은 감사 로그에 남지 않는다
    client.cookies.clear()
    login(client, "newbie", out["temp_password"])  # 임시 비밀번호로 로그인된다 (첫 로그인에서 바꾼다)


def test_taken_login_id_is_accepted_then_blocked_at_approval(env):
    client, settings = _setup(env)
    r = client.post("/api/signup", json=REQ | {"login_id": "chief"})
    assert r.json() == {"ok": True}  # 아이디가 있는지 응답으로 알 수 없다
    login(client, "chief")
    req = client.get("/api/admin/signup-requests").json()["requests"][0]
    assert req["login_id_taken"] is True
    r = client.post(f"/api/admin/signup-requests/{req['id']}/approve")
    assert r.status_code == 409 and r.json()["code"] == "LOGIN_ID_TAKEN"
    r = client.post(f"/api/admin/signup-requests/{req['id']}/reject")
    assert r.status_code == 400 and r.json()["code"] == "INVALID_REJECT_REASON"  # 거절 사유는 필수 (2026-12-04)
    assert client.post(f"/api/admin/signup-requests/{req['id']}/reject", json={"reason": "  "}).status_code == 400
    assert client.post(f"/api/admin/signup-requests/{req['id']}/reject", json={"reason": "이미 쓰인 아이디"}).status_code == 200
    assert client.get("/api/admin/signup-requests").json()["requests"] == []
    assert client.post(f"/api/admin/signup-requests/{req['id']}/reject", json={"reason": "다시"}).json()["code"] == "SIGNUP_DONE"
    conn = connect(settings.db_path)
    row = conn.execute("SELECT status, reason, reject_reason FROM signup_requests WHERE id = ?", (req["id"],)).fetchone()
    assert (row["status"], row["reason"], row["reject_reason"]) == ("rejected", None, "이미 쓰인 아이디")
    assert '"reason": "이미 쓰인 아이디"' in conn.execute("SELECT detail_json FROM audit_logs WHERE action = 'signup.reject'").fetchone()[0]
    conn.close()


def test_owner_cannot_approve(env):
    client, clock, console, settings = env
    do_setup(client, console)
    client.put("/api/admin/settings/signup_request", json={"value": "on"})
    add_user(settings, "boss", role="owner")
    client.cookies.clear()
    client.post("/api/signup", json=REQ)
    login(client, "boss")
    assert client.get("/api/admin/signup-requests").status_code == 403
    assert client.post("/api/admin/signup-requests/1/approve").status_code == 403


def test_validation_and_throttle(env):
    client, settings = _setup(env)
    assert client.post("/api/signup", json=REQ | {"email": "not-an-email"}).json()["code"] == "INVALID_EMAIL"
    assert client.post("/api/signup", json=REQ | {"login_id": "admin"}).json()["code"] == "RESERVED_LOGIN_ID"
    assert client.post("/api/signup", json=REQ | {"department": " "}).json()["code"] == "INVALID_DEPARTMENT"
    client.app.state.signup_throttle._seen.clear()  # 틀린 요청도 시간당 상한에 들어간다 (F1) — 아래는 대기 상한만 본다
    # 한 주소의 처리 대기는 SIGNUP_PENDING_PER_SOURCE 건까지 (F30) — 시간당 상한(SIGNUP_IP_REQUESTS)보다 먼저 걸린다
    for i in range(min(SIGNUP_IP_REQUESTS, SIGNUP_PENDING_PER_SOURCE)):
        assert client.post("/api/signup", json=REQ | {"login_id": f"kim{i}"}).status_code == 200
    r = client.post("/api/signup", json=REQ | {"login_id": "kim99"})
    assert r.status_code == 429 and r.json()["code"] == "SIGNUP_TOO_MANY"


def test_request_reason_is_required(env):
    client, settings = _setup(env)
    for bad in (REQ | {"reason": ""}, REQ | {"reason": "   "}, REQ | {"reason": "x" * 501}):
        r = client.post("/api/signup", json=bad)
        assert r.status_code == 400 and r.json()["code"] == "INVALID_REASON"


def test_pending_cap_survives_restart_and_stale_requests_expire(env):
    """주소당 대기 상한은 DB 로 세어 재기동해도 남고, 오래 처리되지 않은 요청은 자동으로 닫힌다 (F30)"""
    client, clock, console, settings = env
    client, settings = _setup(env)
    for i in range(SIGNUP_PENDING_PER_SOURCE):
        assert client.post("/api/signup", json=REQ | {"login_id": f"lee{i}"}).status_code == 200
    client.app.state.signup_throttle._seen.clear()  # 재기동 — 메모리 상한이 사라진다
    assert client.post("/api/signup", json=REQ | {"login_id": "lee9"}).json()["code"] == "SIGNUP_TOO_MANY"
    clock.advance(days=SIGNUP_PENDING_EXPIRE.days + 1)
    client.app.state.signup_throttle._seen.clear()
    assert client.post("/api/signup", json=REQ | {"login_id": "lee9"}).status_code == 200  # 오래된 것은 만료되어 자리가 났다
    conn = connect(settings.db_path)
    rows = conn.execute("SELECT status, reject_reason, email, source_hash FROM signup_requests WHERE login_id LIKE 'lee_' ORDER BY id").fetchall()
    n = conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'signup.expire'").fetchone()[0]
    conn.close()
    assert [r[0] for r in rows] == ["rejected"] * SIGNUP_PENDING_PER_SOURCE + ["pending"]
    assert rows[0][2] is None and rows[0][3] is None and n == SIGNUP_PENDING_PER_SOURCE  # 처리하면 개인정보 · 주소 해시를 지운다


def test_pending_cap_counts_per_network(env, monkeypatch):
    """대기 상한은 주소가 아니라 대역(IPv4 /24 · IPv6 /64)으로 센다 — 이웃 주소를 바꿔 가며 대기열을 채우지 못한다 (보안 점검 2차 F13)"""
    from app import signup_api
    client, settings = _setup(env)
    addrs = iter([f"203.0.113.{i}" for i in range(1, 50)])
    monkeypatch.setattr(signup_api, "client_ip", lambda request: next(addrs))
    for i in range(SIGNUP_PENDING_PER_SOURCE):
        assert client.post("/api/signup", json=REQ | {"login_id": f"park{i}"}).status_code == 200
    assert client.post("/api/signup", json=REQ | {"login_id": "park9"}).json()["code"] == "SIGNUP_TOO_MANY"
    assert signup_api.source_network("2001:db8::1") == signup_api.source_network("2001:db8::ffff") == "2001:db8::/64"
    assert signup_api.source_network("::ffff:10.0.0.7") == "10.0.0.0/24"


def test_junk_envelopes_hit_the_limit_before_opening(env):
    """시간당 상한을 봉투보다 먼저 본다 — 쓰레기 봉투를 쏟아부어도 쓴 challenge 표에 남는 것은 상한만큼 (보안 점검 F1)"""
    from tests.pwenv import seal
    client, settings = _setup(env)
    used = client.app.state.password_transport._used
    before = len(used)  # 최초 설정 때 쓴 것
    codes = []
    for _ in range(SIGNUP_IP_REQUESTS + 20):
        e = seal(client, "signup", {"x": "y"})  # 서명된 challenge + 열리지만 필드가 틀린 봉투
        codes.append(client.post("/api/signup", json={"password_envelope": e}).json()["code"])
    assert codes[:SIGNUP_IP_REQUESTS] == ["PASSWORD_ENVELOPE_INVALID"] * SIGNUP_IP_REQUESTS
    assert set(codes[SIGNUP_IP_REQUESTS:]) == {"SIGNUP_TOO_MANY"}
    assert len(used) - before == SIGNUP_IP_REQUESTS
