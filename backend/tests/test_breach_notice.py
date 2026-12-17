"""개인정보 유출 안내 게시 (breach_notice_api.py)."""
from __future__ import annotations

import json

from app import audit
from app.db import connect
from app.policy import (BREACH_NOTICE_FIELD_MAX, BREACH_NOTICE_MIN_DAYS, BREACH_NOTICE_PUBLIC_BLOCK,
                        BREACH_NOTICE_PUBLIC_REQUESTS, BREACH_NOTICE_TITLE_MAX, BREACH_SUBJECT_UPLOAD_MAX)
from tests.conftest import do_setup
from tests.helpers import add_user, login

FULL = {
    "kind": "breach", "title": "개인정보 유출 안내",
    "items": "이름, 사내 이메일", "occurred": "2026-11-10 03:00 무렵, 외부에서 권한 없이 접속",
    "protect": "비밀번호를 바꾸고 같은 비밀번호를 쓰는 다른 서비스도 바꾸세요", "response": "접속 경로를 막고 전원 비밀번호를 초기화했습니다",
    "contact": "정보보호팀 02-000-0000", "rights": "손해배상 청구 · 분쟁조정 신청 방법",
}


def _setup(env):
    client, clock, console, settings = env
    do_setup(client, console)
    return client, clock, settings


def _audit(settings, action):
    conn = connect(settings.db_path)
    rows = [json.loads(r[0]) for r in conn.execute("SELECT detail_json FROM audit_logs WHERE action = ? ORDER BY id", (action,))]
    conn.close()
    return rows


def test_draft_is_hidden_and_published_is_shown_without_login(env):
    client, clock, settings = _setup(env)
    nid = client.post("/api/admin/breach-notices", json=FULL).json()["id"]
    assert client.get("/api/breach-notices").json() == {"notices": []}  # 초안은 나가지 않는다
    clock.advance(hours=1)
    login(client, "chief")  # 시계를 돌리면 미사용 로그아웃이 된다
    assert client.post(f"/api/admin/breach-notices/{nid}/publish").json() == {"ok": True}
    client.cookies.clear()  # 로그인하지 않은 사람
    r = client.get("/api/breach-notices")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    (n,) = r.json()["notices"]
    assert n == {"id": nid, **FULL, "extra": "", "published_at": "2026-11-12T01:00:00Z", "updated_at": "2026-11-12T01:00:00Z",
                 "has_lookup": False}
    assert _audit(settings, "breach_notice.publish") == [{"kind": "breach", "title": FULL["title"]}]


def test_publish_needs_required_fields_by_kind(env):
    client, _, _ = _setup(env)
    nid = client.post("/api/admin/breach-notices", json={"title": "먼저 알립니다"}).json()["id"]  # 초안은 제목만으로 저장
    r = client.post(f"/api/admin/breach-notices/{nid}/publish")
    assert r.status_code == 400 and r.json()["code"] == "BREACH_NOTICE_INCOMPLETE"
    assert r.json()["missing"] == ["items", "occurred", "protect", "response", "contact", "rights"]
    # 유출 가능성 통지에는 6호(권리 안내)가 필수가 아니다
    body = {**FULL, "kind": "possible", "rights": ""}
    assert client.put(f"/api/admin/breach-notices/{nid}", json=body).status_code == 200
    assert client.post(f"/api/admin/breach-notices/{nid}/publish").status_code == 200
    # 게시 중에는 필수 칸을 비울 수 없다
    r = client.put(f"/api/admin/breach-notices/{nid}", json={**body, "contact": " "})
    assert r.status_code == 400 and r.json()["missing"] == ["contact"]
    # 종류를 유출로 바꾸면 6호가 다시 필수다
    r = client.put(f"/api/admin/breach-notices/{nid}", json={**body, "kind": "breach"})
    assert r.status_code == 400 and r.json()["missing"] == ["rights"]


