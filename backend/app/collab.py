"""공동 편집 초안과 동기화 서버 연결 (docs/design/03. 아키텍처.md §10, FR-21-2 ~ 21-5, D-28).

동기화 서버(collab/server.mjs, Hocuspocus)는 화면끼리 글자 단위 변경을 주고받기만 한다.
로그인 · 권한 판정과 저장은 여기(FastAPI)가 한다 — 판정이 두 곳이 되지 않게 (03 §2-3).

- 내부 API 는 /internal/collab/* 다. /api 밖이라 Next.js 가 넘겨 주지 않고(브라우저가 닿지 않음),
  FastAPI 는 127.0.0.1 에만 열려 있다. 그래도 서버 안의 다른 프로세스가 부르지 못하게 비밀값을 확인한다.
- 비밀값은 데이터 폴더 keys/collab.key. 없으면 기동 때 만든다 (권한 0600).
"""

from __future__ import annotations

import base64
import hmac
import json
import logging
import sqlite3
import http.client
import socket
from datetime import datetime
from http.cookies import CookieError, SimpleCookie
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from . import key_backup, keygen, proxy_trust
from .access import can_edit
from .config import Settings
from .db import iso, tx
from .deps import get_conn, now
from .errors import ApiError
from .origin_guard import origin_allowed
from . import pages_api  # 모듈째 — pages_api 도 이 모듈을 쓴다 (순환 import)
from .policy import COLLAB_RECHECK_MAX, COLLAB_STATE_MAX_BYTES
from .sessions import COOKIE_NAME, load_hash, load_sid

log = logging.getLogger("wiki.collab")
router = APIRouter(prefix="/internal/collab")


# ---------- 비밀값 ----------

def prepare(settings: Settings) -> str:
    """기동할 때마다 collab.key 를 새로 만든다. 동기화 서버는 이 뒤에 떠서 새 값을 읽는다 (기동 스크립트가 FastAPI 를 먼저 띄운다).
    예전에는 처음 만든 값을 계속 써, 시작 · 재시작 틈에 다른 계정이 포트를 잡아 한 번 받아 가면 다음 실행에도 쓸 수 있었다 (보안 점검 4차 F3 · F4)"""
    path: Path = settings.collab_key_path
    key_backup.write_secret(path, keygen.collab_secret().encode())  # 0600 임시 파일에 쓰고 바꿔 넣는다
    secret = path.read_text().strip()
    # 비어 있거나 짧으면 기동하지 않는다 — 빈 값끼리는 '같다' 가 되어 내부 API 가 비밀값 없이 열린다
    if len(secret) < 32:
        raise RuntimeError(f"collab.key 가 비어 있거나 너무 짧습니다: {path} — 키 폴더의 디스크 · 권한을 확인한 뒤 다시 기동하세요.")
    return secret


def _require_secret(request: Request) -> None:
    given = request.headers.get("x-collab-secret", "")
    if not hmac.compare_digest(given, request.app.state.collab_secret):
        raise ApiError(403, "FORBIDDEN", "허용되지 않은 요청입니다.")


# ---------- 초안 상태 ----------

def reset(conn: sqlite3.Connection, page_id: int, at: datetime) -> None:
    """초안을 버린다 (epoch +1). 호출자가 트랜잭션을 연다. 메모리의 옛 초안은 epoch 가 달라 저장되지 못한다."""
    conn.execute(
        """INSERT INTO page_collab (page_id, epoch, state, contributors, updated_at) VALUES (?, 1, NULL, '[]', ?)
           ON CONFLICT(page_id) DO UPDATE SET epoch = epoch + 1, state = NULL, contributors = '[]', updated_at = ?""",
        (page_id, iso(at), iso(at)),
    )


def take_contributors(conn: sqlite3.Connection, page_id: int) -> list[int]:
    """마지막 저장 뒤 초안을 고친 사람들을 꺼내고 비운다 (저장할 때 감사 로그에 남긴다)."""
    row = conn.execute("SELECT contributors FROM page_collab WHERE page_id = ?", (page_id,)).fetchone()
    if row is None:
        return []
    conn.execute("UPDATE page_collab SET contributors = '[]' WHERE page_id = ?", (page_id,))
    return json.loads(row["contributors"])


