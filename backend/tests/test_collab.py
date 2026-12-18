"""공동 편집 — 동기화 서버용 내부 API · 초안 · 참여자 기록 (FR-21-2 ~ 21-5, D-28)."""

from __future__ import annotations

import base64
import json

import pytest

from app import collab_sig
from app.db import connect
from tests.conftest import ORIGIN
from tests.helpers import add_user, doc, login, new_page, setup_with_member

STATE = base64.b64encode(b"\x00\x01yjs-update").decode()


@pytest.fixture
def w(env):
    client, clock, settings = setup_with_member(env)
    secret = settings.collab_key_path.read_text().strip()
    lee = add_user(settings, "lee")
    login(client, "kim")
    return client, settings, secret, lee


def internal(client, secret, method, path, **kw):
    """동기화 서버처럼 서명해 부른다 (app/collab_sig.py)"""
    body = json.dumps(kw.pop("json")).encode() if "json" in kw else b""
    full = f"/internal/collab{path}"
    headers = {collab_sig.HEADER: collab_sig.sign(secret, method, full, body), "content-type": "application/json"}
    return client.request(method, full, headers=headers, content=body, **kw)


def cookie_header(client) -> str:
    return "; ".join(f"{k}={v}" for k, v in client.cookies.items())


def test_internal_api_requires_secret(w):
    client, _, secret, _ = w
    pid = new_page(client, "글")
    assert client.get(f"/internal/collab/{pid}/state").status_code == 403
    assert client.get(f"/internal/collab/{pid}/state", headers={"x-collab-secret": secret}).status_code == 403  # 원문은 받지 않는다
    assert client.get(f"/internal/collab/{pid}/state", headers={collab_sig.HEADER: "v1.0.00.00"}).status_code == 403
    assert client.get(f"/internal/collab/{pid}/state",
                      headers={collab_sig.HEADER: collab_sig.sign(secret, "GET", f"/internal/collab/{pid}/latest")}).status_code == 403
    sig = collab_sig.sign(secret, "GET", f"/internal/collab/{pid}/state")
    assert client.get(f"/internal/collab/{pid}/state", headers={collab_sig.HEADER: sig}).status_code == 200
    assert client.get(f"/internal/collab/{pid}/state", headers={collab_sig.HEADER: sig}).status_code == 403  # 같은 서명 두 번
    assert internal(client, secret, "GET", f"/{pid}/state").json() == {"epoch": 0, "state": None}


def test_latest_version_tells_number_and_author(w):
    """동기화 서버가 'saved:N' 을 믿기 전에 묻는 값 (L12)"""
    client, settings, secret, lee = w
    pid = new_page(client, "글")
    kim = client.get("/api/auth/me").json()["id"]
    assert client.get(f"/internal/collab/{pid}/latest").status_code == 403
    assert internal(client, secret, "GET", f"/{pid}/latest").json() == {"version": 1, "by": kim}
    client.put(f"/api/pages/{pid}", json={"base_version_no": 1, "title": "글", "body": doc("둘")})
    assert internal(client, secret, "GET", f"/{pid}/latest").json() == {"version": 2, "by": kim}
    assert internal(client, secret, "GET", "/999999/latest").status_code == 404


def test_auth_checks_session_origin_and_edit_right(w):
    client, _, secret, lee = w
    pid = new_page(client, "kim 글")
    body = {"page_id": pid, "cookie": cookie_header(client), "origin": ORIGIN, "host": "testserver"}
    r = internal(client, secret, "POST", "/auth", json=body)
    assert r.status_code == 200 and r.json()["login_id"] == "kim"
    assert internal(client, secret, "POST", "/auth", json=body | {"origin": "https://evil.example"}).status_code == 403
    assert internal(client, secret, "POST", "/auth", json=body | {"cookie": "wiki_session=nope"}).status_code == 401
    login(client, "lee")
    r = internal(client, secret, "POST", "/auth", json=body | {"cookie": cookie_header(client)})
    assert r.status_code == 403  # 편집 권한이 없으면 연결도 못 한다
    login(client, "kim")
    client.post(f"/api/pages/{pid}/editors", json={"user_id": lee})
    login(client, "lee")
    assert internal(client, secret, "POST", "/auth", json=body | {"cookie": cookie_header(client)}).status_code == 200
    # WebSocket 으로 바꾸기 전 확인(page_id 없음) — 로그인 · 출처만 본다 (6차 F8)
    up = body | {"page_id": None, "cookie": cookie_header(client)}
    assert internal(client, secret, "POST", "/auth", json=up).json() == {"user_id": lee}
    assert internal(client, secret, "POST", "/auth", json=up | {"cookie": ""}).status_code == 401
    assert internal(client, secret, "POST", "/auth", json=up | {"origin": "https://evil.example"}).status_code == 403


def test_store_load_and_contributors_go_to_audit_on_save(w):
    client, settings, secret, lee = w
    pid = new_page(client, "글")
    assert internal(client, secret, "PUT", f"/{pid}/state", json={"epoch": 0, "state": STATE, "contributors": [lee]}).status_code == 200
    assert internal(client, secret, "GET", f"/{pid}/state").json() == {"epoch": 0, "state": STATE}
    assert client.get(f"/api/pages/{pid}").json()["has_draft"]
    r = client.put(f"/api/pages/{pid}", json={"base_version_no": 1, "title": "글", "body": doc("공동")})
    assert r.status_code == 200
    assert not client.get(f"/api/pages/{pid}").json()["has_draft"]
    conn = connect(settings.db_path)
    detail = json.loads(conn.execute(
        "SELECT detail_json FROM audit_logs WHERE action = 'page.update' ORDER BY id DESC LIMIT 1").fetchone()[0])
    conn.close()
    assert detail["contributors"] == [lee]


