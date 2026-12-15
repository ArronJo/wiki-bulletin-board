"""X-Forwarded-For 는 nginx 의 표(X-Wiki-Proxy)가 맞을 때만 믿는다 (보안 점검 F38)."""

from __future__ import annotations

import pytest

from app import proxy_trust
from tests.helpers import setup_with_member


@pytest.fixture
def token(tmp_path, monkeypatch):
    f = tmp_path / "proxy-token"
    f.write_text("t0ken\n")
    monkeypatch.setenv("WIKI_PROXY_TOKEN_FILE", str(f))
    proxy_trust._token.cache_clear()
    yield "t0ken"
    proxy_trust._token.cache_clear()


def test_forwarded_ip_needs_matching_token(token):
    assert proxy_trust.forwarded_ip("203.0.113.9", "t0ken") == "203.0.113.9"
    assert proxy_trust.forwarded_ip("1.1.1.1, 203.0.113.9", "t0ken") == "203.0.113.9"  # 맨 뒤 (nginx 가 덮어쓴 값)
    assert proxy_trust.forwarded_ip("203.0.113.9", None) is None
    assert proxy_trust.forwarded_ip("203.0.113.9", "wrong") is None


def test_unreadable_token_file_trusts_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("WIKI_PROXY_TOKEN_FILE", str(tmp_path / "missing"))
    proxy_trust._token.cache_clear()
    try:
        assert proxy_trust.forwarded_ip("203.0.113.9", "") is None
    finally:
        proxy_trust._token.cache_clear()


def test_without_setting_keeps_old_behaviour(monkeypatch):
    monkeypatch.delenv("WIKI_PROXY_TOKEN_FILE", raising=False)
    proxy_trust._token.cache_clear()
    assert proxy_trust.forwarded_ip("203.0.113.9", None) == "203.0.113.9"


def test_audit_ip_ignores_forged_header_without_token(env, token):
    from app.db import connect
    client, _, settings = setup_with_member(env)
    client.post("/api/auth/logout")
    client.cookies.clear()
    body = {"login_id": "kim", "password": "Wrong!pass1"}
    client.post("/api/auth/login", json=body, headers={"X-Forwarded-For": "203.0.113.50"})
    client.post("/api/auth/login", json=body, headers={"X-Forwarded-For": "198.51.100.7", "X-Wiki-Proxy": token})
    conn = connect(settings.db_path)
    ips = [r[0] for r in conn.execute("SELECT client_ip FROM audit_logs WHERE action = 'auth.login_fail' ORDER BY id")]
    conn.close()
    assert ips[-2] != "203.0.113.50" and ips[-1] == "198.51.100.7"