def test_edit_while_published_updates_public_view_and_audit(env):
    client, clock, settings = _setup(env)
    nid = client.post("/api/admin/breach-notices", json=FULL).json()["id"]
    client.post(f"/api/admin/breach-notices/{nid}/publish")
    clock.advance(days=2)
    login(client, "chief")  # 시계를 돌리면 미사용 로그아웃이 된다
    more = {**FULL, "items": "이름, 사내 이메일, 소속", "extra": "첫 줄\r\n둘째 줄  "}
    assert client.put(f"/api/admin/breach-notices/{nid}", json=more).status_code == 200
    (n,) = client.get("/api/breach-notices").json()["notices"]
    assert n["items"] == "이름, 사내 이메일, 소속" and n["extra"] == "첫 줄\n둘째 줄"
    assert n["published_at"] == "2026-11-12T00:00:00Z" and n["updated_at"] == "2026-11-14T00:00:00Z"
    assert _audit(settings, "breach_notice.update") == [
        {"changed": ["items", "extra"], "kind": "breach", "status": "published", "title": FULL["title"]}]
    # 바뀐 것이 없으면 기록도 시각도 그대로
    clock.advance(days=1)
    login(client, "chief")  # 시계를 돌리면 미사용 로그아웃이 된다
    assert client.put(f"/api/admin/breach-notices/{nid}", json=more).status_code == 200
    assert client.get("/api/breach-notices").json()["notices"][0]["updated_at"] == "2026-11-14T00:00:00Z"
    assert len(_audit(settings, "breach_notice.update")) == 1


def test_close_before_min_days_needs_confirmation(env):
    client, clock, settings = _setup(env)
    nid = client.post("/api/admin/breach-notices", json=FULL).json()["id"]
    client.post(f"/api/admin/breach-notices/{nid}/publish")
    clock.advance(days=BREACH_NOTICE_MIN_DAYS - 1)
    login(client, "chief")  # 시계를 돌리면 미사용 로그아웃이 된다
    r = client.post(f"/api/admin/breach-notices/{nid}/close")
    assert r.status_code == 409 and r.json()["code"] == "BREACH_NOTICE_TOO_EARLY"
    assert r.json()["days_posted"] == BREACH_NOTICE_MIN_DAYS - 1 and r.json()["min_days"] == BREACH_NOTICE_MIN_DAYS
    assert len(client.get("/api/breach-notices").json()["notices"]) == 1  # 아직 게시 중
    assert client.post(f"/api/admin/breach-notices/{nid}/close", json={"early": True}).status_code == 200
    assert client.get("/api/breach-notices").json() == {"notices": []}
    assert _audit(settings, "breach_notice.close") == [{"days_posted": BREACH_NOTICE_MIN_DAYS - 1, "early": True, "title": FULL["title"]}]
    # 끝낸 안내는 기록으로 남고, 고치거나 지우거나 다시 게시할 수 없다
    (row,) = client.get("/api/admin/breach-notices").json()["notices"]
    assert row["status"] == "closed" and row["days_posted"] == BREACH_NOTICE_MIN_DAYS - 1 and row["created_by"] == "chief"
    assert client.put(f"/api/admin/breach-notices/{nid}", json=FULL).json()["code"] == "BREACH_NOTICE_CLOSED"
    assert client.delete(f"/api/admin/breach-notices/{nid}").json()["code"] == "BREACH_NOTICE_NOT_DRAFT"
    assert client.post(f"/api/admin/breach-notices/{nid}/publish").json()["code"] == "BREACH_NOTICE_NOT_DRAFT"


def test_close_after_min_days_needs_no_confirmation(env):
    client, clock, settings = _setup(env)
    nid = client.post("/api/admin/breach-notices", json=FULL).json()["id"]
    client.post(f"/api/admin/breach-notices/{nid}/publish")
    clock.advance(days=BREACH_NOTICE_MIN_DAYS)
    login(client, "chief")  # 시계를 돌리면 미사용 로그아웃이 된다
    assert client.post(f"/api/admin/breach-notices/{nid}/close").status_code == 200
    assert _audit(settings, "breach_notice.close")[0]["early"] is False


def test_only_draft_can_be_deleted_and_id_is_not_reused(env):
    client, _, settings = _setup(env)
    a = client.post("/api/admin/breach-notices", json=FULL).json()["id"]
    assert client.delete(f"/api/admin/breach-notices/{a}").json() == {"ok": True}
    assert client.delete(f"/api/admin/breach-notices/{a}").status_code == 404
    b = client.post("/api/admin/breach-notices", json=FULL).json()["id"]
    assert b > a
    client.post(f"/api/admin/breach-notices/{b}/publish")
    assert client.delete(f"/api/admin/breach-notices/{b}").status_code == 409
    assert [d["title"] for d in _audit(settings, "breach_notice.delete")] == [FULL["title"]]


