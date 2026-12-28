"""최초 설정 · 로그인 API (docs/design/05. API 명세.md §2-1 · 2-2)."""

from __future__ import annotations

import logging
import re
import sqlite3
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

from . import account_policy, audit, dormant, i18n, sessions, setup_token
from .db import connect, iso, parse_iso, tx
from .deps import client_ip, get_conn, now
from .errors import ApiError
from .password_transport import Envelope
from .passwords import check_password_rule, hasher, version_of
from .pwned_check import BreachCheckError
from .policy import ADMIN_RESET_WATCH, LOGIN_FAIL_LOG_SECONDS, LOGIN_FAIL_MIN_SECONDS, LOGIN_PARALLEL_MAX
from .policy import (
    LOGIN_MAX_FAILURES,
    LOGIN_THROTTLE_FIRST,
    LOGIN_THROTTLE_MAX,
    PASSWORD_MAX_LENGTH,
    PASSWORD_MIN_LENGTH,
    SESSION_IDLE_TIMEOUT,
)
from .sessions import CurrentUser, any_user

log = logging.getLogger("wiki.auth")
router = APIRouter(prefix="/api")


def _open(request: Request, env: Envelope, purpose: str) -> dict[str, str]:
    """비밀번호 봉투를 연다 (FR-134). 평문 비밀번호는 받지 않는다. 로그인 전 요청 — 부르는 쪽이 먼저 주소별 상한을 본다"""
    return request.app.state.password_transport.open(env, purpose)


def open_for_user(request: Request, env: Envelope, purpose: str, user: CurrentUser, at: datetime) -> dict[str, str]:
    """로그인한 사용자의 봉투(비밀번호 변경 · 본인 재확인)를 연다. 사용자별 상한을 먼저 본다 — 쓰레기 봉투를 쏟아부어
    쓴 challenge 표를 채우지 못하게 (보안 점검 F1). 봉투를 여는 모든 로그인 후 경로가 이 함수를 부른다"""
    _throttle(request, at, "envelope_user_throttle", f"user:{user.id}")
    return _open(request, env, purpose)


def _throttle(request: Request, at: datetime, which: str, key: str | None = None) -> None:
    """로그인 전에 부를 수 있는 요청의 상한. key 가 없으면 접속 주소별. 넘으면 429 — 봉투를 열거나 해시를 돌리기 전에 거절한다."""
    if not getattr(request.app.state, which).allow(key or client_ip(request), at):
        raise ApiError(429, "TOO_MANY_REQUESTS", "요청이 너무 많습니다. 잠시 뒤 다시 시도하세요.")


def _login_throttle(request: Request, at: datetime, login_id: str) -> None:
    """로그인 요청 상한 — 주소 + 아이디별(한 계정을 맞혀 보는 속도)과 주소별 받침 (보안 점검 2차 F12).
    예전에는 주소별 하나뿐이라, 사무실 · VPN 처럼 한 주소를 같이 쓰는 사람 하나가 분당 60번을 채우면 모두가 로그인하지 못했다."""
    _throttle(request, at, "login_id_throttle", f"{client_ip(request)}|{login_id.strip().lower()[:64]}")


@router.get("/auth/password-key")
def password_key(request: Request, v: str = ""):
    """비밀번호 봉투용 공개 키 + 일회용 challenge (공개 — 로그인 전에 쓴다, FR-134).
    v — 화면이 만들 줄 아는 판 번호들 (쉼표로, 예: "1,2"). 서버도 아는 가장 높은 판의 키를 준다 (알고리즘 교체 중에도 로그인되게)"""
    # 발급 횟수에 상한을 두지 않는다 — challenge 는 서명한 값이라 서버가 기억하지 않고, 남이 많이 받아 가도 누구의 로그인도
    # 밀어내지 못한다. 예전의 주소별 상한(분당 120)은 같은 주소를 쓰는 사람 하나가 모두의 로그인을 막게 했다 (보안 점검 2차 F12)
    versions = [int(x) for x in v.split(",")[:8] if x.strip().isdigit() and len(x.strip()) <= 3]
    return request.app.state.password_transport.issue(versions)


LOGIN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}$")
DISPLAY_NAME_MAX = 50


# 쓸 수 없는 아이디 (2026-11-20 요청자 결정). 숫자 · . _ - 를 빼고 비교한다 — admin001 · root-1 · sys.admin 도 막는다.
# 예약어로 시작하면 뒤가 무엇이든 막는다 (admin.kim · rooted · users · testa). 새 계정을 만들 때만 본다 — 이미 있는 계정의 로그인은 막지 않는다
RESERVED_LOGIN_IDS = frozenset({
    "admin", "administrator", "root", "system", "sysadmin", "superuser", "owner", "primaryowner", "member",
    "guest", "anonymous", "test", "user", "support", "security", "operator", "manager", "webmaster",
})
_RESERVED_PREFIXES = tuple(RESERVED_LOGIN_IDS)
_RESERVED_STRIP_RE = re.compile(r"[0-9._-]")


def is_reserved_login_id(login_id: str) -> bool:
    core = _RESERVED_STRIP_RE.sub("", login_id)
    return core.startswith(_RESERVED_PREFIXES)


