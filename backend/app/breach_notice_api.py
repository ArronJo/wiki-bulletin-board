"""개인정보 유출 안내 게시 (2026-12-07 요청자 지시).

개인정보가 유출됐을 때 최고 관리자가 안내를 써서 게시하면, 게시를 끝낼 때까지 로그인 화면과 로그인 뒤 모든 화면 위에 보인다.

| 규칙 | 까닭 |
|---|---|
| 게시 중인 안내는 인증 없이 준다 (`GET /api/breach-notices`, tests/test_auth_required.py PUBLIC) | 계정이 잠겼거나 지워져 로그인하지 못하는 사람도 정보주체다. 로그인 화면에 보여야 한다 |
| 쓰기 · 게시 · 종료는 primary-owner 만, 보기는 관리자 모두 | 기관의 이름으로 나가는 안내다 |
| 초안은 제목만 있어도 저장한다. 게시할 때 · 게시 중에 고칠 때 필수 칸을 본다 | 급할 때 아는 것부터 적어 둔다. 게시된 안내에 빈 칸이 생기지 않게 |
| 게시한 안내는 지우지 않는다. 끝내면 closed 로 남는다. 지울 수 있는 것은 초안뿐 | 무엇을 언제 알렸는지가 기록이다 |
| 게시한 지 BREACH_NOTICE_MIN_DAYS 가 안 됐으면 `early: true` 를 받아야 끝낸다 | 실수로 일찍 내리지 않게. 잘못 게시한 것은 내릴 수 있어야 해서 막지는 않는다 |
| 내용은 글자 그대로 둔다 (HTML · 마크다운으로 풀지 않는다) | 인증 없이 나가는 화면이다 |
| 감사 로그에는 제목 · 종류 · 바뀐 칸 이름만 (`breach_notice.*`) | 본문은 이 표에 그대로 남는다 |

인증 없이 받는 주소의 보호 (2026-12-07 요청자 지시 — 외부에 드러나는 주소다. PublicReadGuard):

| 규칙 | 까닭 |
|---|---|
| 게시 중인 안내 목록(GET /api/breach-notices)은 요청 수로 막지 않는다 (2026-12-18 요청자 결정, 6차 F35) | 누구에게나 같은 공개 내용이다. 공인 주소 하나를 함께 쓰는 곳에서 한 사람이 1분에 3번 요청하면 모두에게 법정 게시 안내가 10분간 보이지 않았다. 감사 로그를 쓰지 않는 가벼운 조회다 |

개인별 유출 항목 조회 (2026-12-07 요청자 지시 — 대상자가 자기 유출 항목을 본다. 화면 /breach-check, `POST /api/breach-notices/{id}/lookup`):

| 규칙 | 까닭 |
|---|---|
| 최고 관리자가 안내마다 대상자(식별값 · 유출 항목)를 올리면 서버가 한 명마다 조회 코드를 만들어 **그 응답에서 한 번만** 돌려준다. 화면은 CSV 파일과 한 명씩 등록 두 가지로 올린다 | 코드는 개별 통지(우편 · 이메일 · 문자)에 넣어 본인에게만 전한다 |
| 같은 안내에 같은 식별값은 한 번만 — 요청이 달라도 막는다 (key_hash = HMAC(안내 번호 · 식별값), schema_050). 하나라도 겹치면 그 요청은 하나도 넣지 않는다 | CSV 를 나눠 올리거나 한 명씩 등록할 때 같은 사람에게 코드가 둘 생기지 않게 |
| 조회는 식별값 + 조회 코드가 모두 맞아야 한다. 인증 없이 받는다 | 식별값만으로 보이면 남의 유출 여부 · 항목을 아무나 본다. 대상자는 위키 계정이 없을 수 있다 |
| 식별값 · 코드는 저장하지 않고 HMAC-SHA256(DB 밖 키에서 HKDF 로 뽑은 키, 안내 번호 · 식별값 · 코드) 만 둔다 | DB · 백업만 새어서는 대상자 명단이 나오지 않고 코드를 대입해 볼 수도 없다 (secret_store.SecretBox.lookup_key) |
| 틀려도 무엇이 틀렸는지(식별값 · 코드 · 대상자 아님) 가르지 않는다 — `{found: false}` | 응답 차이로 대상자인지 알 수 없게 |
| 요청 수 제한은 안내 조회와 같은 값을 쓰되 따로 세고, **로그인한 요청도 센다** (이 PC 만 뺀다) | 로그인한 사람도 남의 것을 대입해 볼 수 있다. 화면이 스스로 부르지 않는 주소라 평소 사용으로는 걸리지 않는다 |
| 감사 로그 `breach_notice.lookup` · `lookup_fail`(실패) · `lookup_block`(실패) — 식별값 · 코드는 넣지 않는다 | 누가(주소) 언제 조회했는지. 대량 요청은 요청 수 제한이 먼저 막는다 |
| 게시 중인 안내만 조회된다. 게시를 끝내면 조회도 끝난다 | 안내와 함께 내린다 |

근거 — 칸과 날수를 정한 조문. 2026-12-07 에 국가법령정보센터 원문을 옮긴 사본으로 읽었다
(https://github.com/legalize-kr/legalize-kr 의 kr/개인정보보호법/법률.md · 시행령.md). law.go.kr 화면과 직접 대조하지는 못했다.

| 조문 | 여기서 쓴 곳 |
|---|---|
| 개인정보 보호법 제34조① 1~7호 — 정보주체에게 알릴 사항 | FIELDS 의 칸 일곱 개 (같은 순서) |
| 같은 조 ② · 시행령 제39조의2② — 유출 가능성 통지 (항목 · 의심 시점과 경위 · 법 ①3~5호 · 확정되면 추가 통지하겠다는 사실) | kind='possible'. 6호 칸은 필수가 아니고, '추가로 알린다' 는 문장은 화면이 붙인다 |
| 시행령 제39조② — 1 · 2호를 아직 확인하지 못했으면 그때까지 확인된 내용으로 먼저 알리고 확인되는 대로 추가 통지 | 게시 중에도 고칠 수 있다 (updated_at 을 화면에 보인다) |
| 시행령 제39조③ — 연락처를 알 수 없는 등 정당한 사유가 있으면 인터넷 홈페이지에 30일 이상 게시해 통지를 갈음 | BREACH_NOTICE_MIN_DAYS |

이 화면에 게시하는 것으로 통지(법 제34조①) · 신고(같은 조 ④, 시행령 제40조)를 다한 것인지는 이 기능이 판단하지 않는다 —
게시 수단만 준다. 판단은 기관의 개인정보 보호책임자가 한다.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import math
import secrets
import sqlite3
import threading
import unicodedata
from collections import OrderedDict, deque
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from . import audit
from .db import iso, parse_iso, tx
from .deps import client_ip, get_conn, now
from .errors import ApiError
from .policy import (BREACH_LOOKUP_CODE_LENGTH, BREACH_NOTICE_FIELD_MAX, BREACH_NOTICE_MAX, BREACH_NOTICE_MIN_DAYS,
                     BREACH_NOTICE_PUBLIC_BLOCK, BREACH_NOTICE_PUBLIC_REQUESTS, BREACH_NOTICE_PUBLIC_WINDOW,
                     BREACH_NOTICE_TITLE_MAX, BREACH_SUBJECT_ITEMS_MAX, BREACH_SUBJECT_KEY_MAX, BREACH_SUBJECT_MAX,
                     BREACH_SUBJECT_UPLOAD_MAX)
from .sessions import CurrentUser, admin_user
from .signup_api import primary_owner

router = APIRouter(prefix="/api")
MAX_IPS = 10_000  # 접속 주소별 기록 개수 상한 — 넘으면 오래된 것부터 버린다


class PublicReadGuard:
    """개인별 조회의 요청 수 제한 (머리말의 두 번째 표). 같은 접속 주소(IPv6 는 /64)가 BREACH_NOTICE_PUBLIC_WINDOW 안에
    BREACH_NOTICE_PUBLIC_REQUESTS 번째 요청을 하면 BREACH_NOTICE_PUBLIC_BLOCK 동안 막는다. 횟수 · 막힌 주소는 메모리에만
    (SHA-256 요약, 개수 상한). app.state.breach_lookup_guard 하나를 요청들이 함께 쓴다."""

    def __init__(self) -> None:
        self._seen: OrderedDict[bytes, deque[datetime]] = OrderedDict()
        self._blocked: OrderedDict[bytes, datetime] = OrderedDict()  # 주소 → 풀리는 때
        self._lock = threading.Lock()

    def hit(self, ip: str | None, at: datetime) -> tuple[datetime | None, bool]:
        """요청 하나를 센다 → (막혀 있으면 풀리는 때 · 아니면 None, 이번 요청으로 막기 시작했는가)"""
        key = hashlib.sha256(_count_unit(ip).encode()).digest()
        with self._lock:
            until = self._blocked.get(key)
            if until is not None:
                if at < until:
                    return until, False
                del self._blocked[key]
            q = self._seen.pop(key, deque())
            while q and q[0] <= at - BREACH_NOTICE_PUBLIC_WINDOW:
                q.popleft()
            q.append(at)
            if len(q) >= BREACH_NOTICE_PUBLIC_REQUESTS:
                until = at + BREACH_NOTICE_PUBLIC_BLOCK
                self._blocked[key] = until
                while len(self._blocked) > MAX_IPS:
                    self._blocked.popitem(last=False)
                return until, True  # 횟수 기록은 버린다 — 풀린 뒤 0 부터 다시 센다
            self._seen[key] = q
            while len(self._seen) > MAX_IPS:
                self._seen.popitem(last=False)
        return None, False


def _count_unit(ip: str | None) -> str:
    """세는 단위 — IPv6 는 /64 대역 하나로 센다. 주소 하나로 세면 /64 안에서 주소를 바꿔 가며 상한을 피하고, 지울 수 없는
    감사 로그를 끝없이 쌓을 수 있었다 (6차 F34). IPv4 는 주소 하나 — /24 로 묶으면 이웃 회사까지 함께 막힌다"""
    try:
        addr = ipaddress.ip_address((ip or "").strip())
    except ValueError:
        return ip or "unknown"
    if isinstance(addr, ipaddress.IPv6Address) and not addr.ipv4_mapped:
        return str(ipaddress.ip_network(f"{addr}/64", strict=False))
    return str(addr.ipv4_mapped or addr) if isinstance(addr, ipaddress.IPv6Address) else str(addr)


def _is_loopback(ip: str | None) -> bool:
    try:
        addr = ipaddress.ip_address((ip or "").strip())
    except ValueError:
        return False  # 읽을 수 없는 주소는 센다
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return addr.is_loopback


def _guard_lookup(request: Request, conn: sqlite3.Connection, at: datetime) -> None:
    """개인별 조회 요청을 세고, 막힌 주소면 429 로 거절한다. 로그인한 요청도 센다. 이 PC 는 세지 않는다."""
    ip = client_ip(request)
    if _is_loopback(ip):
        return
    until, started = request.app.state.breach_lookup_guard.hit(ip, at)
    if until is None:
        return
    if started:
        with tx(conn):
            audit.append(conn, at=at, action="breach_notice.lookup_block",
                         target_type="breach_notice", client_ip=ip,
                         detail={"requests": BREACH_NOTICE_PUBLIC_REQUESTS,
                                 "window_seconds": int(BREACH_NOTICE_PUBLIC_WINDOW.total_seconds()), "until": iso(until)})
    left = max(1, math.ceil((until - at).total_seconds()))
    raise ApiError(429, "BREACH_NOTICE_BLOCKED", "요청이 너무 많아 이 주소의 조회를 막았습니다. {minutes}분 뒤 다시 시도하세요.",
                   extra={"retry_after_seconds": left}, params={"minutes": math.ceil(left / 60)})

# 칸 이름 — 법 제34조① 1~7호 순서. 화면의 이름표는 messages/*/shell.json breachNotice.field
FIELDS = ("items", "occurred", "protect", "response", "contact", "rights", "extra")
# 게시하려면 채워야 하는 칸. 유출 가능성 통지(시행령 제39조의2②)에는 6호가 없다. 7호는 언제나 선택
REQUIRED = {
    "breach": ("items", "occurred", "protect", "response", "contact", "rights"),
    "possible": ("items", "occurred", "protect", "response", "contact"),
}


class NoticeBody(BaseModel):
    kind: Literal["breach", "possible"] = "breach"
    title: str = ""
    items: str = ""
    occurred: str = ""
    protect: str = ""
    response: str = ""
    contact: str = ""
    rights: str = ""
    extra: str = ""


class CloseBody(BaseModel):
    early: bool = False  # 최소 게시 날수가 되기 전에 끝내는 것을 알고 있다


def _clean(body: NoticeBody) -> dict:
    """제목은 한 줄로, 칸은 줄바꿈을 살린 채 앞뒤 빈칸만 뗀다. 길이를 넘으면 거절한다."""
    title = " ".join(body.title.split())
    if not 1 <= len(title) <= BREACH_NOTICE_TITLE_MAX:
        raise ApiError(400, "INVALID_TITLE", "제목은 1~{max}자여야 합니다.", params={"max": BREACH_NOTICE_TITLE_MAX})
    out = {"kind": body.kind, "title": title}
    for f in FIELDS:
        v = getattr(body, f).replace("\r\n", "\n").replace("\r", "\n").strip()
        if len(v) > BREACH_NOTICE_FIELD_MAX:
            raise ApiError(400, "BREACH_NOTICE_TOO_LONG", "칸 하나에는 {max}자까지 적을 수 있습니다.",
                           extra={"field": f}, params={"max": BREACH_NOTICE_FIELD_MAX})
        out[f] = v
    return out


def _require_complete(values) -> None:
    missing = [f for f in REQUIRED[values["kind"]] if not values[f]]
    if missing:
        # 어느 칸인지는 missing 으로 준다 — 화면이 자기 언어의 이름표로 보인다
        raise ApiError(400, "BREACH_NOTICE_INCOMPLETE", "게시하려면 필수 칸을 모두 채워야 합니다.", extra={"missing": missing})


def _load(conn: sqlite3.Connection, notice_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM breach_notices WHERE id = ?", (notice_id,)).fetchone()
    if row is None:
        raise ApiError(404, "BREACH_NOTICE_NOT_FOUND", "유출 안내를 찾을 수 없습니다.")
    return row


def _public(r: sqlite3.Row) -> dict:
    return {"id": r["id"], "kind": r["kind"], "title": r["title"], **{f: r[f] for f in FIELDS},
            "published_at": r["published_at"], "updated_at": r["updated_at"],
            "has_lookup": bool(r["subjects"])}  # 개인별 유출 항목 조회를 받는 안내인가 (대상자를 올려 두었다)


# 안내 한 줄 + 대상자 수
_WITH_SUBJECTS = "n.*, (SELECT COUNT(*) FROM breach_notice_subjects s WHERE s.notice_id = n.id) AS subjects"


def _days_posted(r: sqlite3.Row, at: datetime) -> int | None:
    """게시한 날수 (끝냈으면 끝낸 때까지). 초안은 None."""
    if not r["published_at"]:
        return None
    end = parse_iso(r["closed_at"]) if r["closed_at"] else at
    return max(0, (end - parse_iso(r["published_at"])).days)


def _admin(r: sqlite3.Row, at: datetime) -> dict:
    return {**_public(r), "status": r["status"], "created_at": r["created_at"], "created_by": r["created_by_login"],
            "updated_by": r["updated_by_login"], "closed_at": r["closed_at"], "days_posted": _days_posted(r, at),
            "subjects": r["subjects"]}


def _audit(conn: sqlite3.Connection, request: Request, user: CurrentUser, at: datetime, action: str, notice_id: int,
           detail: dict) -> None:
    audit.append(conn, at=at, action=f"breach_notice.{action}", actor_user_id=user.id, actor_login_id=user.login_id,
                 target_type="breach_notice", target_id=notice_id, detail=detail, client_ip=client_ip(request))


@router.get("/breach-notices")
def published_notices(request: Request, response: Response, conn: sqlite3.Connection = Depends(get_conn),
                      at: datetime = Depends(now)):
    """게시 중인 안내 — 로그인 화면 · 로그인 뒤 화면 위 띠가 읽는다. 인증 없이 준다 (머리말). 새 것이 먼저.
    요청 수로 막지 않는다 (6차 F35, 2026-12-18 요청자 결정) — 누구에게나 같은 공개 내용이라, 공인 IP 하나를 함께 쓰는 곳
    (회사 · 학교 · 모바일)에서 한 사람이 1분에 3번 요청하면 모두에게 법정 게시 안내가 10분간 보이지 않았다.
    감사 로그를 쓰지 않는 가벼운 조회다. 개인별 조회(lookup)는 그대로 센다"""
    response.headers["Cache-Control"] = "no-store"  # 게시를 끝내거나 고치면 바로 따르게
    rows = conn.execute(f"SELECT {_WITH_SUBJECTS} FROM breach_notices n WHERE n.status = 'published' ORDER BY n.published_at DESC, n.id DESC")
    return {"notices": [_public(r) for r in rows]}


@router.get("/admin/breach-notices")
def list_notices(user: CurrentUser = Depends(admin_user), conn: sqlite3.Connection = Depends(get_conn),
                 at: datetime = Depends(now)):
    rows = conn.execute(
        f"""SELECT {_WITH_SUBJECTS}, c.login_id AS created_by_login, u.login_id AS updated_by_login
           FROM breach_notices n LEFT JOIN users c ON c.id = n.created_by LEFT JOIN users u ON u.id = n.updated_by
           ORDER BY n.id DESC""")
    return {"notices": [_admin(r, at) for r in rows], "can_edit": user.role == "primary-owner",
            "min_days": BREACH_NOTICE_MIN_DAYS, "title_max": BREACH_NOTICE_TITLE_MAX, "field_max": BREACH_NOTICE_FIELD_MAX,
            "required": {k: list(v) for k, v in REQUIRED.items()},
            "subject_key_max": BREACH_SUBJECT_KEY_MAX, "subject_items_max": BREACH_SUBJECT_ITEMS_MAX,
            "subject_upload_max": BREACH_SUBJECT_UPLOAD_MAX, "subject_max": BREACH_SUBJECT_MAX}


@router.post("/admin/breach-notices")
def create_notice(body: NoticeBody, request: Request, user: CurrentUser = Depends(primary_owner),
                  conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    v = _clean(body)
    with tx(conn):
        if conn.execute("SELECT COUNT(*) FROM breach_notices").fetchone()[0] >= BREACH_NOTICE_MAX:
            raise ApiError(409, "BREACH_NOTICE_FULL", "유출 안내는 {max}개까지 둘 수 있습니다. 쓰지 않는 초안을 지우세요.",
                           params={"max": BREACH_NOTICE_MAX})
        cur = conn.execute(
            f"""INSERT INTO breach_notices (kind, title, {", ".join(FIELDS)}, created_at, created_by, updated_at, updated_by)
                VALUES (?, ?, {", ".join("?" * len(FIELDS))}, ?, ?, ?, ?)""",
            (v["kind"], v["title"], *(v[f] for f in FIELDS), iso(at), user.id, iso(at), user.id))
        _audit(conn, request, user, at, "create", cur.lastrowid, {"title": v["title"], "kind": v["kind"]})
    return {"id": cur.lastrowid}


@router.put("/admin/breach-notices/{notice_id}")
def update_notice(notice_id: int, body: NoticeBody, request: Request, user: CurrentUser = Depends(primary_owner),
                  conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    v = _clean(body)
    with tx(conn):
        old = _load(conn, notice_id)
        if old["status"] == "closed":
            raise ApiError(409, "BREACH_NOTICE_CLOSED", "게시를 끝낸 안내는 고칠 수 없습니다. 새 안내를 쓰세요.")
        if old["status"] == "published":
            _require_complete(v)  # 게시된 안내에 빈 칸이 생기지 않게
        changed = [k for k in ("kind", "title", *FIELDS) if old[k] != v[k]]
        if changed:
            conn.execute(
                f"""UPDATE breach_notices SET kind = ?, title = ?, {", ".join(f"{f} = ?" for f in FIELDS)},
                    updated_at = ?, updated_by = ? WHERE id = ?""",
                (v["kind"], v["title"], *(v[f] for f in FIELDS), iso(at), user.id, notice_id))
            _audit(conn, request, user, at, "update", notice_id,
                   {"title": v["title"], "kind": v["kind"], "status": old["status"], "changed": changed})
    return {"ok": True}


@router.post("/admin/breach-notices/{notice_id}/publish")
def publish_notice(notice_id: int, request: Request, user: CurrentUser = Depends(primary_owner),
                   conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    with tx(conn):
        row = _load(conn, notice_id)
        if row["status"] != "draft":
            raise ApiError(409, "BREACH_NOTICE_NOT_DRAFT", "초안만 게시할 수 있습니다.")
        _require_complete(row)
        conn.execute("UPDATE breach_notices SET status = 'published', published_at = ?, updated_at = ?, updated_by = ? WHERE id = ?",
                     (iso(at), iso(at), user.id, notice_id))
        _audit(conn, request, user, at, "publish", notice_id, {"title": row["title"], "kind": row["kind"]})
    return {"ok": True}


@router.post("/admin/breach-notices/{notice_id}/close")
def close_notice(notice_id: int, request: Request, body: CloseBody | None = None, user: CurrentUser = Depends(primary_owner),
                 conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    with tx(conn):
        row = _load(conn, notice_id)
        if row["status"] != "published":
            raise ApiError(409, "BREACH_NOTICE_NOT_PUBLISHED", "게시 중인 안내만 끝낼 수 있습니다.")
        days = _days_posted(row, at)
        early = days < BREACH_NOTICE_MIN_DAYS
        if early and not (body or CloseBody()).early:
            raise ApiError(409, "BREACH_NOTICE_TOO_EARLY",
                           "게시한 지 {days}일입니다. {min}일이 되기 전에 끝내려면 한 번 더 확인해야 합니다.",
                           extra={"days_posted": days, "min_days": BREACH_NOTICE_MIN_DAYS},
                           params={"days": days, "min": BREACH_NOTICE_MIN_DAYS})
        conn.execute("UPDATE breach_notices SET status = 'closed', closed_at = ? WHERE id = ?", (iso(at), notice_id))
        _audit(conn, request, user, at, "close", notice_id, {"title": row["title"], "days_posted": days, "early": early})
    return {"ok": True}


@router.delete("/admin/breach-notices/{notice_id}")
def delete_notice(notice_id: int, request: Request, user: CurrentUser = Depends(primary_owner),
                  conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    with tx(conn):
        row = _load(conn, notice_id)
        if row["status"] != "draft":
            raise ApiError(409, "BREACH_NOTICE_NOT_DRAFT", "초안만 지울 수 있습니다. 게시한 안내는 기록으로 남습니다.")
        conn.execute("DELETE FROM breach_notices WHERE id = ?", (notice_id,))
        _audit(conn, request, user, at, "delete", notice_id, {"title": row["title"], "kind": row["kind"]})
    return {"ok": True}


# ---------- 개인별 유출 항목 조회 (머리말의 세 번째 표) ----------

# 조회 코드 글자 — 헷갈리는 0 · O · 1 · I 를 뺀 32글자
LOOKUP_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _norm_key(v: str) -> str:
    """식별값 — 전각 · 대소문자 · 빈칸 차이로 어긋나지 않게 맞춘다 (올릴 때와 조회할 때 같은 규칙)"""
    return " ".join(unicodedata.normalize("NFKC", v).split()).casefold()


def _norm_code(v: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKC", v).upper() if ch.isalnum())


def _new_code() -> str:
    return "".join(secrets.choice(LOOKUP_ALPHABET) for _ in range(BREACH_LOOKUP_CODE_LENGTH))


def _show_code(code: str) -> str:
    return "-".join(code[i:i + 4] for i in range(0, len(code), 4))


def _hashes(request: Request, msg: bytes) -> tuple[str, str]:
    """(지금 값 HMAC-SHA384, 옛 값 HMAC-SHA256). 새로 넣을 때는 지금 값, 찾을 때는 둘 다 — 2026-12-17 전 행은 옛 값으로 저장돼 있고
    식별값을 저장하지 않아 다시 만들 수 없다 (CNSA 2.0 로 올리며)"""
    box = request.app.state.secret_box
    return (hmac.new(box.lookup_key(), msg, hashlib.sha384).hexdigest(),
            hmac.new(box.legacy_lookup_key(), msg, hashlib.sha256).hexdigest())


def _lookup_hash(request: Request, notice_id: int, key: str, code: str) -> tuple[str, str]:
    return _hashes(request, f"{notice_id}\n{_norm_key(key)}\n{_norm_code(code)}".encode("utf-8"))


def _key_hash(request: Request, notice_id: int, key: str) -> tuple[str, str]:
    """같은 대상자를 두 번 올리지 않게 보는 값 — 앞에 'key' 를 붙여 _lookup_hash 와 겹치지 않게 한다"""
    return _hashes(request, f"key\n{notice_id}\n{_norm_key(key)}".encode("utf-8"))


class SubjectRow(BaseModel):
    key: str = ""
    items: str = ""


class SubjectsBody(BaseModel):
    rows: list[SubjectRow] = []


class LookupBody(BaseModel):
    key: str = Field("", max_length=BREACH_SUBJECT_KEY_MAX * 2)
    code: str = Field("", max_length=64)


@router.post("/admin/breach-notices/{notice_id}/subjects")
def add_subjects(notice_id: int, body: SubjectsBody, request: Request, response: Response,
                 user: CurrentUser = Depends(primary_owner), conn: sqlite3.Connection = Depends(get_conn),
                 at: datetime = Depends(now)):
    """대상자별 유출 항목을 더한다. 조회 코드는 이 응답에서만 볼 수 있다 — 저장하는 것은 HMAC 뿐이다."""
    if not 1 <= len(body.rows) <= BREACH_SUBJECT_UPLOAD_MAX:
        raise ApiError(400, "BREACH_SUBJECTS_COUNT", "대상자는 한 번에 1~{max}명까지 올릴 수 있습니다.",
                       params={"max": BREACH_SUBJECT_UPLOAD_MAX})
    cleaned: list[tuple[str, str]] = []
    seen: set[str] = set()
    for i, row in enumerate(body.rows, start=1):
        key, items = " ".join(row.key.split()), " ".join(row.items.split())
        norm = _norm_key(key)
        if not 1 <= len(norm) <= BREACH_SUBJECT_KEY_MAX or not 1 <= len(items) <= BREACH_SUBJECT_ITEMS_MAX:
            raise ApiError(400, "BREACH_SUBJECT_INVALID",
                           "{line}번째 줄: 식별값은 1~{key_max}자, 유출 항목은 1~{items_max}자여야 합니다.", extra={"line": i},
                           params={"line": i, "key_max": BREACH_SUBJECT_KEY_MAX, "items_max": BREACH_SUBJECT_ITEMS_MAX})
        if norm in seen:
            raise ApiError(400, "BREACH_SUBJECT_DUPLICATE", "{line}번째 줄: 같은 식별값이 위에 또 있습니다.", extra={"line": i},
                           params={"line": i})
        seen.add(norm)
        cleaned.append((key, items))
    codes = []
    with tx(conn):
        notice = _load(conn, notice_id)
        if notice["status"] == "closed":
            raise ApiError(409, "BREACH_NOTICE_CLOSED", "게시를 끝낸 안내는 고칠 수 없습니다. 새 안내를 쓰세요.")
        have = conn.execute("SELECT COUNT(*) FROM breach_notice_subjects WHERE notice_id = ?", (notice_id,)).fetchone()[0]
        if have + len(cleaned) > BREACH_SUBJECT_MAX:
            raise ApiError(409, "BREACH_SUBJECTS_FULL", "안내 하나의 대상자는 {max}명까지 둘 수 있습니다.",
                           params={"max": BREACH_SUBJECT_MAX})
        for i, (key, items) in enumerate(cleaned, start=1):
            kh = _key_hash(request, notice_id, key)
            if conn.execute("SELECT 1 FROM breach_notice_subjects WHERE notice_id = ? AND key_hash IN (?, ?)", (notice_id, *kh)).fetchone():
                # 하나라도 겹치면 이번 요청은 하나도 넣지 않는다 (트랜잭션을 되돌린다)
                raise ApiError(409, "BREACH_SUBJECT_EXISTS", "{line}번째 줄: 이미 올린 대상자입니다.", extra={"line": i},
                               params={"line": i})
            code = _new_code()
            conn.execute("INSERT INTO breach_notice_subjects (notice_id, lookup_hash, key_hash, items, created_at) VALUES (?, ?, ?, ?, ?)",
                         (notice_id, _lookup_hash(request, notice_id, key, code)[0], kh[0], items, iso(at)))
            codes.append({"key": key, "code": _show_code(code)})
        _audit(conn, request, user, at, "subjects_add", notice_id, {"title": notice["title"], "count": len(cleaned)})
    response.headers["Cache-Control"] = "no-store"  # 조회 코드가 든 응답
    return {"added": len(codes), "total": have + len(codes), "codes": codes}


@router.delete("/admin/breach-notices/{notice_id}/subjects")
def clear_subjects(notice_id: int, request: Request, user: CurrentUser = Depends(primary_owner),
                   conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    """대상자를 모두 지운다 — 잘못 올렸거나, 게시를 끝낸 뒤 더 둘 까닭이 없을 때. 나눠 준 조회 코드는 모두 못 쓰게 된다."""
    with tx(conn):
        notice = _load(conn, notice_id)
        n = conn.execute("DELETE FROM breach_notice_subjects WHERE notice_id = ?", (notice_id,)).rowcount
        _audit(conn, request, user, at, "subjects_clear", notice_id, {"title": notice["title"], "count": n})
    return {"removed": n}


def _lookup_fail_log(request: Request):
    from .auth_api import _FailLog  # 로그인 실패 묶기와 같은 방식 — 같은 단위 · 까닭은 LOGIN_FAIL_LOG_SECONDS 에 한 줄
    log_ = getattr(request.app.state, "breach_lookup_fail_log", None)
    if log_ is None:
        log_ = request.app.state.breach_lookup_fail_log = _FailLog()
    return log_


@router.post("/breach-notices/{notice_id}/lookup")
def lookup_subject(notice_id: int, body: LookupBody, request: Request, response: Response,
                   conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    """식별값 + 조회 코드로 자기 유출 항목을 본다. 인증 없이 받는다. 틀린 까닭은 가르지 않는다"""
    _guard_lookup(request, conn, at)
    response.headers["Cache-Control"] = "no-store"
    notice = conn.execute("SELECT id, kind, title FROM breach_notices WHERE id = ? AND status = 'published'", (notice_id,)).fetchone()
    if notice is None:
        raise ApiError(404, "BREACH_NOTICE_NOT_FOUND", "유출 안내를 찾을 수 없습니다.")
    row = None
    if _norm_key(body.key) and len(_norm_code(body.code)) == BREACH_LOOKUP_CODE_LENGTH:
        row = conn.execute("SELECT items FROM breach_notice_subjects WHERE notice_id = ? AND lookup_hash IN (?, ?)",
                           (notice_id, *_lookup_hash(request, notice_id, body.key, body.code))).fetchone()
    ip = client_ip(request)
    # 틀린 조회는 같은 대역 · 안내마다 묶어 한 줄로 남긴다 (6차 F34) — 맞힌 조회는 하나하나 남긴다
    merged = 0 if row else _lookup_fail_log(request).take(_count_unit(ip), str(notice_id))
    if merged is not None:
        with tx(conn):
            audit.append(conn, at=at, action="breach_notice.lookup" if row else "breach_notice.lookup_fail",
                         target_type="breach_notice", target_id=notice_id, client_ip=ip,
                         detail={"merged": merged} if merged else None)
    if row is None:
        return {"found": False}
    return {"found": True, "notice_id": notice_id, "kind": notice["kind"], "title": notice["title"], "items": row["items"]}