def has_draft(conn: sqlite3.Connection, page_id: int) -> bool:
    """마지막 저장 뒤 누군가 고친 공동 초안이 있는가 (고친 사람 목록이 비어 있지 않다)."""
    row = conn.execute("SELECT contributors FROM page_collab WHERE page_id = ? AND state IS NOT NULL",
                       (page_id,)).fetchone()
    return row is not None and row["contributors"] != "[]"


class _UnixConnection(http.client.HTTPConnection):
    """유닉스 소켓으로 거는 HTTP 연결 (표준 라이브러리 http.client 는 TCP 만 연다)"""

    def __init__(self, path: str, timeout: float):
        super().__init__("127.0.0.1", timeout=timeout)
        self._path = path

    def connect(self) -> None:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(self.timeout)
        s.connect(self._path)
        self.sock = s


def collab_call(settings: Settings, method: str, path: str, *, body: bytes | None = None,
                headers: dict | None = None, timeout: float = 2.0) -> None:
    """동기화 서버를 부른다. 유닉스 소켓(settings.collab_sock)이 있으면 그것으로 — 127.0.0.1 포트는 같은 PC 의 다른 계정이
    먼저 잡을 수 있어 그쪽으로 collab.key 가 갔다 (보안 점검 4차 F3). 실패 · 2xx 가 아닌 응답은 OSError"""
    conn = (_UnixConnection(settings.collab_sock, timeout) if settings.collab_sock
            else http.client.HTTPConnection("127.0.0.1", settings.collab_port, timeout=timeout))
    try:
        conn.request(method, path, body=body, headers=headers or {})
        res = conn.getresponse()
        res.read()
        if not 200 <= res.status < 300:
            raise OSError(f"HTTP {res.status}")
    finally:
        conn.close()


def notify_reset(settings: Settings, secret: str, page_id: int) -> None:
    """동기화 서버에 '이 문서를 메모리에서 내리라' 고 알린다. 실패해도 epoch 검사가 옛 초안 저장을 막는다."""
    try:
        collab_call(settings, "POST", f"/reset?doc=page-{page_id}", headers={"x-collab-secret": secret})
    except OSError as exc:
        log.warning("collab reset notify failed for page %s: %s", page_id, exc)


def notify_kick_sessions(settings: Settings, secret: str | None, session_hashes: list[str]) -> None:
    """다른 기기 로그인에 밀려 끊긴 세션의 편집 연결을 끊으라고 알린다 (FR-158). 다시 붙으려 하면 인증이 SESSION_REPLACED 로 거절한다.
    알림이 실패해도 그 세션의 저장 · 보기는 API 가 막는다 — 남는 것은 열려 있던 연결의 초안 동기화뿐이다."""
    if not secret or not session_hashes:
        return
    body = json.dumps({"sessions": session_hashes}).encode()
    try:
        collab_call(settings, "POST", "/kick", body=body, timeout=5,
                    headers={"x-collab-secret": secret, "content-type": "application/json"})
    except OSError as exc:
        log.warning("collab kick notify failed for %s sessions: %s", len(session_hashes), exc)


def notify_kick(settings: Settings, secret: str, page_ids: list[int]) -> None:
    """프로젝트를 잠갔다 — 그 페이지들을 편집 중인 연결을 끊으라고 알린다 (초안은 버리지 않는다, FR-127).
    다시 붙으려 하면 인증(auth)이 잠금으로 거절한다. 알림이 실패해도 저장 · 보기는 잠금이 막는다."""
    if not page_ids:
        return
    body = json.dumps({"docs": [f"page-{i}" for i in page_ids]}).encode()
    try:
        collab_call(settings, "POST", "/kick", body=body, timeout=5,
                    headers={"x-collab-secret": secret, "content-type": "application/json"})
    except OSError as exc:
        log.warning("collab kick notify failed for %s pages: %s", len(page_ids), exc)


# ---------- 내부 API (동기화 서버 전용) ----------