def _check_login_id(login_id: str) -> None:
    if not LOGIN_ID_RE.fullmatch(login_id):
        raise ApiError(400, "INVALID_LOGIN_ID",
                       "아이디는 영소문자 · 숫자 · . _ - 로 3~32자이며 영소문자나 숫자로 시작해야 합니다.")
    if is_reserved_login_id(login_id):
        raise ApiError(400, "RESERVED_LOGIN_ID",
                       "쓸 수 없는 아이디입니다 (admin · root · system 등 예약어와 그 변형).")


def _check_display_name(name: str) -> str:
    name = name.strip()
    if not (1 <= len(name) <= DISPLAY_NAME_MAX):
        raise ApiError(400, "INVALID_DISPLAY_NAME", "이름은 1~{max}자여야 합니다.", params={"max": DISPLAY_NAME_MAX})
    return name


def _check_password(conn: sqlite3.Connection, password: str) -> None:
    from .system_api import get_setting  # system_api 가 auth_api 를 불러오므로 위에서 불러오면 순환한다
    try:
        violations = check_password_rule(password, breach_check=get_setting(conn, "password_breach_check") == "on")
    except BreachCheckError:
        log.warning("유출 비밀번호 확인 실패 — HIBP 에 접속하지 못했다")
        raise ApiError(503, "PASSWORD_BREACH_CHECK_FAILED",
                       "유출된 비밀번호인지 확인하지 못했습니다. 잠시 뒤 다시 시도하세요. 계속되면 관리자에게 알려 주세요.") from None
    if violations == ["BREACHED"]:  # 규칙은 맞지만 유출된 적 있다 — 무엇을 바꿔야 하는지 따로 알린다
        raise ApiError(400, "PASSWORD_BREACHED", "유출된 적 있는 비밀번호라 쓸 수 없습니다. 다른 비밀번호를 고르세요.")
    if violations:
        raise ApiError(400, "PASSWORD_RULE", "비밀번호가 규칙에 맞지 않습니다.", {"violations": violations})


def _me(user_row: sqlite3.Row | CurrentUser) -> dict:
    if isinstance(user_row, sqlite3.Row):
        get = lambda k: user_row[k]  # noqa: E731
        breached = bool(user_row["password_breached_at"])
    else:
        get = lambda k: getattr(user_row, k)  # noqa: E731
        breached = user_row.password_breached
    return {
        "id": get("id"),
        "login_id": get("login_id"),
        "display_name": get("display_name"),
        "role": get("role"),
        "must_change_password": bool(get("must_change_password")) or breached,  # 유출로 확인돼도 바꾸기 전에는 막는다
        "password_breached": breached,  # 바꿔야 하는 까닭이 유출이다 — 화면이 안내 문구를 고른다
        "locale": get("locale"),  # 고른 화면 언어 (schema_036). None 이면 고른 적 없음
    }


# ---------- 관리자 임시 비밀번호 발급 뒤 개인 스페이스 열람 알림 (보안 점검 2차 F17) ----------