def test_discard_draft_bumps_epoch_and_rejects_stale_store(w):
    client, _, secret, _ = w
    pid = new_page(client, "글")
    internal(client, secret, "PUT", f"/{pid}/state", json={"epoch": 0, "state": STATE, "contributors": [1]})
    assert client.delete(f"/api/pages/{pid}/draft").status_code == 200
    assert internal(client, secret, "GET", f"/{pid}/state").json() == {"epoch": 1, "state": None}
    r = internal(client, secret, "PUT", f"/{pid}/state", json={"epoch": 0, "state": STATE})
    assert r.status_code == 409 and r.json()["code"] == "DRAFT_RESET"
    assert internal(client, secret, "PUT", f"/{pid}/state", json={"epoch": 1, "state": STATE}).status_code == 200


def test_restore_version_resets_draft(w):
    client, _, secret, _ = w
    pid = new_page(client, "글")
    client.put(f"/api/pages/{pid}", json={"base_version_no": 1, "title": "글", "body": doc("둘째")})
    internal(client, secret, "PUT", f"/{pid}/state", json={"epoch": 0, "state": STATE})
    assert client.post(f"/api/pages/{pid}/versions/1/restore", json={"base_version_no": 2}).status_code == 200
    assert internal(client, secret, "GET", f"/{pid}/state").json()["epoch"] == 1


def test_discard_draft_needs_edit_right(w):
    client, _, _, _ = w
    pid = new_page(client, "kim 글")
    login(client, "lee")
    assert client.delete(f"/api/pages/{pid}/draft").status_code == 403


def test_store_for_trashed_page_is_rejected(w):
    client, _, secret, _ = w
    pid = new_page(client, "글")
    client.delete(f"/api/pages/{pid}")
    assert internal(client, secret, "PUT", f"/{pid}/state", json={"epoch": 0, "state": STATE}).status_code == 404


def test_recheck_closes_connections_that_lost_session_or_edit_right(w):
    """열린 연결 다시 확인 — 로그아웃 · 권한 회수 뒤에는 끊으라고 답한다. 세션을 연장하지 않는다."""
    client, settings, secret, lee = w
    pid = new_page(client, "kim 글")
    client.post(f"/api/pages/{pid}/editors", json={"user_id": lee})
    body = {"page_id": pid, "cookie": cookie_header(client), "origin": ORIGIN, "host": "testserver"}
    kim = internal(client, secret, "POST", "/auth", json=body).json()["session"]
    login(client, "lee")
    lee_s = internal(client, secret, "POST", "/auth", json=body | {"cookie": cookie_header(client)}).json()["session"]
    items = [{"page_id": pid, "session": kim}, {"page_id": pid, "session": lee_s}, {"page_id": pid, "session": "0" * 64}]
    assert client.post("/internal/collab/recheck", json={"items": items}).status_code == 403  # 비밀값 없이는 못 묻는다
    assert internal(client, secret, "POST", "/recheck", json={"items": items}).json() == {"close": [2]}
    conn = connect(settings.db_path)
    seen = conn.execute("SELECT last_seen_at FROM sessions WHERE id_hash = ?", (lee_s,)).fetchone()[0]
    conn.execute("DELETE FROM page_editors WHERE page_id = ? AND user_id = ?", (pid, lee))  # 편집 권한 회수
    conn.execute("DELETE FROM sessions WHERE id_hash = ?", (kim,))  # 로그아웃
    conn.commit()
    assert internal(client, secret, "POST", "/recheck", json={"items": items}).json() == {"close": [0, 1, 2]}
    assert conn.execute("SELECT last_seen_at FROM sessions WHERE id_hash = ?", (lee_s,)).fetchone()[0] == seen
    conn.close()


def test_store_rejects_oversized_draft(w, monkeypatch):
    client, _, secret, _ = w
    pid = new_page(client, "글")
    monkeypatch.setattr("app.collab.COLLAB_STATE_MAX_BYTES", 8)
    big = base64.b64encode(b"x" * 64).decode()
    assert internal(client, secret, "PUT", f"/{pid}/state", json={"epoch": 0, "state": big, "contributors": []}).status_code == 413
    assert internal(client, secret, "GET", f"/{pid}/state").json()["state"] is None


def test_saved_version_for_seed_check(w):
    """동기화 서버가 '채우기' 를 저장본과 대조할 때 받는 값 (F25)"""
    client, _, secret, _ = w
    pid = new_page(client, "대조 글")
    client.put(f"/api/pages/{pid}", json={"base_version_no": 1, "title": "대조 글", "body": doc("저장본")})
    assert client.get(f"/internal/collab/{pid}/saved").status_code == 403
    r = internal(client, secret, "GET", f"/{pid}/saved").json()
    assert r["title"] == "대조 글" and "저장본" in json.dumps(r["body"], ensure_ascii=False)
