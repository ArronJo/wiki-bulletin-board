"""디바이스 관리 (FR-159) — 내가 로그인한 기기 · 접속 주소 · 위치. 본인 것만 본다.

- 지금 기기: 이 요청의 세션 (로그인 시각 · 마지막 사용 · 주소 · 브라우저)
- 로그인 기록: 감사 로그의 내 auth.login · auth.session_replaced (지우거나 고칠 수 없는 기록에서 읽는다)
- 직전 · 전전 로그인 (2026-12-03 요청자 지시): 계정 메뉴(아이디를 누르면)에 — 지금 로그인보다 앞선 내 로그인 두 번
- 한 사람 한 세션 (FR-158) 이라 지금 로그인된 기기는 언제나 하나다. 기기 관리(끊기 · 이름 붙이기 등)는 아직 정하지 않았다
"""

from __future__ import annotations

import json
import sqlite3

from fastapi import APIRouter, Depends, Request

from . import i18n, ip_geo
from .audit_api import describe_ua
from .deps import get_conn
from .policy import DEVICE_HISTORY_LIMIT, SESSION_IDLE_TIMEOUT, SESSION_MAX_LIFETIME
from .db import iso, parse_iso
from .sessions import CurrentUser, current_user

router = APIRouter(prefix="/api/me/devices")


def _device(ua: str | None, platform_version: str | None) -> dict:
    d = describe_ua(ua, platform_version)
    return {"browser": d["browser"], "browser_version": d["browser_version"], "os": d["os"], "os_version": d["os_version"]}


@router.get("")
def list_devices(request: Request, user: CurrentUser = Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    lang = i18n.locale_of(request)  # 위치 이름표(이 PC · 사내망 …)를 화면 언어로
    s = conn.execute("SELECT created_at, last_seen_at, client_ip, user_agent, ua_platform_version FROM sessions WHERE id_hash = ?",
                     (user.session_hash,)).fetchone()
    current = None
    if s is not None:
        ip, ua, pv = s["client_ip"], s["user_agent"], s["ua_platform_version"]
        if ip is None and ua is None:
            # schema_028 전에 로그인한 세션 — 기기 정보가 없다. 같은 시각의 내 로그인 기록(감사 로그)에서 채운다
            log = conn.execute("""SELECT client_ip, user_agent, ua_platform_version FROM audit_logs
                                  WHERE actor_user_id = ? AND action = 'auth.login' AND at = ? ORDER BY id DESC LIMIT 1""",
                               (user.id, s["created_at"])).fetchone()
            if log is not None:
                ip, ua, pv = log["client_ip"], log["user_agent"], log["ua_platform_version"]
        current = {"logged_in_at": s["created_at"], "last_seen_at": s["last_seen_at"],
                   "expires_at": iso(min(parse_iso(s["last_seen_at"]) + SESSION_IDLE_TIMEOUT,
                                         parse_iso(s["created_at"]) + SESSION_MAX_LIFETIME)),
                   "ip": ip, "location": i18n.localized_location(ip_geo.locate(ip, conn), lang), **_device(ua, pv)}
    rows = conn.execute(
        """SELECT at, action, client_ip, user_agent, ua_platform_version, detail_json FROM audit_logs
           WHERE actor_user_id = ? AND action IN ('auth.login', 'auth.session_replaced')
           ORDER BY id DESC LIMIT ?""", (user.id, DEVICE_HISTORY_LIMIT)).fetchall()
    history = []
    marked = False  # 최신순으로 처음 맞는 로그인 한 줄만 '지금 이 기기' — 같은 시각 로그인이 둘이어도 하나만
    for r in rows:
        detail = json.loads(r["detail_json"]) if r["detail_json"] else {}
        is_current = (not marked and current is not None and r["action"] == "auth.login"
                      and r["at"] == current["logged_in_at"] and r["client_ip"] == current["ip"])
        marked = marked or is_current
        history.append({"at": r["at"], "kind": "login" if r["action"] == "auth.login" else "replaced",
                        "ip": r["client_ip"], "location": i18n.localized_location(ip_geo.locate(r["client_ip"], conn), lang),
                        "current": is_current,
                        "replaced_sessions": detail.get("sessions"),
                        **_device(r["user_agent"], r["ua_platform_version"])})
    return {"single_session": True, "current": current, "history": history, "history_limit": DEVICE_HISTORY_LIMIT,
            "location_source": ip_geo.source(conn)}


RECENT_LOGINS = 2  # 계정 메뉴에 보이는 앞선 로그인 수 — 직전 · 전전


@router.get("/recent-logins")
def recent_logins(request: Request, user: CurrentUser = Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    """지금 로그인보다 앞선 내 로그인 성공 기록 두 번 (감사 로그 auth.login, 최신 먼저). 평소와 다른 주소 · 기기를 본인이 알아채게"""
    lang = i18n.locale_of(request)
    s = conn.execute("SELECT created_at FROM sessions WHERE id_hash = ?", (user.session_hash,)).fetchone()
    # 지금 세션의 로그인 기록 = 세션을 만든 시각과 같은 내 auth.login (devices 목록과 같은 맞춤). 그보다 앞선 번호만 본다.
    # 맞는 기록이 없으면(예전 세션) 세션을 만든 시각보다 앞선 로그인만 본다
    created = s["created_at"] if s else None
    me = conn.execute("SELECT MAX(id) FROM audit_logs WHERE actor_user_id = ? AND action = 'auth.login' AND at = ?",
                      (user.id, created)).fetchone()[0] if created else None
    if me is not None:
        where, arg = "id < ?", me
    else:
        where, arg = "at < ?", created or "9999"
    rows = conn.execute(f"""SELECT at, client_ip, user_agent, ua_platform_version FROM audit_logs
                            WHERE actor_user_id = ? AND action = 'auth.login' AND {where} ORDER BY id DESC LIMIT ?""",
                        (user.id, arg, RECENT_LOGINS)).fetchall()
    return {"logins": [{"at": r["at"], "ip": r["client_ip"],
                        "location": i18n.localized_location(ip_geo.locate(r["client_ip"], conn), lang),
                        **_device(r["user_agent"], r["ua_platform_version"])} for r in rows]}
