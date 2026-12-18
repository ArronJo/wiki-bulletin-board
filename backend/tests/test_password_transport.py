"""비밀번호 전송 봉투 (FR-134, D-53) — 평문 거부 · 재전송 · 용도 · 변조 · 만료."""

from __future__ import annotations

import base64

import pytest

from app import password_transport
from app.errors import ApiError
from tests.conftest import GOOD_PW
from tests.helpers import setup_with_member
from tests.pwenv import seal


def _login(client, env, **kw):
    return client.post("/api/auth/login", json={"password_envelope": env}, raw=True, **kw)


def test_plaintext_password_is_rejected(env):
    client, _, _ = setup_with_member(env)
    client.post("/api/auth/logout")
    r = client.post("/api/auth/login", json={"login_id": "kim", "password": GOOD_PW}, raw=True)
    # 평문 필드는 받지 않는다 — 봉투가 없으면 요청 형식 오류
    assert r.status_code == 400 and r.json() == {"code": "INVALID_INPUT", "message": "입력값이 올바르지 않습니다.",
                                                 "fields": ["password_envelope"]}
    client.post("/api/auth/login", json={"login_id": "kim", "password": GOOD_PW})  # 봉투로 로그인
    r = client.post("/api/auth/password", json={"current_password": GOOD_PW, "new_password": "Xyz12345!"}, raw=True)
    assert r.status_code == 400 and r.json()["code"] == "INVALID_INPUT"


def test_envelope_logs_in_once_and_replay_fails(env):
    client, _, _ = setup_with_member(env)
    client.post("/api/auth/logout")
    e = seal(client, "login", {"login_id": "kim", "password": GOOD_PW})
    assert _login(client, e).status_code == 200
    client.post("/api/auth/logout")
    r = _login(client, e)  # 가로챈 봉투를 다시 보낸다
    assert r.status_code == 400 and r.json()["code"] == "PASSWORD_KEY_EXPIRED"


def test_failed_login_envelopes_do_not_fill_the_used_table(env):
    """로그인 challenge 는 비밀번호가 맞았을 때만 표에 남는다 — 주소가 많은 공격자도 쓰레기 봉투 · 틀린 비밀번호로
    표를 채워 모두의 로그인을 503 으로 만들 수 없다 (보안 점검 F1 남은 부분)"""
    client, _, _ = setup_with_member(env)
    client.post("/api/auth/logout")
    used = client.app.state.password_transport._used
    before = len(used)
    junk = seal(client, "login", {"x": "y"})  # 열리지만 필드가 틀린 봉투
    assert _login(client, junk).json()["code"] == "PASSWORD_ENVELOPE_INVALID"
    wrong = seal(client, "login", {"login_id": "kim", "password": "Wrong123!"})
    assert _login(client, wrong).json()["code"] == "LOGIN_FAILED"
    # 거절한 봉투도 다시 쓰지 못한다 (6차 F19) — 거절 표는 로그인 표와 따로라 차도 로그인을 막지 않는다
    assert _login(client, wrong).json()["code"] == "PASSWORD_KEY_EXPIRED"
    nobody = seal(client, "login", {"login_id": "nobody", "password": GOOD_PW})
    assert _login(client, nobody).json()["code"] == "LOGIN_FAILED"
    t = client.app.state.password_transport
    assert t._count["login"] == 0 and t._count["login_refused"] == 2
    assert _login(client, seal(client, "login", {"login_id": "kim", "password": GOOD_PW})).status_code == 200
    assert t._count["login"] == 1 and len(used) == before + 3


def test_refused_table_full_does_not_block_logins(env, monkeypatch):
    """거절 표가 차면 기억하지 않고 넘어간다 — 로그인은 막히지 않는다 (6차 F19 · 보안 점검 F1)"""
    from app import password_transport
    monkeypatch.setattr(password_transport, "PASSWORD_CHALLENGE_USED_MAX", 1)
    client, _, _ = setup_with_member(env)
    client.post("/api/auth/logout")
    for _ in range(3):
        assert _login(client, seal(client, "login", {"login_id": "kim", "password": "Wrong123!"})).json()["code"] == "LOGIN_FAILED"
    assert _login(client, seal(client, "login", {"login_id": "kim", "password": GOOD_PW})).status_code == 200


