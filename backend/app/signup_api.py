"""회원가입 요청 · 승인 (FR-87, 2026-11-26 요청자 지시).

흐름: 로그인 화면에서 요청(로그인 없이) → primary-owner 가 사용자 관리에서 승인 · 거절.
- 시스템 설정 `signup_request` 가 켜져 있을 때만 받는다 (기본 꺼짐, primary-owner 만 켠다 — system_api.py)
- 비밀번호는 요청 때 받지 않는다. 승인하면 직접 등록과 같이 난수 임시 비밀번호를 한 번 보여 주고(FR-64),
  primary-owner 가 요청자의 사내 이메일 · 메신저로 전한다. 역할은 언제나 member
- 아이디가 이미 쓰이고 있어도 요청은 받는다 — 응답 차이로 아이디가 있는지 알 수 없게 (FR-68-1 과 같은 이유). 승인 때 막는다
- 이메일 · 사유는 처리(승인 · 거절)하면 지운다. 감사 로그에는 아이디만 남긴다 (개인정보를 로그에 남기지 않는다)
- 같은 접속 주소의 요청 수와 처리를 기다리는 요청 수에 상한을 둔다 (policy.py SIGNUP_*)
"""
from __future__ import annotations

import hashlib
import ipaddress
import re
import sqlite3
import threading
from collections import OrderedDict, deque
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

from . import audit
from .auth_api import _check_display_name, _check_login_id
from .db import iso, tx
from .deps import client_ip, get_conn, now
from .errors import ApiError
from .password_transport import Envelope
from .policy import (SIGNUP_PENDING_EXPIRE, SIGNUP_PENDING_PER_SOURCE, SIGNUP_DEPARTMENT_MAX, SIGNUP_EMAIL_MAX, SIGNUP_IP_REQUESTS, SIGNUP_IP_WINDOW,
                     SIGNUP_PENDING_MAX, SIGNUP_REASON_MAX, SIGNUP_REJECT_REASON_MAX)
from .sessions import CurrentUser, admin_user
from .system_api import get_setting
from .users_api import _no_store, issue_temp_password

router = APIRouter(prefix="/api")

# 주소 모양만 본다 (받는 서버가 있는지는 확인하지 않는다 — 외부에 접속하지 않는다)
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$")
MAX_IPS = 10_000  # 접속 주소별 기록 개수 상한 — 넘으면 오래된 것부터 버린다


class SignupThrottle:
    """접속 주소별 최근 요청 시각 — 서버 메모리에만 둔다 (주소는 SHA-256 요약으로). 다시 띄우면 비워진다."""

    def __init__(self, requests: int = SIGNUP_IP_REQUESTS, window: timedelta = SIGNUP_IP_WINDOW) -> None:
        self._requests, self._window = requests, window  # 로그인 · challenge 발급도 같은 방식으로 센다 (main.py)
        self._seen: OrderedDict[bytes, deque[datetime]] = OrderedDict()
        self._lock = threading.Lock()

    def allow(self, ip: str | None, at: datetime) -> bool:
        key = hashlib.sha256((ip or "unknown").encode()).digest()
        with self._lock:
            q = self._seen.pop(key, deque())
            while q and q[0] <= at - self._window:
                q.popleft()
            ok = len(q) < self._requests
            if ok:
                q.append(at)
            self._seen[key] = q
            while len(self._seen) > MAX_IPS:
                self._seen.popitem(last=False)
        return ok


def primary_owner(user: CurrentUser = Depends(admin_user)) -> CurrentUser:
    """가입 요청 승인 · 거절은 최고 관리자만 (FR-87)."""
    if user.role != "primary-owner":
        raise ApiError(403, "PRIMARY_OWNER_ONLY", "최고 관리자(primary-owner)만 할 수 있습니다.")
    return user


def _one_line(v: str) -> str:
    return " ".join(v.split())


@router.get("/signup/status")
def signup_status(conn: sqlite3.Connection = Depends(get_conn)):
    """로그인 화면이 '회원가입 요청' 버튼을 보일지 묻는다."""
    return {"enabled": get_setting(conn, "signup_request") == "on"}


class SignupBody(BaseModel):
    # {login_id, display_name, department, email, reason} 을 담은 봉투 (FR-134) — 개인정보를 평문으로 보내지 않는다 (2026-12-16).
    # reason 은 필수 (2026-12-04 요청자 지시) — 빈 값은 아래에서 거절한다
    password_envelope: Envelope