@router.get("/auth/reset-views")
def reset_views(user: CurrentUser = Depends(any_user), conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    """관리자가 내 임시 비밀번호를 발급한 뒤, 내 계정으로 내 개인 스페이스 페이지가 열린 기록 (pages_api._audit_private_view).
    그 임시 비밀번호를 받은 관리자가 나인 척 로그인해 열었을 수 있다 — 화면이 로그인 뒤 알린다. 내가 연 것도 함께 나온다.
    페이지 제목은 내보내지 않는다 (개수 · 시각 · 접속 주소만)."""
    row = conn.execute("SELECT admin_reset_at FROM users WHERE id = ?", (user.id,)).fetchone()
    reset_at = row["admin_reset_at"] if row else None
    if not reset_at or parse_iso(reset_at) + ADMIN_RESET_WATCH <= at:
        return {"reset_at": None, "views": []}
    rows = conn.execute(
        """SELECT MIN(at) AS at, client_ip, COUNT(*) AS n FROM audit_logs
           WHERE action = 'page.view_after_reset' AND actor_user_id = ? AND at >= ?
           GROUP BY substr(at, 1, 13), client_ip ORDER BY MIN(at) LIMIT 50""", (user.id, reset_at)).fetchall()
    return {"reset_at": reset_at, "views": [{"at": r["at"], "ip": r["client_ip"], "count": r["n"]} for r in rows]}


# ---------- 비밀번호 규칙 안내 ----------

@router.get("/auth/password-policy")
def password_policy():
    """화면 안내용. 화면이 규칙 값을 따로 들고 있지 않게 서버 값을 내려준다. 판정은 언제나 서버."""
    return {
        "min_length": PASSWORD_MIN_LENGTH,
        "max_length": PASSWORD_MAX_LENGTH,
        "requires": ["LOWER", "UPPER", "DIGIT", "SPECIAL"],
        "forbids": ["WHITESPACE"],
    }


# ---------- 최초 설정 ----------

@router.get("/setup/status")
def setup_status(request: Request, conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    if not setup_token.needs_setup(conn):
        return {"needs_setup": False, "token_expires_at": None}
    row = setup_token.active_token(conn, at)
    return {"needs_setup": True, "token_expires_at": row["expires_at"] if row else None}


@router.post("/setup/token")
def setup_issue_token(request: Request, conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    expires = setup_token.ensure_token(conn, at, request.app.state.console)
    if expires is None:
        raise ApiError(409, "ALREADY_SET_UP", "이미 설정이 끝났습니다.")
    return {"token_expires_at": iso(expires)}


class SetupBody(BaseModel):
    password_envelope: Envelope  # {token, login_id, display_name, password} 를 담은 봉투 (FR-134)


@router.post("/setup")
def setup_complete(
    body: SetupBody, request: Request, response: Response,
    conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now),
):
    _throttle(request, at, "login_throttle")
    # 설정이 끝난 뒤에는 봉투 열기 · 유출 조회 · 해시까지 가지 않는다 (로그인 없이 부를 수 있는 요청이다)
    if not setup_token.needs_setup(conn):
        raise ApiError(409, "ALREADY_SET_UP", "이미 설정이 끝났습니다.")
    data = _open(request, body.password_envelope, "setup")
    login_id = data["login_id"].strip().lower()
    _check_login_id(login_id)
    name = _check_display_name(data["display_name"])
    password = data["password"]
    _check_password(conn, password)
    ip = client_ip(request)
    with _admit():  # 로그인과 같은 동시 처리 상한 (보안 점검 2차 F3)
        password_hash = hasher.hash(password)  # 트랜잭션 밖에서 (느린 연산)

    with tx(conn):
        if not setup_token.needs_setup(conn):
            result = "already"
        else:
            result = setup_token.check_and_consume(conn, data["token"], at, ip)
        if result == "ok":
            cur = conn.execute(
                """INSERT INTO users (login_id, display_name, role, password_hash, created_at, password_changed_at)
                   VALUES (?, ?, 'primary-owner', ?, ?, ?)""",
                (login_id, name, password_hash, iso(at), iso(at)),
            )
            uid = cur.lastrowid
            audit.append(conn, at=at, action="setup.complete", actor_user_id=uid, actor_login_id=login_id,
                         target_type="user", target_id=uid, detail={"role": "primary-owner"}, client_ip=ip)
            sid = sessions.create(conn, uid, at, ip)
            conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (iso(at), uid))  # 장기 미사용 표시 (FR-86-1)
            audit.append(conn, at=at, action="auth.login", actor_user_id=uid, actor_login_id=login_id,
                         target_type="user", target_id=uid, client_ip=ip)

    # 실패 횟수 기록은 커밋된 뒤에 오류를 알린다
    if result == "already":
        raise ApiError(409, "ALREADY_SET_UP", "이미 설정이 끝났습니다.")
    if result == "no_token":
        raise ApiError(400, "SETUP_TOKEN_EXPIRED", "유효한 설정 토큰이 없습니다. 새 토큰을 발급하세요.")
    if result == "invalid":
        raise ApiError(400, "SETUP_TOKEN_INVALID", "설정 토큰이 맞지 않습니다.")

    sessions.set_cookie(request, response, sid)
    row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    return _me(row)


# ---------- 로그인 ----------

# 실패 횟수는 비밀번호를 확인하기 **전에** 1 올려 둔다 (시도 예약). 성공하면 0 으로 되돌린다.
# 확인 뒤에 올리면, 동시에 들어온 요청들이 모두 옛 횟수를 보고 확인을 통과해 상한이 무력해진다.
# 예약 · 기록은 쓰기 트랜잭션(BEGIN IMMEDIATE) 안에서 읽고 쓰므로 동시 요청끼리 겹치지 않는다.
#
# primary-owner 는 잠그지 않는다 (FR-68-2). 남이 잠그면 서버 CLI 로만 풀 수 있어서다.
# 대신 상한에 닿는 시도부터는 예약할 때 다음 시도 가능 시각을 함께 정한다 — 그때까지는 비밀번호를 확인하지 않는다.

TEMP_EXPIRED_MESSAGE = "임시 비밀번호가 만료되었습니다. 관리자에게 다시 발급받으세요."


def temp_password_expired(row, at: datetime) -> bool:
    """임시 비밀번호를 아직 안 바꿨고 만료가 지났나 (FR-64). 만료 시각이 없으면 예전 고정 초기 비밀번호 — 만료로 본다."""
    if not row["must_change_password"]:
        return False
    exp = row["temp_password_expires_at"]
    return exp is None or parse_iso(exp) <= at


# 로그인 없이 부르는 해시 요청(로그인 · 첫 설정)을 동시에 몇 개까지 받을지 (보안 점검 2차 F3).
# 해시는 passwords 의 슬롯(PASSWORD_HASH_PARALLEL)에서 줄을 서는데, 줄 선 요청은 공용 작업 스레드를 쥔 채 기다린다.
# 여러 주소에서 로그인을 쏟아부으면 그 줄이 스레드를 모두 채워 로그인한 사용자의 요청까지 멈췄다.
# 그래서 이 수를 넘는 요청은 줄 세우지 않고 바로 503 으로 돌려보낸다 — 실패 횟수 · 감사 기록 전에 거른다.
_login_gate = threading.BoundedSemaphore(LOGIN_PARALLEL_MAX)
BUSY_MESSAGE = "로그인 요청이 몰려 있습니다. 잠시 후 다시 시도하세요."


@contextmanager
def _admit():
    if not _login_gate.acquire(blocking=False):
        raise ApiError(503, "SERVER_BUSY", BUSY_MESSAGE)
    try:
        yield
    finally:
        _login_gate.release()


# 로그인 없이 보낸 실패의 감사 기록을 묶는다 (보안 점검 2차 F18). 감사 로그는 지울 수 없어, 없는 아이디 · 잠긴 계정에
# 분당 수십 번씩 보내면 DB 와 백업이 끝없이 커졌다. 같은 주소 · 같은 까닭은 LOGIN_FAIL_LOG_SECONDS 에 한 줄만 쓰고,
# 그사이 건너뛴 수를 다음 줄의 merged 에 적는다. 있는 계정의 틀린 비밀번호(bad_password)는 묶지 않는다 — 잠금으로 이어지는 기록이다
class _FailLog:
    def __init__(self) -> None:
        self._seen: OrderedDict[tuple[str, str], list] = OrderedDict()  # (주소, 까닭) → [마지막으로 쓴 때(monotonic), 건너뛴 수]
        self._lock = threading.Lock()

    def take(self, ip: str | None, reason: str) -> int | None:
        """이번에 쓸 차례면 그동안 건너뛴 수(0 이상), 건너뛸 차례면 None"""
        key, now_ = (ip or "-", reason), time.monotonic()
        with self._lock:
            slot = self._seen.get(key)
            if slot is not None and now_ - slot[0] < LOGIN_FAIL_LOG_SECONDS:
                slot[1] += 1
                return None
            merged = slot[1] if slot is not None else 0
            self._seen[key] = [now_, 0]
            self._seen.move_to_end(key)
            while len(self._seen) > _FAIL_LOG_KEYS:
                self._seen.popitem(last=False)
            return merged


_FAIL_LOG_KEYS = 50_000


def _audit_unauth_fail(request: Request, conn: sqlite3.Connection, at: datetime, ip: str | None, detail: dict, **actor) -> None:
    log_ = getattr(request.app.state, "login_fail_log", None)
    if log_ is None:  # 서버(app)마다 하나 — 메모리에만 둔다. 다시 띄우면 비워진다
        log_ = request.app.state.login_fail_log = _FailLog()
    merged = log_.take(ip, f'{detail["reason"]}|{actor.get("actor_user_id", "")}')  # 있는 계정은 계정마다 따로 묶는다
    if merged is None:
        return
    with tx(conn):
        audit.append(conn, at=at, action="auth.login_fail", detail=detail | ({"merged": merged} if merged else {}),
                     client_ip=ip, **actor)


# 계정 종류나 존재 여부가 드러나지 않게 모든 경우에 같은 문구를 쓴다. 일반 계정의 잠금은 시간이 지나도 풀리지 않는다
# 로그인 실패는 잠김 · 대기도 같은 문구다 (잠김을 드러내지 않는다 — 보안 점검 2차 F1). 그래서 관리자 안내를 함께 둔다
LOGIN_FAILED_MESSAGE = "아이디 또는 비밀번호가 틀렸습니다. 맞게 입력해도 계속 안 되면 관리자에게 문의하세요."
LOCKED_MESSAGE = "계정이 잠겼거나 로그인이 제한되었습니다. 다시 시도해도 안 되면 관리자에게 잠금 해제를 요청하세요."


def _throttle_delay(failed: int) -> timedelta:
    return min(LOGIN_THROTTLE_FIRST * 2 ** (failed - LOGIN_MAX_FAILURES), LOGIN_THROTTLE_MAX)


def _reserve_attempt(conn: sqlite3.Connection, user_id: int, at: datetime) -> str:
    """'ok' · 'locked' · 'busy'(진행 중인 시도만으로 상한에 닿음) · 'wait'(primary-owner 대기 중) 중 하나."""
    with tx(conn):
        row = conn.execute(
            "SELECT role, failed_login_count, locked_at, login_retry_after FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if row["locked_at"]:
            return "locked"
        failed = row["failed_login_count"] + 1
        if row["role"] == "primary-owner":
            if row["login_retry_after"] and parse_iso(row["login_retry_after"]) > at:
                return "wait"
            retry = iso(at + _throttle_delay(failed)) if failed >= LOGIN_MAX_FAILURES else None
            conn.execute("UPDATE users SET failed_login_count = ?, login_retry_after = ? WHERE id = ?",
                         (failed, retry, user_id))
            return "ok"
        if row["failed_login_count"] >= LOGIN_MAX_FAILURES:
            return "busy"
        conn.execute("UPDATE users SET failed_login_count = failed_login_count + 1 WHERE id = ?", (user_id,))
    return "ok"


def _record_failure(conn: sqlite3.Connection, user_id: int, login_id: str, at: datetime,
                    ip: str | None, action: str) -> bool:
    """예약해 둔 시도가 틀렸다. 잠겼거나(primary-owner 는 대기에 들어갔으면) True."""
    with tx(conn):
        row = conn.execute(
            "SELECT role, failed_login_count, locked_at, login_retry_after FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        failed = row["failed_login_count"]
        audit.append(conn, at=at, action=action, actor_user_id=user_id, actor_login_id=login_id,
                     detail={"reason": "bad_password", "failed_count": failed}, client_ip=ip)
        if row["locked_at"]:
            return True
        if failed < LOGIN_MAX_FAILURES:
            return False
        if row["role"] == "primary-owner":
            audit.append(conn, at=at, action="auth.throttle", target_type="user", target_id=user_id,
                         detail={"retry_after": row["login_retry_after"]}, client_ip=ip)
            return True
        conn.execute("UPDATE users SET locked_at = ?, lock_reason = 'too_many_failures' WHERE id = ?", (iso(at), user_id))
        audit.append(conn, at=at, action="auth.lock", target_type="user", target_id=user_id,
                     detail={"reason": "too_many_failures"}, client_ip=ip)
    return True


def _verify(stored_hash: str, password: str) -> bool:
    """비밀번호 확인. 확인 중 예외가 나도 '틀림' 으로 본다 (보안 점검 F2).

    _reserve_attempt 가 실패 횟수를 이미 올린 뒤라, 예외가 그대로 나가면 _record_failure(감사 기록 · 잠금)가
    돌지 않아 횟수만 오르고 잠금 · 감사 기록이 없는 계정이 된다. 로그에는 예외 종류만 남긴다 —
    예외 문구에 비밀번호 글자가 들어갈 수 있다.
    """
    try:
        return hasher.verify(stored_hash, password)
    except Exception as e:  # noqa: BLE001 — 어떤 예외든 실패 기록을 건너뛰게 두지 않는다
        log.error("비밀번호 확인 중 예외 — 틀린 비밀번호로 처리했다 (%s)", type(e).__name__)
        return False


def _dummy_verify(password: str) -> None:
    """응답 시간 맞추기. 여기서 예외가 나도 뒤의 감사 기록을 건너뛰지 않게 한다 (보안 점검 F2)."""
    try:
        hasher.dummy_verify(password)
    except Exception as e:  # noqa: BLE001
        log.error("시간 맞추기 확인 중 예외 — 무시했다 (%s)", type(e).__name__)


def _reset_failures(conn: sqlite3.Connection, user_id: int) -> None:
    conn.execute("UPDATE users SET failed_login_count = 0, login_retry_after = NULL WHERE id = ?", (user_id,))


class LoginBody(BaseModel):
    password_envelope: Envelope  # {login_id, password} 를 담은 봉투 (FR-134) — 아이디도 평문으로 보내지 않는다


@router.post("/auth/login")
def login(
    body: LoginBody, request: Request, response: Response,
    conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now),
):
    # 아이디는 봉투 안에 있다 — 주소별 상한을 먼저 보고(봉투를 열기 전에), 연 뒤 주소 + 아이디별 상한을 본다
    _throttle(request, at, "login_throttle")
    # 로그인 challenge 는 비밀번호가 맞았을 때만 쓴 것으로 기록한다 (보안 점검 F1 남은 부분, 2026-12-17) — 쓰레기 봉투 ·
    # 틀린 비밀번호는 표에 자리를 차지하지 않아, 주소를 많이 가진 공격자도 표를 채워 모두의 로그인을 503 으로 만들 수 없다.
    # 틀린 봉투를 다시 보내면 같은 '틀림' 이 한 번 더 기록될 뿐이다 (비밀번호를 바꿔 넣을 수는 없다)
    transport = request.app.state.password_transport
    data = transport.open(body.password_envelope, "login", consume=False)
    started = time.monotonic()
    try:
        _login_throttle(request, at, data["login_id"])
        with _admit():
            return _login(data, request, response, conn, at, lambda: transport.consume(body.password_envelope, "login"))
    except ApiError as e:
        transport.refuse(body.password_envelope)  # 거절한 봉투도 다시 쓰지 못하게 (6차 F19)
        if e.code == "LOGIN_FAILED":
            _fail_floor(started)
        raise


# 실패 응답 시간을 맞추느라 동시에 기다리는 요청 수. 넘으면 기다리지 않는다 — 기다림이 요청 처리 스레드를 다 붙잡지 않게
_fail_floor_slots = threading.BoundedSemaphore(16)


def _fail_floor(started: float) -> None:
    """로그인 실패는 LOGIN_FAIL_MIN_SECONDS 보다 일찍 답하지 않는다 — 있는 아이디만 DB 쓰기를 더 해 응답 시간으로 아이디가
    있는지 알 수 있었다 (6차 F37). 기다리는 동안 로그인 자리(_admit)는 이미 내놓았다"""
    left = started + LOGIN_FAIL_MIN_SECONDS - time.monotonic()
    if left > 0 and _fail_floor_slots.acquire(blocking=False):
        try:
            time.sleep(left)
        finally:
            _fail_floor_slots.release()


def _login(data: dict[str, str], request: Request, response: Response, conn: sqlite3.Connection, at: datetime,
           consume):
    password = data["password"]
    login_id = data["login_id"].strip().lower()
    ip = client_ip(request)
    row = None
    if LOGIN_ID_RE.fullmatch(login_id):  # 형식이 틀리면 DB 를 볼 것도 없다
        row = conn.execute(
            "SELECT * FROM users WHERE login_id = ? AND deleted_at IS NULL", (login_id,)
        ).fetchone()

    # 비밀번호가 틀리면 어떤 경우든 같은 응답(401 LOGIN_FAILED)이다 (보안 점검 F5, 2026-12-08 요청자 결정) —
    # 없는 아이디 · 상한 전 · 상한에 닿은 시도 · 이미 잠긴 계정(관리자 · 연속 실패 · 장기 미사용) · primary-owner 대기.
    # 잠긴 계정 · primary-owner 대기 중에는 비밀번호를 아예 확인하지 않고 맞아도 '틀림' 으로 답한다 (대기: 2026-12-08,
    # 잠김: 2026-12-10 요청자 결정, 보안 점검 2차 F1). 잠긴 계정은 실패 횟수를 세지 않으므로, 확인해 주면 공격자가
    # 주소별 상한(login_throttle) 속도로 무제한 맞혀 보고 '맞혔다'(423)를 알 수 있었다. 본인은 '잠김' 안내를 못 보고
    # 관리자에게 물어야 한다. 해시 계산은 어느 길이든 한 번이다 (응답 시간으로 구분되지 않게).
    if row is None:
        _dummy_verify(password)  # 아이디가 없어도 같은 시간이 걸리게 한다
        # 입력한 아이디는 남기지 않는다 — 아이디 칸에 비밀번호를 잘못 친 경우 그대로 감사 로그에 박힌다
        _audit_unauth_fail(request, conn, at, ip, {"reason": "unknown_user"})
        # 없는 아이디는 언제나 '틀림' 이다. 있는 아이디도 비밀번호가 틀리면 '틀림' 이라 횟수로 흉내 낼 필요가 없다
        # (예전 unknown_logins 의 '5번째에 잠김' 흉내는 쓰지 않는다 — 보안 점검 F29)
        raise ApiError(401, "LOGIN_FAILED", LOGIN_FAILED_MESSAGE)

    uid = row["id"]
    if dormant.should_lock(row, at, account_policy.period(conn, "dormant_lock_days")):  # 주기 작업이 돌기 전이어도 장기 미사용이면 여기서 잠근다 (FR-86-2)
        with tx(conn):
            dormant.lock(conn, row, at, ip)
    reserved = _reserve_attempt(conn, uid, at)
    if reserved != "ok":
        # busy: 진행 중인 시도만으로 상한에 닿았다. wait: primary-owner 대기 중. locked: 잠긴 계정.
        # 셋 다 비밀번호를 확인하지 않는다 (위 주석) — 시간만 맞추고 '틀림' 으로 답한다. password_ok 는 확인하지 않았다는 뜻의 None
        _dummy_verify(password)
        _audit_unauth_fail(request, conn, at, ip, {"reason": reserved, "password_ok": None}, actor_user_id=uid, actor_login_id=login_id)
        raise ApiError(401, "LOGIN_FAILED", LOGIN_FAILED_MESSAGE)

    if not _verify(row["password_hash"], password):
        # 이번 시도로 잠기거나 대기에 들어가도 응답은 '틀림' 이다 — 잠김은 다음에 맞혔을 때 알려 준다
        _record_failure(conn, uid, login_id, at, ip, "auth.login_fail")
        raise ApiError(401, "LOGIN_FAILED", LOGIN_FAILED_MESSAGE)
    consume()  # 맞힌 봉투는 여기서 끝 — 같은 봉투가 동시에 와도 하나만 지나간다
    if temp_password_expired(row, at):
        # 비밀번호는 맞혔다 — 실패 횟수는 올리지 않는다. 맞힌 뒤에만 알려 주므로 만료 여부가 남에게 드러나지 않는다
        with tx(conn):
            _reset_failures(conn, uid)
            audit.append(conn, at=at, action="auth.login_fail", actor_user_id=uid, actor_login_id=login_id,
                         detail={"reason": "temp_password_expired"}, client_ip=ip)
        raise ApiError(401, "TEMP_PASSWORD_EXPIRED", TEMP_EXPIRED_MESSAGE)
    breached = _breached_at_login(conn, uid, password)  # 트랜잭션 밖 (외부 조회)
    # 옛 페퍼 버전 · 페퍼 도입 전 해시면 지금 키로 다시 해시한다 (FR-135). 평문 비밀번호가 있는 지금만 할 수 있다
    rehash = hasher.hash(password) if hasher.needs_rehash(row["password_hash"]) else None  # 트랜잭션 밖 (느린 연산)

    replaced: list[str] = []
    with tx(conn):
        # 확인하는 사이 다른 요청이 잠그거나 지우거나 비밀번호를 바꿨을 수 있다
        now_row = conn.execute("SELECT locked_at, deleted_at, password_hash FROM users WHERE id = ?", (uid,)).fetchone()
        if now_row["locked_at"] or now_row["deleted_at"]:
            locked = True
        elif now_row["password_hash"] != row["password_hash"]:
            # 확인하는 사이 비밀번호가 바뀌었다 (관리자 초기화 · 본인 변경) — 옛 비밀번호로 들이지 않는다
            locked = True
            audit.append(conn, at=at, action="auth.login_fail", actor_user_id=uid, actor_login_id=login_id,
                         detail={"reason": "password_changed"}, client_ip=ip)
        else:
            locked = False
            _reset_failures(conn, uid)
            if rehash is not None:
                # 확인한 해시가 그사이 바뀌지 않았을 때만 (동시에 비밀번호를 바꿨으면 그쪽이 이긴다)
                cur = conn.execute("UPDATE users SET password_hash = ? WHERE id = ? AND password_hash = ?",
                                   (rehash, uid, row["password_hash"]))
                if cur.rowcount:
                    audit.append(conn, at=at, action="auth.password_rehash", actor_user_id=uid,
                                 actor_login_id=login_id, target_type="user", target_id=uid,
                                 detail={"pepper_from": version_of(row["password_hash"]),
                                         "pepper_to": version_of(rehash)}, client_ip=ip)
            # 한 사람 한 세션 (FR-158) — 다른 기기의 세션을 끊는다. 새 로그인이 이긴다:
            # 반대(먼저 로그인한 쪽이 이김)면 비밀번호를 훔친 사람이 먼저 들어왔을 때 본인이 들어올 수 없다
            replaced = sessions.replace_others(conn, uid, at)
            if replaced:
                audit.append(conn, at=at, action="auth.session_replaced", actor_user_id=uid, actor_login_id=login_id,
                             target_type="user", target_id=uid, detail={"sessions": len(replaced)}, client_ip=ip)
            sid = sessions.create(conn, uid, at, ip)  # 로그인 때마다 새 ID (세션 고정 방지)
            conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (iso(at), uid))  # 장기 미사용 표시 (FR-86-1)
            audit.append(conn, at=at, action="auth.login", actor_user_id=uid, actor_login_id=login_id,
                         target_type="user", target_id=uid, client_ip=ip)
            if breached:  # 이미 표시돼 있으면 처음 확인한 때를 둔다
                conn.execute("UPDATE users SET password_breached_at = COALESCE(password_breached_at, ?) WHERE id = ?",
                             (iso(at), uid))
                audit.append(conn, at=at, action="auth.password_breached", actor_user_id=uid, actor_login_id=login_id,
                             target_type="user", target_id=uid, client_ip=ip)
    if locked:  # 확인하는 사이 잠겼거나 비밀번호가 바뀌었다 — 잠긴 계정과 같은 응답 (맞았다는 것을 알리지 않는다)
        raise ApiError(401, "LOGIN_FAILED", LOGIN_FAILED_MESSAGE)
    if replaced:
        from . import collab  # 순환 import 를 피한다 (collab → pages_api)
        collab.notify_kick_sessions(request.app.state.settings, getattr(request.app.state, "collab_secret", None), replaced)
    sessions.set_cookie(request, response, sid)
    row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()  # 유출 표시를 반영한 값으로 답한다
    if row["locale"]:  # 이 사용자가 고른 언어를 이 기기에도 — 다른 기기에서 바꿨어도 같게
        i18n.set_cookie(request, response, row["locale"])
    return _me(row)


def _breached_at_login(conn: sqlite3.Connection, uid: int, password: str) -> bool:
    """로그인 때마다 체크 (시스템 설정 password_breach_check · password_breach_login 이 둘 다 켜졌을 때).
    조회가 안 되면 로그인은 그대로 들인다 — 외부 서비스가 멈췄다고 아무도 로그인하지 못하면 안 된다. 서버 로그에만 남긴다."""
    from .system_api import get_setting  # 순환 import 를 피한다 (_check_password 와 같은 까닭)
    if get_setting(conn, "password_breach_check") != "on" or get_setting(conn, "password_breach_login") != "on":
        return False
    from . import pwned_check
    try:
        return pwned_check.is_breached(password)
    except BreachCheckError:
        log.warning("로그인 때 유출 비밀번호 확인 실패 — HIBP 에 접속하지 못해 확인 없이 들였다 (user_id=%s)", uid)
        return False


class LocaleBody(BaseModel):
    locale: str


@router.put("/auth/locale")
def set_locale(
    body: LocaleBody, request: Request, response: Response,
    conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now),
):
    """화면 언어 고르기. 로그인 전(로그인 화면)에도 된다 — 그때는 쿠키만. 로그인했으면 사용자 정보에도 남긴다.
    세션을 연장하지 않는다 (남은 시간을 보는 조회와 같은 이유)."""
    if body.locale not in i18n.LOCALES:
        raise ApiError(400, "INVALID_LOCALE", "지원하지 않는 언어입니다.")
    try:
        user = sessions.load_sid(conn, request.cookies.get(sessions.COOKIE_NAME), at, touch=False)
    except ApiError:
        user = None
    if user is not None and user.locale != body.locale:
        with tx(conn):
            conn.execute("UPDATE users SET locale = ? WHERE id = ?", (body.locale, user.id))
    i18n.set_cookie(request, response, body.locale)
    return {"locale": body.locale}


