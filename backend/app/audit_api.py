"""감사 로그 보기 — 관리자 전용, 읽기만 (docs/design/05. API 명세.md §2-12, FR-98 · 99, D-33)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from functools import lru_cache

from ua_parser import parse as parse_ua

from fastapi import APIRouter, Depends, Request

from . import audit
from .db import iso, tx
from .deps import client_ip, get_conn, now
from .errors import ApiError
from .sessions import CurrentUser, admin_user

router = APIRouter(prefix="/api/admin/audit")
PAGE_SIZE = 50


def _iso(v: str | None, name: str) -> str | None:
    if not v:
        return None
    try:
        d = datetime.fromisoformat(v.replace("Z", "+00:00"))
        return iso(d if d.tzinfo else d.replace(tzinfo=timezone.utc))  # 시간대가 없으면 UTC 로 본다
    except (ValueError, OverflowError):
        raise ApiError(400, "INVALID_INPUT", "{name} 형식이 올바르지 않습니다.", params={"name": name}) from None


def _version(v) -> str | None:
    parts = [p for p in (v.major, v.minor, v.patch, v.patch_minor) if p]
    return ".".join(parts) or None


def _os_version_from_hint(os_name: str | None, platform_version: str | None) -> str | None:
    """Sec-CH-UA-Platform-Version → 화면에 보일 OS 버전. 판단할 수 없으면 None (그러면 UA 값을 쓴다).

    데스크톱 UA 의 OS 부분은 OS 마다 고정값이다 — "Windows NT 10.0" · "Intel Mac OS X 10_15_7" · "X11; Linux x86_64"
    (https://www.chromium.org/updates/ua-reduction/#token-reference). 그래서 OS 마다 이 힌트로 바로잡는다:
      - Windows: 힌트는 Windows 판이 아니라 API 계약 버전이다. 1~10 → 10, 13 이상 → 11, 그 밖(0 · 11 · 12)은 모름
        (https://learn.microsoft.com/en-us/microsoft-edge/web-platform/how-to-detect-win11)
      - macOS 등 그 밖의 OS: 힌트가 OS 버전 그대로다 (예 "15.1.0" → "15.1")
      - Linux: 브라우저가 늘 빈 값을 보낸다 — 판을 알 수 없어 UA 값(버전 없음)을 그대로 쓴다
        (https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Sec-CH-UA-Platform-Version)
    """
    if not os_name or not platform_version:
        return None
    if os_name == "Windows":
        major = int(platform_version.split(".")[0])
        if major >= 13:
            return "11"
        if 1 <= major <= 10:
            return "10"
        return None
    parts = platform_version.split(".")
    while len(parts) > 1 and parts[-1] == "0":  # 15.1.0 → 15.1, 26.0.0 → 26
        parts.pop()
    return ".".join(parts)


@lru_cache(maxsize=1024)
def describe_ua(ua: str | None, platform_version: str | None = None) -> dict:
    """User-Agent 원문 → 브라우저 · OS 이름과 버전 (ua-parser · uap-core 규칙). 모르면 None.

    OS 버전은 Client Hint(platform_version)가 있으면 그것으로 바로잡는다 — OS 별 규칙은 _os_version_from_hint (D-35)."""
    if not ua:
        return {"browser": None, "browser_version": None, "os": None, "os_version": None}
    r = parse_ua(ua)
    b, o = r.user_agent, r.os
    os_name = o.family if o and o.family != "Other" else None
    os_version = _os_version_from_hint(os_name, platform_version) or (_version(o) if o else None)
    return {
        "browser": b.family if b and b.family != "Other" else None,
        "browser_version": _version(b) if b else None,
        "os": os_name,
        "os_version": os_version,
    }


@router.get("")
def list_logs(request: Request, action: str | None = None, actor: str | None = None, outcome: str | None = None,
              since: str | None = None, until: str | None = None, before_id: int | None = None,
              user: CurrentUser = Depends(admin_user), conn: sqlite3.Connection = Depends(get_conn),
              at: datetime = Depends(now)):
    """최신순. before_id 로 이어서 본다. 처음 열거나 조건을 바꾼 요청은 열람 사실을 남긴다 — 이어 보기(before_id)여도 이 사람이
    마지막으로 남긴 열람의 조건과 다르면 남긴다. before_id 는 화면이 보내는 값이라, 그것만 보고 건너뛰면 늘 붙여 보내 기록 없이
    읽을 수 있었다 (6차 F16)"""
    since_iso, until_iso = _iso(since, "since"), _iso(until, "until")
    if outcome not in (None, "", "success", "failure"):
        raise ApiError(400, "INVALID_INPUT", "outcome 은 success 또는 failure 입니다.")
    detail = {k: v for k, v in {"action": action, "actor": actor, "outcome": outcome,
                                "since": since_iso, "until": until_iso}.items() if v}
    last = conn.execute("SELECT detail_json FROM audit_logs WHERE action = 'audit.view' AND actor_user_id = ? ORDER BY id DESC LIMIT 1",
                        (user.id,)).fetchone()
    if before_id is None or last is None or json.loads(last[0] or "{}") != detail:
        with tx(conn):
            audit.append(conn, at=at, action="audit.view", actor_user_id=user.id, actor_login_id=user.login_id,
                         target_type="audit", detail=detail, client_ip=client_ip(request))
    where, args = [], []
    if action:
        where.append("action = ?"), args.append(action)
    if actor:
        where.append("actor_login_id = ?"), args.append(actor.strip().lower())
    if outcome:
        fails = sorted(audit.FAILURE_ACTIONS)
        where.append(f"action {'' if outcome == 'failure' else 'NOT '}IN ({','.join('?' * len(fails))})")
        args.extend(fails)
    if since_iso:
        where.append("at >= ?"), args.append(since_iso)
    if until_iso:
        where.append("at < ?"), args.append(until_iso)
    if before_id is not None:
        where.append("id < ?"), args.append(before_id)
    sql = "SELECT * FROM audit_logs" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id DESC LIMIT ?"
    rows = conn.execute(sql, [*args, PAGE_SIZE + 1]).fetchall()
    more = len(rows) > PAGE_SIZE
    items = [
        {"id": r["id"], "at": r["at"], "actor_login_id": r["actor_login_id"], "action": r["action"],
         "outcome": audit.outcome(r["action"]),
         "target_type": r["target_type"], "target_id": r["target_id"], "client_ip": r["client_ip"],
         "user_agent": r["user_agent"], "ua_platform_version": r["ua_platform_version"],
         **describe_ua(r["user_agent"], r["ua_platform_version"]),
         "detail": json.loads(r["detail_json"]) if r["detail_json"] else None}
        for r in rows[:PAGE_SIZE]
    ]
    actions = [a for (a,) in conn.execute("SELECT DISTINCT action FROM audit_logs ORDER BY action")]
    return {"items": items, "next_before_id": items[-1]["id"] if more else None, "actions": actions}


@router.get("/verify")
def verify(user: CurrentUser = Depends(admin_user), conn: sqlite3.Connection = Depends(get_conn)):
    """사슬 전체를 이 서버의 감사 키로 다시 계산해 본다 (03 §7-3)."""
    broken = audit.verify_chain(conn)
    total = conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0]
    anchor = audit.anchor_state(conn)  # 'mismatch' 면 끝부분이 잘렸다 (보안 점검 L3)
    return {"ok": broken is None and anchor != "mismatch", "broken_at": broken, "rows": total, "anchor": anchor}
