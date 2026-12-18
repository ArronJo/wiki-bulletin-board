"""CSRF 이중 방어 — 데이터를 바꾸는 요청은 Origin 이 우리 주소여야 한다 (docs/design/03. 아키텍처.md §3-3).

우리 주소 = 브라우저가 접속한 호스트. Next.js 가 넘겨 준 x-forwarded-host 를 쓰고, 없으면 Host.
WIKI_ALLOWED_ORIGINS 로 앞단 웹서버 주소를 추가로 허용할 수 있다.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import i18n, proxy_trust

UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


class OriginGuard(BaseHTTPMiddleware):
    def __init__(self, app, allowed_origins: frozenset[str]):
        super().__init__(app)
        self.allowed = allowed_origins

    async def dispatch(self, request: Request, call_next):
        if request.method in UNSAFE and request.url.path.startswith("/api/"):
            if not self._ok(request):
                return JSONResponse(
                    status_code=403,
                    content={"code": "ORIGIN_REJECTED",
                             "message": i18n.translate("허용되지 않은 출처의 요청입니다.", None, i18n.locale_of(request))},
                )
        return await call_next(request)

    def _ok(self, request: Request) -> bool:
        host = request.headers.get("x-forwarded-host") or request.headers.get("host")
        return origin_allowed(request.headers.get("origin"), host, self.allowed)


def origin_allowed(origin: str | None, host: str | None, allowed: frozenset[str]) -> bool:
    """HTTP 요청 · 공동 편집 WebSocket 연결이 같은 기준을 쓴다."""
    if not origin:
        return False
    if origin.rstrip("/") in allowed:
        return True
    return bool(host) and urlsplit(origin).netloc.lower() == host.split(",")[0].strip().lower()


LOOPBACK_NAMES = frozenset({"127.0.0.1", "localhost", "[::1]"})


def _host_name(raw: bytes, empty_ok: bool = False) -> str | None:
    """Host 머리글 → 포트를 뗀 이름 (소문자). empty_ok 면 없을 때 None (볼 것이 없다)"""
    host = raw.decode("latin-1").split(",")[0].strip().lower()
    if not host and empty_ok:
        return None
    return host.split("]")[0] + "]" if host.startswith("[") else host.rsplit(":", 1)[0]


# 이미지로 불러도 되는 API — 그 밖의 API 를 <img> 로 부르면 거절한다. 본문의 외부 이미지 주소로 위키 자기 API 를 넣으면, 보는
# 사람의 브라우저가 로그인 쿠키를 싣고 불러 남의 이름으로 감사 기록(열람)을 남기거나 링크 미리보기를 부르게 할 수 있었다 (6차 F21)
IMAGE_API_PREFIXES = ("/api/images/", "/api/branding/", "/api/link-previews/")


class ImageFetchGuard:
    """Sec-Fetch-Dest: image 인 /api 요청은 이미지 API 만 받는다 (403)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].startswith("/api/") and not scope["path"].startswith(IMAGE_API_PREFIXES):
            if dict(scope["headers"]).get(b"sec-fetch-dest") == b"image":
                await send({"type": "http.response.start", "status": 403, "headers": [(b"content-length", b"0")]})
                await send({"type": "http.response.body", "body": b""})
                return
        await self.app(scope, receive, send)


class LoopbackHostGuard:
    """127.0.0.1 TCP 포트로 온 요청은 Host 가 루프백 이름이거나 nginx 표(X-Wiki-Proxy)가 있어야 한다. 421 로 거절한다.

    DNS 리바인딩(공격자 도메인을 127.0.0.1 로 바꿔 브라우저가 이 포트를 부르게 하는 것)을 막는다 — 그 요청은 Host 가 공격자
    도메인이라, Host 와 Origin 을 비교하는 OriginGuard 를 지나갔다 (보안 점검 5차 F12). 정상 경로는 지나간다:
    Next.js 는 Host 를 127.0.0.1:포트 로 바꿔 보내고(next proxy-request changeOrigin), nginx 는 표를 붙인다.
    유닉스 소켓으로 온 요청 · 시험(TestClient)은 server 가 127.0.0.1 포트가 아니라 보지 않는다."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        server = scope.get("server")
        if scope["type"] in ("http", "websocket") and server and server[0] == "127.0.0.1" and isinstance(server[1], int):
            headers = dict(scope["headers"])
            mark = headers.get(b"x-wiki-proxy", b"").decode("latin-1") or None
            # Next.js 를 거친 요청은 Host 가 127.0.0.1 로 바뀌고 브라우저의 Host 는 x-forwarded-host 에 온다 — 그것도 본다.
            # 보지 않으면 Next.js 포트(3310)로 리바인딩한 요청이 지나가, 남의 웹 페이지가 로그인 전 API 를 이 PC 주소로 불렀다 (6차 F30)
            names = [_host_name(headers.get(b"host", b"")), _host_name(headers.get(b"x-forwarded-host", b""), empty_ok=True)]
            if any(n is not None and n not in LOOPBACK_NAMES for n in names) and not proxy_trust.trusted(mark):
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                    return
                await send({"type": "http.response.start", "status": 421, "headers": [(b"content-length", b"0")]})
                await send({"type": "http.response.body", "body": b""})
                return
        await self.app(scope, receive, send)