def test_purpose_is_bound(env):
    client, _, _ = setup_with_member(env)
    client.post("/api/auth/logout")
    k = client.get("/api/auth/password-key").json()
    # '비밀번호 변경' 용 키로 만든 봉투를 로그인에 쓴다
    e = seal(client, "change", {"password": GOOD_PW}, key=k)
    r = _login(client, e)
    assert r.status_code == 400 and r.json()["code"] == "PASSWORD_ENVELOPE_INVALID"
    # AAD 용도만 바꿔도 안 된다
    e = seal(client, "login", {"login_id": "kim", "password": GOOD_PW}, aad_purpose="change")
    assert _login(client, e).json()["code"] == "PASSWORD_ENVELOPE_INVALID"


def test_tampered_or_wrong_fields_rejected(env):
    client, _, _ = setup_with_member(env)
    client.post("/api/auth/logout")
    e = seal(client, "login", {"login_id": "kim", "password": GOOD_PW})
    ct = bytearray(base64.b64decode(e["ct"]))
    ct[0] ^= 1
    e["ct"] = base64.b64encode(bytes(ct)).decode()
    assert _login(client, e).json()["code"] == "PASSWORD_ENVELOPE_INVALID"
    e = seal(client, "login", {"login_id": "kim", "password": GOOD_PW, "extra": "x"})
    assert _login(client, e).json()["code"] == "PASSWORD_ENVELOPE_INVALID"
    e = seal(client, "login", {"login_id": "kim", "password": GOOD_PW})
    e["kem_ct"] = base64.b64encode(b"x" * 10).decode()
    assert _login(client, e).json()["code"] == "PASSWORD_ENVELOPE_INVALID"


def test_old_key_and_expired_challenge(env, monkeypatch):
    client, _, _ = setup_with_member(env)
    client.post("/api/auth/logout")
    e = seal(client, "login", {"login_id": "kim", "password": GOOD_PW})
    e["key_id"] = "0" * 16  # 서버를 다시 띄워 키가 바뀐 경우
    assert _login(client, e).json()["code"] == "PASSWORD_KEY_EXPIRED"

    monkeypatch.setattr(password_transport, "PASSWORD_CHALLENGE_TTL_SECONDS", -1)
    e = seal(client, "login", {"login_id": "kim", "password": GOOD_PW})
    assert _login(client, e).json()["code"] == "PASSWORD_KEY_EXPIRED"


def test_issuing_keys_remembers_nothing():
    """발급은 서버에 아무것도 남기지 않는다 — 로그인 전 누가 몇 번을 받아 가도 표가 차지 않는다 (보안 점검 2차 F12)"""
    t = password_transport.PasswordTransport()
    for _ in range(1000):
        t.issue()
    assert len(t._used) == 0


def test_forged_challenge_is_refused(env):
    """서버가 서명하지 않은 challenge 는 받지 않는다 — 다른 서버 · 다시 띄우기 전 것 · 지어낸 값"""
    client = env[0]
    e = seal(client, "login", {"login_id": "kim", "password": GOOD_PW})
    raw = bytearray(base64.b64decode(e["challenge"]))
    raw[15] ^= 1  # 만료 칸을 늘려 보기
    e["challenge"] = base64.b64encode(bytes(raw)).decode()
    assert _login(client, e).json()["code"] == "PASSWORD_KEY_EXPIRED"