def test_input_limits(env):
    client, _, _ = _setup(env)
    r = client.post("/api/admin/breach-notices", json={**FULL, "title": "  "})
    assert r.status_code == 400 and r.json()["code"] == "INVALID_TITLE"
    r = client.post("/api/admin/breach-notices", json={**FULL, "title": "가" * (BREACH_NOTICE_TITLE_MAX + 1)})
    assert r.status_code == 400 and r.json()["code"] == "INVALID_TITLE"
    r = client.post("/api/admin/breach-notices", json={**FULL, "response": "가" * (BREACH_NOTICE_FIELD_MAX + 1)})
    assert r.status_code == 400 and r.json()["code"] == "BREACH_NOTICE_TOO_LONG" and r.json()["field"] == "response"
    assert client.post("/api/admin/breach-notices", json={**FULL, "kind": "other"}).status_code == 400
    assert client.post("/api/admin/breach-notices", json={**FULL, "title": "줄\n바꿈  제목"}).status_code == 200
    assert client.get("/api/admin/breach-notices").json()["notices"][0]["title"] == "줄 바꿈 제목"


def test_owner_reads_member_cannot_and_only_primary_owner_writes(env):
    client, _, settings = _setup(env)
    nid = client.post("/api/admin/breach-notices", json=FULL).json()["id"]
    add_user(settings, "boss", role="owner")
    add_user(settings, "kim")
    login(client, "boss")
    data = client.get("/api/admin/breach-notices").json()
    assert data["can_edit"] is False and data["min_days"] == BREACH_NOTICE_MIN_DAYS and len(data["notices"]) == 1
    for method, path in [("POST", "/api/admin/breach-notices"), ("PUT", f"/api/admin/breach-notices/{nid}"),
                         ("POST", f"/api/admin/breach-notices/{nid}/publish"), ("POST", f"/api/admin/breach-notices/{nid}/close"),
                         ("DELETE", f"/api/admin/breach-notices/{nid}")]:
        r = client.request(method, path, json=FULL)
        assert r.status_code == 403 and r.json()["code"] == "PRIMARY_OWNER_ONLY", (method, path)
    login(client, "kim")
    assert client.get("/api/admin/breach-notices").status_code == 403
    assert client.get("/api/breach-notices").status_code == 200  # 게시 중인 안내는 누구나


# ---------- 인증 없이 받는 주소의 요청 수 제한 (PublicReadGuard) ----------

def _public(client, ip="203.0.113.7"):
    return client.get("/api/breach-notices", headers={"x-forwarded-for": ip})


def test_third_request_in_a_minute_blocks_that_ip(env):
    client, clock, settings = _setup(env)
    client.cookies.clear()
    assert BREACH_NOTICE_PUBLIC_REQUESTS == 3
    assert _public(client).status_code == 200
    clock.advance(seconds=20)
    assert _public(client).status_code == 200
    clock.advance(seconds=20)
    r = _public(client)  # 1분 안의 세 번째
    assert r.status_code == 429 and r.json()["code"] == "BREACH_NOTICE_BLOCKED"
    assert r.json()["retry_after_seconds"] == int(BREACH_NOTICE_PUBLIC_BLOCK.total_seconds()) and "notices" not in r.json()
    assert _public(client, "203.0.113.8").status_code == 200  # 다른 주소는 그대로
    clock.advance(seconds=int(BREACH_NOTICE_PUBLIC_BLOCK.total_seconds()) - 1)
    assert _public(client).status_code == 429  # 막힌 동안
    clock.advance(seconds=1)
    assert _public(client).status_code == 200  # 풀리면 0 부터 다시 센다
    assert _public(client).status_code == 200
    # 감사 로그는 막기 시작할 때 한 줄 — 주소와 함께, 결과는 실패
    conn = connect(settings.db_path)
    rows = conn.execute("SELECT client_ip, detail_json, actor_user_id FROM audit_logs WHERE action = 'breach_notice.block'").fetchall()
    conn.close()
    assert len(rows) == 1 and rows[0]["client_ip"] == "203.0.113.7" and rows[0]["actor_user_id"] is None
    assert json.loads(rows[0]["detail_json"]) == {"requests": 3, "until": "2026-11-12T00:10:40Z", "window_seconds": 60}
    assert audit.outcome("breach_notice.block") == "failure"


