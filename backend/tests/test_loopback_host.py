"""5차 F12 — 127.0.0.1 TCP 포트로 온 요청은 Host 가 루프백 이름이거나 nginx 표가 있어야 한다."""
import asyncio

from app import proxy_trust
from app.origin_guard import LoopbackHostGuard


def _call(host: str, mark: str | None = None, server=("127.0.0.1", 8300), xfh: str | None = None):
    seen = {}

    async def app(scope, receive, send):
        seen["passed"] = True

    async def send(msg):
        if msg["type"] == "http.response.start":
            seen["status"] = msg["status"]

    headers = [(b"host", host.encode())] + ([(b"x-wiki-proxy", mark.encode())] if mark else []) \
        + ([(b"x-forwarded-host", xfh.encode())] if xfh else [])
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
        # Next.js 포트로 리바인딩 — Host 는 127.0.0.1 로 바뀌고 브라우저의 Host 는 x-forwarded-host 에 온다 (6차 F30)
        assert _call("127.0.0.1:8300", xfh="evil.example:3310") == {"status": 421}
        assert _call("127.0.0.1:8300", xfh="localhost:3310") == {"passed": True}  # 개발 모드 (브라우저가 Next.js 에 바로)
        assert _call("127.0.0.1:8300", xfh="wiki.corp.example", mark="tok") == {"passed": True}  # nginx → Next.js
    finally:
        proxy_trust._token.cache_clear()


def test_image_fetch_only_for_image_apis():
    """<img> 로 부른 이미지 아닌 API 는 403 — 본문 이미지로 위키 API 를 부르게 하지 못한다 (6차 F21)"""
    from app.origin_guard import ImageFetchGuard
    def call(path, dest):
        seen = {}

        async def app(scope, receive, send):
            seen["passed"] = True

        async def send(msg):
            if msg["type"] == "http.response.start":
                seen["status"] = msg["status"]
        asyncio.run(ImageFetchGuard(app)({"type": "http", "path": path, "headers": [(b"sec-fetch-dest", dest)]}, None, send))
        return seen
    assert call("/api/pages/57", b"image") == {"status": 403}
    assert call("/api/link-preview", b"image") == {"status": 403}
    assert call("/api/images/a.png", b"image") == {"passed": True}
    assert call("/api/link-previews/3/image", b"image") == {"passed": True}
    assert call("/api/pages/57", b"empty") == {"passed": True}  # fetch