def test_used_store_full_refuses_instead_of_forgetting(monkeypatch):
    """쓴 challenge 표가 차면 오래된 것을 버리지 않고 거절한다 — 버리면 그 challenge 를 다시 쓸 수 있다"""
    monkeypatch.setattr(password_transport, "PASSWORD_CHALLENGE_USED_MAX", 2)
    t = password_transport.PasswordTransport()
    raws = [base64.b64decode(t.issue()["challenge"]) for _ in range(3)]
    t._take(raws[0], "login")
    t._take(raws[1], "login")
    with pytest.raises(ApiError) as e:
        t._take(raws[2], "login")
    assert e.value.status == 503
    with pytest.raises(ApiError) as e:
        t._take(raws[0], "login")
    assert e.value.code == "PASSWORD_KEY_EXPIRED"


def test_used_store_counts_per_purpose(monkeypatch):
    """상한은 용도마다 — 회원가입 · 비밀번호 변경 · 재확인으로 표를 채워도 로그인은 된다 (보안 점검 F1).
    이미 쓴 challenge 는 다른 용도로도 다시 받지 않는다 (용도별로 표를 나누다 생기는 빈틈을 막는다)"""
    monkeypatch.setattr(password_transport, "PASSWORD_CHALLENGE_USED_MAX", 2)
    t = password_transport.PasswordTransport()
    raws = [base64.b64decode(t.issue()["challenge"]) for _ in range(6)]
    for i, p in enumerate(["signup", "signup", "change", "change"]):
        t._take(raws[i], p)
    with pytest.raises(ApiError) as e:
        t._take(raws[4], "signup")
    assert e.value.status == 503
    t._take(raws[5], "login")  # 로그인은 그대로
    for p in ("login", "reauth", "setup", "signup", "change"):
        with pytest.raises(ApiError) as e:
            t._take(raws[0], p)
        assert e.value.code == "PASSWORD_KEY_EXPIRED"


def test_expired_entries_free_their_purpose(monkeypatch):
    """만료된 기록을 버리면 그 용도의 개수도 준다 — 503 이 영영 이어지지 않는다"""
    monkeypatch.setattr(password_transport, "PASSWORD_CHALLENGE_USED_MAX", 1)
    t = password_transport.PasswordTransport()
    t._take(base64.b64decode(t.issue()["challenge"]), "signup")
    clock = [password_transport.time.monotonic()]
    monkeypatch.setattr(password_transport.time, "monotonic", lambda: clock[0])
    clock[0] += password_transport.PASSWORD_CHALLENGE_TTL_SECONDS + 1
    t._take(base64.b64decode(t.issue()["challenge"]), "signup")  # 앞의 것이 만료되어 자리가 났다 — 503 이 아니다
    assert t._count["signup"] == 1 and len(t._used) == 1


def test_key_endpoint_shape(env):
    client = env[0]
    k = client.get("/api/auth/password-key").json()
    assert k["alg"] == "ML-KEM-1024+HKDF-SHA384+AES-256-GCM" and k["v"] == 3
    assert len(base64.b64decode(k["public_key"])) == 1568 and len(base64.b64decode(k["challenge"])) == 32


# ---------- 짝 없는 서로게이트 (보안 점검 F2) ----------
# JSON "\ud800" 은 파이썬 str 로 열리지만 UTF-8 로 바꿀 수 없다. 예전에는 해시에서 예외가 나
# 실패 횟수만 오르고 감사 기록 · 잠금 없이 500 이 났다.

LONE = "Abcdef1!\ud800"


def _kim(settings):
    from app.db import connect
    conn = connect(settings.db_path)
    row = conn.execute("SELECT failed_login_count, locked_at FROM users WHERE login_id = 'kim'").fetchone()
    fails = conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'auth.login_fail'"
                         " AND actor_login_id = 'kim' AND detail_json LIKE '%bad_password%'").fetchone()[0]
    locks = conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'auth.lock'").fetchone()[0]
    conn.close()
    return row, fails, locks


