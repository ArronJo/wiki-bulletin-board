"""요청마다 쓰는 공통 의존성."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Callable, Iterator

from fastapi import Request

from . import proxy_trust
from .db import connect

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def get_conn(request: Request) -> Iterator[sqlite3.Connection]:
    conn = connect(request.app.state.settings.db_path)
    try:
        yield conn
    finally:
        conn.close()


def now(request: Request) -> datetime:
    return request.app.state.clock()


def client_ip(request: Request) -> str | None:
    """nginx 가 넣은 실제 접속 주소 (docs/design/03. 아키텍처.md §2-5).

    nginx 는 X-Forwarded-For 를 접속 주소 하나로 **덮어쓰고**, Next.js 는 그 값을 그대로 넘긴다.
    값이 여러 개면 가장 뒤(가장 가까운 앞단이 붙인 것)를 쓴다 — 앞쪽은 사용자가 보낸 값일 수 있다.
    """
    fwd = proxy_trust.forwarded_ip(request.headers.get("x-forwarded-for"), request.headers.get(proxy_trust.HEADER))
    if fwd:
        return fwd  # nginx 를 거쳤다는 표가 맞을 때만 (보안 점검 F38)
    return request.client.host if request.client else None