@router.post("/signup")
def request_signup(body: SignupBody, request: Request, conn: sqlite3.Connection = Depends(get_conn),
                   at: datetime = Depends(now)):
    if get_setting(conn, "signup_request") != "on":
        raise ApiError(403, "SIGNUP_OFF", "지금은 회원가입 요청을 받지 않습니다. 관리자에게 문의하세요.")
    ip = client_ip(request)
    net = source_network(ip)
    # 상한을 봉투보다 먼저 본다 — 전에는 연 뒤에 봐서, 쓰레기 봉투로 쓴 challenge 표를 채워 모두의 로그인을 503 으로 만들 수 있었다 (보안 점검 F1).
    # 로그인과 따로 센다 (같은 주소의 로그인이 429 가 되지 않게). 입력이 틀려 거절된 요청도 센다
    if not request.app.state.signup_throttle.allow(net, at):
        raise ApiError(429, "SIGNUP_TOO_MANY", "요청이 너무 많습니다. 잠시 뒤 다시 시도하세요.")
    data = request.app.state.password_transport.open(body.password_envelope, "signup")
    login_id = data["login_id"].strip().lower()
    _check_login_id(login_id)
    name = _check_display_name(_one_line(data["display_name"]))
    dept = _one_line(data["department"])
    if not 1 <= len(dept) <= SIGNUP_DEPARTMENT_MAX:
        raise ApiError(400, "INVALID_DEPARTMENT", "소속은 1~{max}자여야 합니다.", params={"max": SIGNUP_DEPARTMENT_MAX})
    email = data["email"].strip()
    if len(email) > SIGNUP_EMAIL_MAX or not EMAIL_RE.fullmatch(email):
        raise ApiError(400, "INVALID_EMAIL", "이메일 주소 형식이 맞지 않습니다.")
    reason = data["reason"].strip()
    if not 1 <= len(reason) <= SIGNUP_REASON_MAX:
        raise ApiError(400, "INVALID_REASON", "요청 사유를 1~{max}자로 적어 주세요.", params={"max": SIGNUP_REASON_MAX})
    source = hashlib.sha256(f"signup-source:{net}".encode()).hexdigest()
    expire_stale(conn, at)
    with tx(conn):
        pending = conn.execute("SELECT COUNT(*) FROM signup_requests WHERE status = 'pending'").fetchone()[0]
        if pending >= SIGNUP_PENDING_MAX:
            raise ApiError(429, "SIGNUP_BUSY", "처리를 기다리는 요청이 많습니다. 관리자에게 문의하세요.")
        mine = conn.execute("SELECT COUNT(*) FROM signup_requests WHERE status = 'pending' AND source_hash = ?",
                            (source,)).fetchone()[0]
        if mine >= SIGNUP_PENDING_PER_SOURCE:  # 한 주소가 대기열을 채우지 못하게 — 재기동해도 남는다 (보안 점검 F30)
            raise ApiError(429, "SIGNUP_TOO_MANY", "요청이 너무 많습니다. 잠시 뒤 다시 시도하세요.")
        cur = conn.execute(
            """INSERT INTO signup_requests (login_id, display_name, department, email, reason, requested_at, source_hash)
               VALUES (?, ?, ?, ?, ?, ?, ?)""", (login_id, name, dept, email, reason or None, iso(at), source))
        audit.append(conn, at=at, action="signup.request", target_type="signup_request", target_id=cur.lastrowid,
                     detail={"login_id": login_id}, client_ip=ip)
    return {"ok": True}


def source_network(ip: str | None) -> str:
    """요청을 세는 단위 — 주소 하나가 아니라 대역(IPv4 /24 · IPv6 /64) (보안 점검 2차 F13).
    주소 하나로 세면 서로 다른 주소 34개(가까운 대역을 빌리면 쉽다)로 대기열 100개를 채워 진짜 요청을 막을 수 있었다."""
    try:
        addr = ipaddress.ip_address(ip or "")
    except ValueError:
        return ip or "unknown"
    if addr.version == 6 and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    prefix = 24 if addr.version == 4 else 64
    return str(ipaddress.ip_network(f"{addr}/{prefix}", strict=False))


EXPIRE_REASON = "처리되지 않아 자동으로 만료되었습니다."


def expire_stale(conn: sqlite3.Connection, at: datetime) -> int:
    """SIGNUP_PENDING_EXPIRE 동안 처리되지 않은 요청을 거절(만료)로 닫는다. 처리한 사람은 없다(시스템) — 감사 로그 signup.expire.
    요청을 받을 때와 주기 정리 작업(jobs.run_cleanup)이 부른다 (보안 점검 F30)"""
    cutoff = iso(at - SIGNUP_PENDING_EXPIRE)
    with tx(conn):
        rows = conn.execute("SELECT id, login_id FROM signup_requests WHERE status = 'pending' AND requested_at < ?",
                            (cutoff,)).fetchall()
        for r in rows:
            conn.execute("""UPDATE signup_requests SET status = 'rejected', processed_at = ?, email = NULL, reason = NULL,
                            source_hash = NULL, reject_reason = ? WHERE id = ?""", (iso(at), EXPIRE_REASON, r["id"]))
            audit.append(conn, at=at, action="signup.expire", target_type="signup_request", target_id=r["id"],
                         detail={"login_id": r["login_id"], "days": SIGNUP_PENDING_EXPIRE.days}, user_agent=None)
    return len(rows)