class AuthBody(BaseModel):
    page_id: int
    cookie: str = ""
    origin: str | None = None
    host: str | None = None
    client_ip: str | None = None  # nginx 가 넣은 접속 주소 (X-Forwarded-For). 동기화 서버가 그대로 넘긴다
    proxy: str | None = None  # nginx 가 붙인 표 (X-Wiki-Proxy) — 맞을 때만 client_ip 를 믿는다 (보안 점검 F38)


@router.post("/auth", dependencies=[Depends(_require_secret)])
def auth(body: AuthBody, request: Request, conn: sqlite3.Connection = Depends(get_conn),
         at: datetime = Depends(now)):
    """WebSocket 연결을 받아도 되는지. 브라우저가 보낸 쿠키 · Origin 을 동기화 서버가 그대로 넘긴다."""
    if not origin_allowed(body.origin, body.host, request.app.state.settings.allowed_origins):
        raise ApiError(403, "ORIGIN_REJECTED", "허용되지 않은 출처의 요청입니다.")
    _check_ip(request, proxy_trust.forwarded_ip(body.client_ip, body.proxy))
    try:
        jar = SimpleCookie(body.cookie)
    except CookieError:
        jar = SimpleCookie()
    sid = jar[COOKIE_NAME].value if COOKIE_NAME in jar else None
    user = load_sid(conn, sid, at)  # 연결도 사용으로 본다 (미사용 시간 갱신)
    if user.must_change_password:
        raise ApiError(403, "PASSWORD_CHANGE_REQUIRED", "비밀번호를 먼저 변경해야 합니다.")
    page = pages_api.load_page(conn, body.page_id, viewer=user)  # 남의 개인 스페이스면 404 (FR-145)
    if not can_edit(conn, user, page):
        raise ApiError(403, "FORBIDDEN", "이 페이지를 편집할 권한이 없습니다.")
    # session: 동기화 서버가 연결마다 기억한다 — 이 세션이 다른 기기 로그인에 밀리면 그 연결만 골라 끊는다 (FR-158)
    return {"user_id": user.id, "login_id": user.login_id, "display_name": user.display_name, "session": user.session_hash}


def _check_ip(request: Request, ip: str | None) -> None:
    """접속 차단(FR-165)을 편집 연결에도 건다. 이 요청은 동기화 서버(127.0.0.1)가 보내므로 미들웨어는 '이 PC' 로 보고 통과시킨다
    — 브라우저의 주소는 동기화 서버가 넘겨 준 값으로 따로 본다. 값이 없으면(nginx 를 거치지 않은 이 PC 의 연결) 보지 않는다."""
    if ip is None:
        return
    if not request.app.state.ip_gate.check(ip.split(",")[-1].strip()[:64]).allowed:
        raise ApiError(403, "IP_BLOCKED", "접속할 수 없는 주소입니다.")


class RecheckItem(BaseModel):
    page_id: int
    session: str
    client_ip: str | None = None


class RecheckBody(BaseModel):
    items: list[RecheckItem] = Field(max_length=COLLAB_RECHECK_MAX)


@router.post("/recheck", dependencies=[Depends(_require_secret)])
def recheck(body: RecheckBody, request: Request, conn: sqlite3.Connection = Depends(get_conn),
            at: datetime = Depends(now)):
    """열려 있는 편집 연결을 계속 두어도 되는지 (동기화 서버가 주기적으로 묻는다). 끊어야 할 것의 순번을 돌려준다.
    연결할 때 한 번만 확인하면 그 뒤 로그아웃 · 세션 만료 · 계정 잠금/삭제 · 편집 권한 회수 · 개인 스페이스로 옮김 · 접속 차단이
    열린 연결에 닿지 않는다. 세션을 연장하지 않는다 (touch=False) — 연결만 열어 두어 미사용 로그아웃을 피하지 못하게."""
    close: list[int] = []
    for i, item in enumerate(body.items):
        try:
            _check_ip(request, item.client_ip)
            user = load_hash(conn, item.session, at, touch=False)
            if user.must_change_password:
                raise ApiError(403, "PASSWORD_CHANGE_REQUIRED", "비밀번호를 먼저 변경해야 합니다.")
            page = pages_api.load_page(conn, item.page_id, viewer=user)
            if not can_edit(conn, user, page):
                raise ApiError(403, "FORBIDDEN", "이 페이지를 편집할 권한이 없습니다.")
        except ApiError:
            close.append(i)
    return {"close": close}