def test_lone_surrogate_envelope_is_rejected_before_counting(env):
    client, _, settings = setup_with_member(env)
    client.post("/api/auth/logout")
    for _ in range(6):
        r = _login(client, seal(client, "login", {"login_id": "kim", "password": LONE}))
        assert r.status_code == 400 and r.json()["code"] == "PASSWORD_ENVELOPE_INVALID"
    row, _, _ = _kim(settings)
    assert row["failed_login_count"] == 0 and row["locked_at"] is None  # 봉투에서 거절 — 횟수를 올리지 않는다
    assert _login(client, seal(client, "login", {"login_id": "kim", "password": GOOD_PW})).status_code == 200

    # 비밀번호 변경 봉투도 같다 (현재 · 새 비밀번호 어느 쪽이든)
    for fields in ({"current_password": LONE, "new_password": "Newpass2@"},
                   {"current_password": GOOD_PW, "new_password": LONE}):
        r = client.post("/api/auth/password", json={"password_envelope": seal(client, "change", fields)}, raw=True)
        assert r.status_code == 400 and r.json()["code"] == "PASSWORD_ENVELOPE_INVALID"


def test_verify_exception_still_records_failure_and_locks(env, monkeypatch):
    """봉투 검사를 지나 확인 단계에서 예외가 나도 실패를 기록하고 잠근다 (500 이 아니다)."""
    from app.passwords import hasher
    from app.policy import LOGIN_MAX_FAILURES

    client, _, settings = setup_with_member(env)
    client.post("/api/auth/logout")

    def boom(*a, **kw):
        raise UnicodeEncodeError("utf-8", "x", 0, 1, "surrogates not allowed")

    monkeypatch.setattr(hasher, "verify", boom)
    monkeypatch.setattr(hasher, "dummy_verify", boom)
    codes = [client.post("/api/auth/login", json={"login_id": "kim", "password": "Wrong123!"}).status_code
             for _ in range(LOGIN_MAX_FAILURES + 1)]
    assert codes == [401] * (LOGIN_MAX_FAILURES + 1)  # 틀린 비밀번호는 잠긴 뒤에도 '틀림' (보안 점검 F5)
    row, fails, locks = _kim(settings)
    assert row["failed_login_count"] == LOGIN_MAX_FAILURES and row["locked_at"] is not None
    assert fails == LOGIN_MAX_FAILURES and locks == 1
    # 없는 아이디(시간 맞추기에서 예외)도 500 이 아니라 보통 실패
    assert client.post("/api/auth/login", json={"login_id": "nobody", "password": "Wrong123!"}).status_code == 401


def test_confirm_password_exception_counts_toward_lock(env, monkeypatch):
    from app.passwords import hasher

    client, _, settings = setup_with_member(env)
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json={"login_id": "kim", "password": GOOD_PW}).status_code == 200

    def boom(*a, **kw):
        raise UnicodeEncodeError("utf-8", "x", 0, 1, "surrogates not allowed")

    monkeypatch.setattr(hasher, "verify", boom)
    codes = [client.post("/api/auth/password", json={"current_password": "Wrong123!", "new_password": "Newpass2@"}).status_code
             for _ in range(5)]
    assert codes == [400, 400, 400, 400, 423]
    row, _, locks = _kim(settings)
    assert row["locked_at"] is not None and locks == 1


def test_hasher_and_rule_handle_lone_surrogate(env):
    from app.passwords import check_password_rule, hasher

    stored = hasher.hash(GOOD_PW)
    assert hasher.verify(stored, LONE) is False  # 예외 없이 '틀림'
    assert hasher.verify(stored, GOOD_PW) is True
    hasher.dummy_verify(LONE)  # 예외 없이 끝난다
    assert check_password_rule(LONE) == ["ENCODING"]
    assert check_password_rule(LONE, breach_check=True) == ["ENCODING"]  # 규칙 위반이면 외부 조회를 하지 않는다
    import pytest
    with pytest.raises(ValueError):
        hasher.hash(LONE)


