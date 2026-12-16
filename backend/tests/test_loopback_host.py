"""5차 F12 — 127.0.0.1 TCP 포트로 온 요청은 Host 가 루프백 이름이거나 nginx 표가 있어야 한다."""
import asyncio

from app import proxy_trust
from app.origin_guard import LoopbackHostGuard


def _call(host: str, mark: str | None = None, server=("127.0.0.1", 8300)):
    seen = {}

    async def app(scope, receive, send):
        seen["passed"] = True

    async def send(msg):
        if msg["type"] == "http.response.start":
            seen["status"] = msg["status"]

    headers = [(b"host", host.encode())] + ([(b"x-wiki-proxy", mark.encode())] if mark else [])
    asyncio.run(LoopbackHostGuard(app)({"type": "http", "server": server, "headers": headers}, None, send))
    return seen


def test_rebinding_host_rejected(monkeypatch, tmp_path):
    f = tmp_path / "proxy-token"
    f.write_text("tok\n")
    monkeypatch.setenv("WIKI_PROXY_TOKEN_FILE", str(f))
    proxy_trust._token.cache_clear()
    try:
        assert _call("evil.example:8300") == {"status": 421}
        assert _call("evil.example:8300", mark="wrong") == {"status": 421}
        assert _call("evil.example:8300", mark="tok") == {"passed": True}   # nginx 를 거친 요청 (Windows)
        assert _call("127.0.0.1:8300") == {"passed": True}                    # Next.js
        assert _call("localhost:8300") == {"passed": True}
        assert _call("[::1]:8300") == {"passed": True}
        assert _call("evil.example", server=("/run/api.sock", None)) == {"passed": True}  # 유닉스 소켓
    finally:
        proxy_trust._token.cache_clear()