@router.get("/{page_id}/state", dependencies=[Depends(_require_secret)])
def get_state(page_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    pages_api.load_page(conn, page_id, viewer=None)  # 동기화 서버 (내부 비밀값으로 확인됨)
    row = conn.execute("SELECT epoch, state FROM page_collab WHERE page_id = ?", (page_id,)).fetchone()
    if row is None:
        return {"epoch": 0, "state": None}
    state = base64.b64encode(row["state"]).decode() if row["state"] is not None else None
    return {"epoch": row["epoch"], "state": state}


@router.get("/{page_id}/latest", dependencies=[Depends(_require_secret)])
def latest_version(page_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    """마지막 버전 번호와 만든 사람 — 동기화 서버가 'saved:N' 알림이 진짜인지 확인한다
    (편집 권한자가 번호를 지어내 다른 편집자의 저장 기준 버전을 바꾸지 못하게, 2026-12-07 보안 점검 L12)"""
    pages_api.load_page(conn, page_id, include_locked=True, viewer=None)
    row = conn.execute("SELECT version_no, created_by FROM page_versions WHERE page_id = ? ORDER BY version_no DESC LIMIT 1",
                       (page_id,)).fetchone()
    return {"version": row["version_no"] if row else 0, "by": row["created_by"] if row else None}


@router.get("/{page_id}/saved", dependencies=[Depends(_require_secret)])
def saved_version(page_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    """마지막 저장 버전의 제목 · 본문(JSON) — 동기화 서버가 '채우기' 가 저장본 그대로였는지 대조한다 (보안 점검 F25)"""
    p = pages_api.load_page(conn, page_id, include_locked=True, viewer=None)
    row = conn.execute("SELECT title, body_json FROM page_versions WHERE id = ?", (p["current_version_id"],)).fetchone()
    return {"title": row["title"] if row else "", "body": json.loads(row["body_json"]) if row else None}


class StateBody(BaseModel):
    epoch: int
    state: str  # base64 Yjs update
    contributors: list[int] = []


@router.put("/{page_id}/state", dependencies=[Depends(_require_secret)])
def put_state(page_id: int, body: StateBody, conn: sqlite3.Connection = Depends(get_conn),
              at: datetime = Depends(now)):
    if len(body.state) > COLLAB_STATE_MAX_BYTES * 4 // 3 + 4:
        raise ApiError(413, "DRAFT_TOO_LARGE", "초안이 너무 큽니다.")
    data = base64.b64decode(body.state, validate=True)
    with tx(conn):
        # 휴지통에 간 페이지면 404 — 동기화 서버가 연결을 끊는다. 프로젝트가 잠겨 있어도 맡기는 것은 받는다:
        # 잠글 때 연결을 끊으면 동기화 서버가 메모리의 초안을 맡기는데, 거절하면 그 초안을 잃는다 (FR-127)
        pages_api.load_page(conn, page_id, include_locked=True, viewer=None)
        row = conn.execute("SELECT epoch, contributors FROM page_collab WHERE page_id = ?", (page_id,)).fetchone()
        current = row["epoch"] if row else 0
        if body.epoch != current:
            raise ApiError(409, "DRAFT_RESET", "초안이 버려졌거나 되돌려졌습니다.", {"epoch": current})
        who = sorted(set(json.loads(row["contributors"]) if row else []) | set(body.contributors))
        conn.execute(
            """INSERT INTO page_collab (page_id, epoch, state, contributors, updated_at) VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(page_id) DO UPDATE SET state = excluded.state, contributors = excluded.contributors,
                                                  updated_at = excluded.updated_at""",
            (page_id, current, data, json.dumps(who), iso(at)),
        )
    return {"ok": True}
