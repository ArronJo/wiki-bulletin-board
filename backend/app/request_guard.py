"""같은 요청 거르기 (NFR-14 · D-46).

같은 사용자의 같은 쓰기 요청(POST · PUT · PATCH · DELETE, 같은 주소 · 같은 본문)이 창(window_ms) 안에 다시 오면
처리하지 않고 409 DUPLICATE_REQUEST 를 돌려준다. 화면(api.ts)도 같은 요청을 한 번만 보내지만,
화면을 거치지 않는 요청까지 막기 위해 서버도 본다.

- 사용자: 세션 쿠키의 sha256 (원문을 남기지 않는다). 쿠키가 없으면(로그인 · 최초 설정) 접속 주소
- 본문: REQUEST_GUARD_BODY_MAX 이하면 sha256. 넘으면(파일 올리기) 길이만 쓴다 — 큰 본문을 미리 다 받지 않기 위해
- 기록: DB(request_guard). 서버를 여럿 띄워도 같은 DB 를 보므로 함께 걸러진다
- 순수 ASGI — 본문을 읽은 뒤 그대로 다시 넘겨준다
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import anyio
from starlette.requests import Request

from . import i18n, proxy_trust
from .db import connect
from .policy import REQUEST_GUARD_BODY_MAX
from .sessions import COOKIE_NAME

_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_KEEP_MS = 60_000  # 이보다 오래된 기록은 지운다


def seen_recently(db_path: Path, key: str, now_ms: int, window_ms: int) -> bool:
    """창 안에 같은 key 가 있었으면 True. 없으면 지금을 기록하고 False. 한 트랜잭션이라 동시에 와도 하나만 통과한다."""
    conn = connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT at_ms FROM request_guard WHERE key = ?", (key,)).fetchone()
        if row is not None and now_ms - row[0] < window_ms:
            conn.execute("COMMIT")
            return True
        conn.execute("INSERT OR REPLACE INTO request_guard (key, at_ms) VALUES (?, ?)", (key, now_ms))
        conn.execute("DELETE FROM request_guard WHERE at_ms < ?", (now_ms - _KEEP_MS,))
        conn.execute("COMMIT")
        return False
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def _cookie(headers: list[tuple[bytes, bytes]], name: str) -> str | None:
    for k, v in headers:
        if k == b"cookie":
            for part in v.decode("latin-1").split(";"):
                n, _, val = part.strip().partition("=")
                if n == name:
                    return val
    return None


def _header(headers: list[tuple[bytes, bytes]], name: bytes) -> str | None:
    return next((v.decode("latin-1") for k, v in headers if k == name), None)


class RequestGuard:
    def __init__(self, app, db_path: Path, window_ms: int):
        self.app, self.db_path, self.window_ms = app, db_path, window_ms

    async def __call__(self, scope, receive, send):
        if (self.window_ms <= 0 or scope["type"] != "http" or scope["method"] not in _METHODS
                or not scope["path"].startswith("/api/")):
            return await self.app(scope, receive, send)
        headers = scope["headers"]
        sid = _cookie(headers, COOKIE_NAME)
        if sid:
            who = "s:" + hashlib.sha256(sid.encode()).hexdigest()
        else:
            fwd = proxy_trust.forwarded_ip(_header(headers, b"x-forwarded-for"), _header(headers, proxy_trust.HEADER.encode()))
            who = "a:" + (fwd or (scope.get("client") or ("?",))[0])
        length = _header(headers, b"content-length")
        replay = receive
        if length is not None and length.isdigit() and int(length) <= REQUEST_GUARD_BODY_MAX:
            body, more = b"", True
            while more:
                msg = await receive()
                if msg["type"] != "http.request":  # 연결이 끊겼다 — 그대로 넘긴다
                    return await self.app(scope, _once(msg, receive), send)
                body += msg.get("body", b"")
                more = msg.get("more_body", False)
            digest = hashlib.sha256(body).hexdigest()
            replay = _once({"type": "http.request", "body": body, "more_body": False}, receive)
        else:
            digest = f"len:{length}"
        target = scope["path"] + "?" + scope.get("query_string", b"").decode("latin-1")
        key = hashlib.sha256(f"{who}\n{scope['method']}\n{target}\n{digest}".encode()).hexdigest()
        now_ms = int(time.time() * 1000)
        if await anyio.to_thread.run_sync(seen_recently, self.db_path, key, now_ms, self.window_ms):
            payload = json.dumps({"code": "DUPLICATE_REQUEST", "message": i18n.translate(
                "같은 요청이 방금 들어와 한 번만 처리했습니다.", None, i18n.locale_of(Request(scope)))},
                                 ensure_ascii=False).encode()
            await send({"type": "http.response.start", "status": 409,
                        "headers": [(b"content-type", b"application/json; charset=utf-8"),
                                    (b"content-length", str(len(payload)).encode())]})
            await send({"type": "http.response.body", "body": payload})
            return
        await self.app(scope, replay, send)


def _once(first: dict, receive):
    """첫 메시지를 한 번 돌려준 뒤에는 원래 receive 로 (연결 끊김 알림 등)."""
    sent = False

    async def _receive():
        nonlocal sent
        if not sent:
            sent = True
            return first
        return await receive()

    return _receive