def test_algorithm_swap_issues_new_version_and_still_opens_old(monkeypatch):
    """알고리즘 교체 — 4판을 더하고 VERSION 을 올리면 키는 4판으로 내주고, 3판 봉투도 계속 연다 (2026-12-09)"""
    import json
    import os

    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    class TestSuite(password_transport._MlKem1024Suite):  # 시험용 4판 — 실제 교체 때는 새 알고리즘 구현이 이 자리에 온다
        alg = "TEST-ML-KEM-1024+HKDF-SHA384+AES-256-GCM"
        label = "wiki-pwenv-test-v4"

    monkeypatch.setitem(password_transport.SUITES, 4, TestSuite())
    monkeypatch.setattr(password_transport, "VERSION", 4)
    t = password_transport.PasswordTransport()

    def envelope(v: int, label: str, k: dict, public: bytes) -> password_transport.Envelope:
        from cryptography.hazmat.primitives.asymmetric import mlkem
        shared, kem_ct = mlkem.MLKEM1024PublicKey.from_public_bytes(public).encapsulate()
        salt = base64.b64decode(k["challenge"])
        key = HKDF(algorithm=hashes.SHA384(), length=32, salt=salt, info=f"{label}|login".encode()).derive(shared)
        iv = os.urandom(12)
        ct = AESGCM(key).encrypt(iv, json.dumps({"login_id": "kim", "password": GOOD_PW}).encode(), f"{label}|{k['key_id']}|login".encode())
        b = lambda x: base64.b64encode(x).decode()  # noqa: E731
        return password_transport.Envelope(v=v, key_id=k["key_id"], challenge=k["challenge"], kem_ct=b(kem_ct), iv=b(iv), ct=b(ct))

    k = t.issue()
    assert k["v"] == 4 and k["alg"] == TestSuite.alg
    assert t.open(envelope(4, TestSuite.label, k, base64.b64decode(k["public_key"])), "login") == {"login_id": "kim", "password": GOOD_PW}
    # 배포 전에 열어 둔 옛 화면(3판만 안다)이 "3" 을 알려 오면 3판 키를 주고, 그 봉투도 연다
    k = t.issue([3])
    assert k["v"] == 3 and k["alg"] == "ML-KEM-1024+HKDF-SHA384+AES-256-GCM"
    assert t.open(envelope(3, "wiki-pwenv-v3", k, base64.b64decode(k["public_key"])), "login") == {"login_id": "kim", "password": GOOD_PW}
    assert t.issue([3, 4])["v"] == 4 and t.issue([9])["v"] == 4  # 둘 다 알면 높은 판, 겹치는 판이 없으면 지금 판


def test_removed_v1_is_not_offered_or_opened():
    """1판(ML-KEM-768) · 2판(HKDF-SHA256)은 지웠다 (2026-12-17) — 옛 화면이 옛 판만 알려 와도 3판 키를 주고, 옛 판 봉투는 받지 않는다"""
    t = password_transport.PasswordTransport()
    k = t.issue([1, 2])
    assert k["v"] == 3 and len(base64.b64decode(k["public_key"])) == 1568
    for old in (1, 2):
        env = password_transport.Envelope(v=old, key_id=k["key_id"], challenge=k["challenge"], kem_ct="", iv="", ct="")
        with pytest.raises(ApiError) as e:
            t.open(env, "login")
        assert e.value.code == "PASSWORD_ENVELOPE_INVALID"


def test_personal_fields_travel_only_in_envelope(env):
    """로그인 · 회원가입은 아이디 · 이름 · 소속 · 이메일 · 사유도 봉투로만 받는다 (2026-12-16) — 평문 본문 · 봉투 밖 필드는 거절"""
    client, _, _ = setup_with_member(env)
    client.put("/api/admin/settings/signup_request", json={"value": "on"})
    client.post("/api/auth/logout")
    # 봉투에 비밀번호만 넣은 예전 형식 (아이디는 평문) — 봉투의 필드가 맞지 않아 거절
    old = seal(client, "login", {"password": GOOD_PW})
    assert client.post("/api/auth/login", json={"login_id": "kim", "password_envelope": old}, raw=True).status_code == 400
    req = {"login_id": "newbie", "display_name": "새사람", "department": "기획", "email": "n@example.com", "reason": "업무"}
    assert client.post("/api/signup", json=req, raw=True).status_code == 400  # 평문
    assert client.post("/api/signup", json=req).status_code == 200            # 봉투
