"""CSRF 이중 방어 — 데이터를 바꾸는 요청은 Origin 이 우리 주소여야 한다 (docs/design/03. 아키텍처.md §3-3).

우리 주소 = 브라우저가 접속한 호스트. Next.js 가 넘겨 준 x-forwarded-host 를 쓰고, 없으면 Host.
WIKI_ALLOWED_ORIGINS 로 앞단 웹서버 주소를 추가로 허용할 수 있다.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import i18n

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