def _pending_rows(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        """SELECT s.*, EXISTS(SELECT 1 FROM users u WHERE u.login_id = s.login_id) AS taken,
                  (SELECT COUNT(*) FROM signup_requests o WHERE o.status = 'pending' AND o.login_id = s.login_id) AS same
           FROM signup_requests s WHERE s.status = 'pending' ORDER BY s.requested_at, s.id""").fetchall()
    return [{"id": r["id"], "login_id": r["login_id"], "display_name": r["display_name"], "department": r["department"],
             "email": r["email"], "reason": r["reason"], "requested_at": r["requested_at"],
             "login_id_taken": bool(r["taken"]), "same_login_id_requests": r["same"]} for r in rows]


@router.get("/admin/signup-requests")
def list_requests(response: Response, user: CurrentUser = Depends(primary_owner),
                  conn: sqlite3.Connection = Depends(get_conn)):
    _no_store(response)  # 이메일이 들어 있다
    return {"requests": _pending_rows(conn)}


@router.get("/admin/signup-requests/count")
def count_requests(user: CurrentUser = Depends(primary_owner), conn: sqlite3.Connection = Depends(get_conn)):
    """상단 '관리' 메뉴의 알림 숫자."""
    return {"pending": conn.execute("SELECT COUNT(*) FROM signup_requests WHERE status = 'pending'").fetchone()[0]}


def _load_pending(conn: sqlite3.Connection, request_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM signup_requests WHERE id = ?", (request_id,)).fetchone()
    if row is None:
        raise ApiError(404, "SIGNUP_NOT_FOUND", "가입 요청을 찾을 수 없습니다.")
    if row["status"] != "pending":
        raise ApiError(409, "SIGNUP_DONE", "이미 처리한 요청입니다.")
    return row


@router.post("/admin/signup-requests/{request_id}/approve")
def approve(request_id: int, request: Request, response: Response, user: CurrentUser = Depends(primary_owner),
            conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    temp, temp_hash, expires = issue_temp_password(at)  # 트랜잭션 밖 (느린 연산)
    with tx(conn):
        req = _load_pending(conn, request_id)
        if conn.execute("SELECT 1 FROM users WHERE login_id = ?", (req["login_id"],)).fetchone():
            # 삭제된 사용자의 아이디도 다시 쓰지 않는다 (docs/design/04 §3-1). 요청은 그대로 두고 거절하게 한다
            raise ApiError(409, "LOGIN_ID_TAKEN", "이미 쓰였던 아이디입니다. 이 요청은 거절하고 다른 아이디로 다시 요청하게 하세요.")
        cur = conn.execute(
            """INSERT INTO users (login_id, display_name, role, password_hash, must_change_password,
                                 temp_password_expires_at, created_at, created_by)
               VALUES (?, ?, 'member', ?, 1, ?, ?, ?)""",
            (req["login_id"], req["display_name"], temp_hash, expires, iso(at), user.id))
        uid = cur.lastrowid
        conn.execute("""UPDATE signup_requests SET status = 'approved', processed_at = ?, processed_by = ?, user_id = ?,
                        email = NULL, reason = NULL, source_hash = NULL WHERE id = ?""", (iso(at), user.id, uid, request_id))
        ip = client_ip(request)
        audit.append(conn, at=at, action="signup.approve", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="signup_request", target_id=request_id, detail={"login_id": req["login_id"], "user_id": uid},
                     client_ip=ip)
        audit.append(conn, at=at, action="user.create", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="user", target_id=uid,
                     detail={"login_id": req["login_id"], "role": "member", "temp_password_expires_at": expires,
                             "via": "signup_request"}, client_ip=ip)
    _no_store(response)
    # 이메일은 DB 에서 지웠다 — 임시 비밀번호를 보낼 곳으로 이번 응답에만 돌려준다
    return {"id": uid, "login_id": req["login_id"], "display_name": req["display_name"], "email": req["email"],
            "temp_password": temp, "temp_password_expires_at": expires}


class RejectBody(BaseModel):
    reason: str = ""  # 거절 사유 — 필수 (2026-12-04 요청자 지시)


@router.post("/admin/signup-requests/{request_id}/reject")
def reject(request_id: int, request: Request, body: RejectBody | None = None, user: CurrentUser = Depends(primary_owner),
           conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    why = _one_line((body or RejectBody()).reason)
    if not 1 <= len(why) <= SIGNUP_REJECT_REASON_MAX:
        raise ApiError(400, "INVALID_REJECT_REASON", "거절 사유를 1~{max}자로 적어 주세요.", params={"max": SIGNUP_REJECT_REASON_MAX})
    with tx(conn):
        req = _load_pending(conn, request_id)
        conn.execute("""UPDATE signup_requests SET status = 'rejected', processed_at = ?, processed_by = ?,
                        email = NULL, reason = NULL, source_hash = NULL, reject_reason = ? WHERE id = ?""", (iso(at), user.id, why, request_id))
        audit.append(conn, at=at, action="signup.reject", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="signup_request", target_id=request_id, detail={"login_id": req["login_id"], "reason": why},
                     client_ip=client_ip(request))
    return {"ok": True}