@router.post("/auth/logout")
def logout(
    request: Request, response: Response, user: CurrentUser = Depends(any_user),
    conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now),
):
    with tx(conn):
        conn.execute("DELETE FROM sessions WHERE id_hash = ?", (user.session_hash,))
        audit.append(conn, at=at, action="auth.logout", actor_user_id=user.id, actor_login_id=user.login_id,
                     client_ip=client_ip(request))
    sessions.clear_cookie(request, response)
    return {"ok": True}


@router.get("/auth/me")
def me(user: CurrentUser = Depends(any_user), conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    return _me(user) | password_reminder(conn, user, at)


def password_reminder(conn: sqlite3.Connection, user: CurrentUser, at: datetime) -> dict:
    """비밀번호를 바꾼 지 정한 기간(시스템 설정 password_remind_days)이 지났으면 안내한다. 판정은 서버 시각으로.
    바꾼 기록이 없으면(임시 비밀번호로 만든 뒤 아직 안 바꿈) 계정을 만든 때부터 센다.
    임시 비밀번호 상태는 어차피 바꿔야 하므로 안내하지 않는다. '다음에 변경하기' 를 누른 세션에도 안내하지 않는다."""
    row = conn.execute("""SELECT COALESCE(u.password_changed_at, u.created_at) AS since, s.password_reminder_later
                          FROM users u JOIN sessions s ON s.user_id = u.id WHERE u.id = ? AND s.id_hash = ?""",
                       (user.id, user.session_hash)).fetchone()
    if row is None:
        return {"password_change_due": False}
    since = parse_iso(row["since"])
    remind = account_policy.period(conn, "password_remind_days")
    due = at - since >= remind
    return {"password_changed_at": row["since"], "password_age_days": (at - since).days,
            "password_change_remind_days": remind.days,
            "password_change_due": due and not user.must_change_password and not row["password_reminder_later"]}


@router.post("/auth/password-reminder/later")
def password_reminder_later(request: Request, user: CurrentUser = Depends(any_user), conn: sqlite3.Connection = Depends(get_conn),
                            at: datetime = Depends(now)):
    """'다음에 변경하기' — 이번 로그인(세션) 동안 안내하지 않는다. 다음 로그인 때 다시 안내한다."""
    with tx(conn):
        conn.execute("UPDATE sessions SET password_reminder_later = 1 WHERE id_hash = ?", (user.session_hash,))
        audit.append(conn, at=at, action="auth.password_reminder_later", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="user", target_id=user.id, client_ip=client_ip(request))
    return {"ok": True}


@router.get("/auth/session")
def session_status(user: CurrentUser = Depends(sessions.peek_user), at: datetime = Depends(now)):
    """남은 시간 (초). 세션을 연장하지 않는다 — 화면이 이것을 주기적으로 불러도 미사용 로그아웃이 그대로 된다.
    브라우저 시계가 서버와 달라도 맞도록 절대 시각 대신 남은 초를 준다."""
    return {
        "idle_timeout_seconds": int(SESSION_IDLE_TIMEOUT.total_seconds()),
        "idle_remaining_seconds": max(0, int((user.idle_expires_at - at).total_seconds())),
        "max_remaining_seconds": max(0, int((user.session_expires_at - at).total_seconds())),
    }


@router.post("/auth/keepalive")
def keepalive(user: CurrentUser = Depends(any_user)):
    # any_user 가 last_seen_at 을 갱신했다 (FR-27). 편집 화면은 끝나는 때를 보고 미리 알린다 (FR-27-1)
    return {"ok": True, "session_expires_at": iso(user.session_expires_at)}


def confirm_password(conn: sqlite3.Connection, user: CurrentUser, password: str, at: datetime, ip: str | None,
                     fail_action: str) -> sqlite3.Row:
    """로그인한 사람의 현재 비밀번호를 다시 확인한다. 로그인과 같은 실패 횟수를 쓴다 —
    세션을 얻은 사람이 여기서 비밀번호를 맞혀 보지 못하게. 틀리면 예외, 맞으면 사용자 행을 돌려준다."""
    reserved = _reserve_attempt(conn, user.id, at)
    if reserved in ("locked", "wait"):
        raise ApiError(423, "ACCOUNT_LOCKED", LOCKED_MESSAGE)
    if reserved == "busy":
        raise ApiError(400, "CURRENT_PASSWORD_WRONG", "현재 비밀번호가 틀렸습니다.")
    row = conn.execute("SELECT password_hash, must_change_password, temp_password_expires_at FROM users WHERE id = ?",
                       (user.id,)).fetchone()
    if not _verify(row["password_hash"], password):
        if _record_failure(conn, user.id, user.login_id, at, ip, fail_action):
            raise ApiError(423, "ACCOUNT_LOCKED", LOCKED_MESSAGE)
        raise ApiError(400, "CURRENT_PASSWORD_WRONG", "현재 비밀번호가 틀렸습니다.")
    with tx(conn):
        _reset_failures(conn, user.id)
    return row


class PasswordBody(BaseModel):
    password_envelope: Envelope  # {current_password, new_password} 를 담은 봉투 (FR-134)


@router.post("/auth/password")
def change_password(
    body: PasswordBody, request: Request, response: Response, user: CurrentUser = Depends(any_user),
    conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now),
):
    pw = open_for_user(request, body.password_envelope, "change", user, at)
    current_password, new_password = pw["current_password"], pw["new_password"]
    ip = client_ip(request)
    row = confirm_password(conn, user, current_password, at, ip, "auth.password_change_fail")
    if temp_password_expired(row, at):  # 만료 전에 얻은 세션으로 만료 뒤에 바꾸지 못하게
        raise ApiError(401, "TEMP_PASSWORD_EXPIRED", TEMP_EXPIRED_MESSAGE)
    _check_password(conn, new_password)
    if new_password == current_password:
        raise ApiError(400, "PASSWORD_UNCHANGED", "새 비밀번호가 현재 비밀번호와 같습니다.")
    new_hash = hasher.hash(new_password)
    with tx(conn):
        # 확인한 비밀번호가 그대로일 때만 — 그 사이 관리자가 초기화 · 잠금 · 삭제했으면 그쪽이 이긴다
        cur = conn.execute("UPDATE users SET password_hash = ?, must_change_password = 0, temp_password_expires_at = NULL,"
                           " password_breached_at = NULL, password_changed_at = ?"
                           " WHERE id = ? AND password_hash = ? AND locked_at IS NULL AND deleted_at IS NULL",
                           (new_hash, iso(at), user.id, row["password_hash"]))
        if not cur.rowcount:
            raise ApiError(409, "PASSWORD_CHANGED", "확인하는 사이 계정 상태가 바뀌어 비밀번호를 바꾸지 않았습니다. 다시 로그인하세요.")
        sessions.delete_all_for_user(conn, user.id)  # 다른 기기의 세션도 끊는다
        sid = sessions.create(conn, user.id, at, ip)
        audit.append(conn, at=at, action="auth.password_change", actor_user_id=user.id,
                     actor_login_id=user.login_id, target_type="user", target_id=user.id,
                     client_ip=ip)
    sessions.set_cookie(request, response, sid)
    return {"ok": True}