def test_slow_requests_are_not_blocked(env):
    client, clock, _ = _setup(env)
    client.cookies.clear()
    for _ in range(6):  # 31초마다 — 1분 안에 두 번뿐
        assert _public(client).status_code == 200
        clock.advance(seconds=31)


def test_signed_in_and_loopback_requests_are_not_counted(env):
    client, _, settings = _setup(env)
    add_user(settings, "kim")
    login(client, "kim")
    for _ in range(5):  # 로그인 뒤 화면 위 띠
        assert _public(client).status_code == 200
    client.cookies.clear()
    for ip in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):  # 이 PC — 서버끼리 쓰는 주소
        for _ in range(5):
            assert _public(client, ip).status_code == 200
    # 로그인이 풀린 쿠키는 세어진다
    client.cookies.set("wiki_session", "not-a-session")
    assert [_public(client).status_code for _ in range(3)] == [200, 200, 429]


# ---------- 개인별 유출 항목 조회 ----------

ROWS = [{"key": "Kim@Example.co.kr", "items": "이름, 사내 이메일"}, {"key": "lee@example.co.kr", "items": "이름,  소속 "}]


def _published_with_subjects(client):
    nid = client.post("/api/admin/breach-notices", json=FULL).json()["id"]
    r = client.post(f"/api/admin/breach-notices/{nid}/subjects", json={"rows": ROWS})
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store", r.text
    assert client.post(f"/api/admin/breach-notices/{nid}/publish").status_code == 200
    return nid, {c["key"]: c["code"] for c in r.json()["codes"]}


def _lookup(client, nid, key, code, ip):
    """주소를 바꿔 가며 부른다 — 같은 주소는 1분에 두 번까지만 받는다"""
    return client.post(f"/api/breach-notices/{nid}/lookup", json={"key": key, "code": code}, headers={"x-forwarded-for": ip})


def test_lookup_needs_key_and_code_and_shows_only_own_items(env):
    client, _, settings = _setup(env)
    nid, codes = _published_with_subjects(client)
    code = codes["Kim@Example.co.kr"]
    assert len(code) == 14 and code.count("-") == 2  # 4글자씩 끊은 12글자
    (row,) = client.get("/api/admin/breach-notices").json()["notices"]
    assert row["subjects"] == 2 and row["has_lookup"] is True
    client.cookies.clear()  # 대상자는 로그인하지 않는다
    assert client.get("/api/breach-notices", headers={"x-forwarded-for": "198.51.100.1"}).json()["notices"][0]["has_lookup"] is True
    r = _lookup(client, nid, "kim@example.co.kr", code, "198.51.100.2")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert r.json() == {"found": True, "notice_id": nid, "kind": "breach", "title": FULL["title"], "items": "이름, 사내 이메일"}
    # 전각 · 대소문자 · 빈칸 · 줄표 차이는 같은 값으로 본다
    assert _lookup(client, nid, "  ＫＩＭ@example.co.kr ", code.replace("-", " ").lower(), "198.51.100.3").json()["found"] is True
    assert _lookup(client, nid, "lee@example.co.kr", codes["lee@example.co.kr"], "198.51.100.4").json()["items"] == "이름, 소속"
    # 틀리면 무엇이 틀렸는지 가르지 않는다
    for key, c, ip in [("kim@example.co.kr", codes["lee@example.co.kr"], "198.51.100.5"),  # 남의 코드
                       ("nobody@example.co.kr", code, "198.51.100.6"), ("kim@example.co.kr", "", "198.51.100.7"),
                       ("", code, "198.51.100.8")]:
        r = _lookup(client, nid, key, c, ip)
        assert r.status_code == 200 and r.json() == {"found": False}, (key, c)
    assert _lookup(client, nid + 1, "kim@example.co.kr", code, "198.51.100.9").status_code == 404
    # 식별값 · 코드는 DB 어디에도 글자 그대로 남지 않는다 (감사 로그 포함)
    conn = connect(settings.db_path)
    dump = "\n".join(conn.iterdump()).lower()
    actions = [r[0] for r in conn.execute("SELECT action FROM audit_logs WHERE action LIKE 'breach_notice.lookup%' ORDER BY id")]
    conn.close()
    assert "kim@example" not in dump and code.lower() not in dump and code.replace("-", "").lower() not in dump
    assert actions == ["breach_notice.lookup"] * 3 + ["breach_notice.lookup_fail"] * 4
    assert audit.outcome("breach_notice.lookup_fail") == "failure"


def test_lookup_only_while_published(env):
    client, clock, _ = _setup(env)
    nid = client.post("/api/admin/breach-notices", json=FULL).json()["id"]
    code = client.post(f"/api/admin/breach-notices/{nid}/subjects", json={"rows": ROWS[:1]}).json()["codes"][0]["code"]
    assert _lookup(client, nid, ROWS[0]["key"], code, "198.51.100.1").status_code == 404  # 초안
    client.post(f"/api/admin/breach-notices/{nid}/publish")
    assert _lookup(client, nid, ROWS[0]["key"], code, "198.51.100.2").json()["found"] is True
    client.post(f"/api/admin/breach-notices/{nid}/close", json={"early": True})
    assert _lookup(client, nid, ROWS[0]["key"], code, "198.51.100.3").status_code == 404  # 게시를 끝냄


def test_third_lookup_in_a_minute_blocks_that_ip_even_when_signed_in(env):
    client, clock, settings = _setup(env)
    nid, codes = _published_with_subjects(client)
    code = codes["lee@example.co.kr"]
    ip = "203.0.113.50"  # chief 로 로그인한 채 — 로그인해도 센다
    assert _lookup(client, nid, "lee@example.co.kr", "AAAA-AAAA-AAAA", ip).json() == {"found": False}
    assert _lookup(client, nid, "lee@example.co.kr", "BBBB-BBBB-BBBB", ip).json() == {"found": False}
    r = _lookup(client, nid, "lee@example.co.kr", code, ip)  # 세 번째는 맞는 코드여도 막는다
    assert r.status_code == 429 and r.json()["code"] == "BREACH_NOTICE_BLOCKED" and "items" not in r.json()
    assert _lookup(client, nid, "lee@example.co.kr", code, "203.0.113.51").json()["found"] is True  # 다른 주소
    # 안내 조회와는 따로 센다 — 조회가 막혀도 안내는 보인다
    client.cookies.clear()
    assert client.get("/api/breach-notices", headers={"x-forwarded-for": ip}).status_code == 200
    clock.advance(seconds=int(BREACH_NOTICE_PUBLIC_BLOCK.total_seconds()))
    assert _lookup(client, nid, "lee@example.co.kr", code, ip).json()["found"] is True
    conn = connect(settings.db_path)
    rows = conn.execute("SELECT client_ip FROM audit_logs WHERE action = 'breach_notice.lookup_block'").fetchall()
    conn.close()
    assert [r[0] for r in rows] == [ip] and audit.outcome("breach_notice.lookup_block") == "failure"
    for _ in range(4):  # 이 PC 는 세지 않는다
        assert _lookup(client, nid, "x", "y", "127.0.0.1").status_code == 200


def test_subject_upload_rules(env):
    client, _, settings = _setup(env)
    nid = client.post("/api/admin/breach-notices", json=FULL).json()["id"]
    url = f"/api/admin/breach-notices/{nid}/subjects"
    assert client.post(url, json={"rows": []}).json()["code"] == "BREACH_SUBJECTS_COUNT"
    assert client.post(url, json={"rows": [{"key": "a", "items": "x"}] * (BREACH_SUBJECT_UPLOAD_MAX + 1)}).json()["code"] == "BREACH_SUBJECTS_COUNT"
    r = client.post(url, json={"rows": [{"key": "a", "items": "이름"}, {"key": " ", "items": "이름"}]})
    assert r.status_code == 400 and r.json()["code"] == "BREACH_SUBJECT_INVALID" and r.json()["line"] == 2
    r = client.post(url, json={"rows": [{"key": "a@b.kr", "items": "이름"}, {"key": "x", "items": "이름"}, {"key": "A@B.KR ", "items": "이름"}]})
    assert r.status_code == 400 and r.json()["code"] == "BREACH_SUBJECT_DUPLICATE" and r.json()["line"] == 3
    assert client.get("/api/admin/breach-notices").json()["notices"][0]["subjects"] == 0  # 거절하면 아무것도 넣지 않는다
    assert client.post(url, json={"rows": ROWS}).json()["total"] == 2
    r = client.post(url, json={"rows": [{"key": "park", "items": "이름"}]}).json()
    assert r["added"] == 1 and r["total"] == 3
    assert _audit(settings, "breach_notice.subjects_add") == [{"count": 2, "title": FULL["title"]}, {"count": 1, "title": FULL["title"]}]
    # 최고 관리자만
    add_user(settings, "boss", role="owner")
    login(client, "boss")
    assert client.post(url, json={"rows": ROWS}).json()["code"] == "PRIMARY_OWNER_ONLY"
    assert client.delete(url).json()["code"] == "PRIMARY_OWNER_ONLY"
    login(client, "chief")
    assert client.delete(url).json() == {"removed": 3}
    assert _audit(settings, "breach_notice.subjects_clear") == [{"count": 3, "title": FULL["title"]}]
    # 초안을 지우면 대상자도 함께 지워진다
    client.post(url, json={"rows": ROWS})
    assert client.delete(f"/api/admin/breach-notices/{nid}").status_code == 200
    conn = connect(settings.db_path)
    assert conn.execute("SELECT COUNT(*) FROM breach_notice_subjects").fetchone()[0] == 0
    conn.close()


def test_same_subject_is_refused_across_requests(env):
    client, _, settings = _setup(env)
    nid = client.post("/api/admin/breach-notices", json=FULL).json()["id"]
    url = f"/api/admin/breach-notices/{nid}/subjects"
    assert client.post(url, json={"rows": [{"key": "kim@example.com", "items": "이름"}]}).status_code == 200  # 한 명씩
    r = client.post(url, json={"rows": [{"key": "lee@example.com", "items": "이름"}, {"key": " KIM@example.com", "items": "이메일"}]})
    assert r.status_code == 409 and r.json()["code"] == "BREACH_SUBJECT_EXISTS" and r.json()["line"] == 2
    assert client.get("/api/admin/breach-notices").json()["notices"][0]["subjects"] == 1  # 겹치면 그 요청은 하나도 넣지 않는다
    assert client.post(url, json={"rows": [{"key": "lee@example.com", "items": "이름"}]}).status_code == 200
    # 다른 안내에는 같은 식별값을 올릴 수 있다
    other = client.post("/api/admin/breach-notices", json=FULL).json()["id"]
    assert client.post(f"/api/admin/breach-notices/{other}/subjects", json={"rows": [{"key": "kim@example.com", "items": "이름"}]}).status_code == 200
    # 지우면 다시 올릴 수 있다
    assert client.delete(url).json() == {"removed": 2}
    assert client.post(url, json={"rows": [{"key": "kim@example.com", "items": "이름"}]}).status_code == 200
    conn = connect(settings.db_path)
    dump = "\n".join(conn.iterdump()).lower()
    conn.close()
    assert "kim@example" not in dump  # 겹침 확인 값도 식별값을 그대로 두지 않는다


def test_lookup_rows_saved_with_old_sha256_still_found(env):
    """CNSA 2.0 (2026-12-17) 전에 HMAC-SHA256 으로 저장한 조회 해시도 찾고, 같은 대상자를 다시 올리지 못한다.
    식별값을 저장하지 않아 새 방식으로 다시 만들 수 없으므로 찾을 때 두 방식을 함께 본다"""
    import hashlib
    import hmac

    from app.breach_notice_api import _norm_code, _norm_key
    client, _, settings = _setup(env)
    nid, codes = _published_with_subjects(client)
    code = codes["Kim@Example.co.kr"]
    box = client.app.state.secret_box
    old = lambda msg: hmac.new(box.legacy_lookup_key(), msg.encode(), hashlib.sha256).hexdigest()  # noqa: E731
    conn = connect(settings.db_path)
    with conn:  # 2026-12-17 전 행처럼 바꿔 둔다
        conn.execute("UPDATE breach_notice_subjects SET lookup_hash = ?, key_hash = ? WHERE lookup_hash = (SELECT lookup_hash FROM breach_notice_subjects WHERE notice_id = ? ORDER BY id LIMIT 1)",
                     (old(f"{nid}\n{_norm_key('Kim@Example.co.kr')}\n{_norm_code(code)}"), old(f"key\n{nid}\n{_norm_key('Kim@Example.co.kr')}"), nid))
    conn.close()
    client2_cookies = dict(client.cookies)
    client.cookies.clear()
    assert _lookup(client, nid, "kim@example.co.kr", code, "198.51.100.9").json()["found"] is True
    client.cookies.update(client2_cookies)
    r = client.post(f"/api/admin/breach-notices/{nid}/subjects", json={"rows": [ROWS[0]]})
    assert r.status_code == 409 and r.json()["code"] == "BREACH_SUBJECT_EXISTS"
