"""IP 차단 — 차단 목록 · 예외 허용 목록(차단 목록 · 해외 차단 모두의 예외) · 고를 수 있는 접속 기록 · 지금 내 접속 판정 (FR-165).
켜고 끄기는 system_api.py 의 설정 `ip_block`(IP 차단) · `geo_block`(그 안의 해외 IP 차단).

primary-owner 만 바꾼다 (보는 것은 관리자 모두). 바꿀 때마다 감사 로그 system.ip_deny · system.ip_allow.
바꾼 뒤 지금 접속한 주소가 막히게 되면 바꾸지 않는다 (409 IP_SELF_BLOCK) — 켜기도 같은 확인 (system_api.write_setting).
"""
from __future__ import annotations

import sqlite3
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from . import audit, i18n, ip_geo
from .db import iso, tx
from .deps import client_ip, get_conn, now
from .errors import ApiError
from .i18n import Msg
from .ip_block import Place, State, decide, parse_network, read_state, touches_loopback
from .policy import GEO_ALLOW_MAX, GEO_ALLOWED_COUNTRIES, IP_BLOCK_NOTE_MAX, IP_DENY_MAX, IP_SEEN_DAYS, IP_SEEN_LIMIT
from .sessions import CurrentUser, admin_user
from .signup_api import primary_owner

router = APIRouter(prefix="/api")


def _locator(conn: sqlite3.Connection):
    return lambda a: ip_geo.locate(a, conn)


def _me(request: Request, conn: sqlite3.Connection, st: State) -> dict:
    ip = client_ip(request)
    d = decide(ip, st, _locator(conn))
    label = i18n.translate(d.label, None, i18n.locale_of(request)) if d.label else d.label  # 이 PC · 사내망 … 을 화면 언어로
    return {"ip": ip, "allowed": d.allowed, "reason": d.reason, "country": d.country, "label": label}


def refuse_self_block(request: Request, conn: sqlite3.Connection, st: State) -> None:
    """바꾼 뒤의 상태(st)로 이 요청을 보낸 사람이 막히면 거절한다 — 바꾸자마자 화면에서 되돌릴 수 없게 되는 것을 막는다."""
    me = _me(request, conn, st)
    if not me["allowed"]:
        raise ApiError(409, "IP_SELF_BLOCK",
                       "지금 접속한 주소({ip} · {label})가 막히게 됩니다. "
                       "차단 목록을 고치거나 이 주소를 예외 허용 목록에 먼저 넣으세요.",
                       params={"ip": me["ip"], "label": Msg(me["label"] or "위치 미확인")})


def _note(v: str) -> str:
    n = " ".join(v.split())
    if len(n) > IP_BLOCK_NOTE_MAX:
        raise ApiError(400, "INVALID_NOTE", "설명은 {max}자 이하여야 합니다.", params={"max": IP_BLOCK_NOTE_MAX})
    return n


def _network(v: str):
    try:
        return parse_network(v)
    except ValueError:
        raise ApiError(400, "INVALID_NETWORK", "주소 형식이 맞지 않습니다. 예) 203.0.113.7 · 203.0.113.0/24 · 2001:db8::/32") from None


def _rows(conn: sqlite3.Connection, table: str) -> list[dict]:
    return [dict(r) for r in conn.execute(
        f"""SELECT t.id, t.kind, t.network, t.country, t.region, t.city, t.note, t.source, t.created_at,
                   u.login_id AS created_by
            FROM {table} t LEFT JOIN users u ON u.id = t.created_by ORDER BY t.id""")]


def _out(conn: sqlite3.Connection, request: Request) -> dict:
    st = read_state(conn)
    ranges = conn.execute("SELECT ranges FROM ip_location_source WHERE id = 1").fetchone()
    return {
        "on": st.on, "geo": st.geo,
        "allowed_countries": sorted(GEO_ALLOWED_COUNTRIES),
        "allow": _rows(conn, "ip_allow"),
        "deny": _rows(conn, "ip_deny"),
        "me": _me(request, conn, st),
        # 켰다고 치고 판정한 지금 내 접속 — 켜기 전에 자기가 막히는지 볼 수 있게
        "me_if_on": _me(request, conn, replace(st, on=True)),
        "data": {"source": ip_geo.source(conn), "ranges": ranges["ranges"] if ranges else 0},
    }


@router.get("/admin/ip-block")
def read_block(request: Request, user: CurrentUser = Depends(admin_user), conn: sqlite3.Connection = Depends(get_conn)):
    return _out(conn, request)


class EntryBody(BaseModel):
    network: str = ""                 # 주소 · 범위 — 직접 입력 · 접속 기록에서
    country: str = ""                 # 장소 — IP 위치 데이터에서 (나라 [· 지역 [· 도시]])
    region: str = ""
    city: str = ""
    note: str = ""
    source: Literal["manual", "location", "access"] = "manual"


# 차단 목록(ip_deny)과 예외 허용 목록(ip_allow)은 모양이 같다 — 넣고 빼는 길도 하나로 둔다
LISTS = {
    "deny": {"table": "ip_deny", "action": "system.ip_deny", "max": IP_DENY_MAX, "name": Msg("차단 목록")},
    "allow": {"table": "ip_allow", "action": "system.ip_allow", "max": GEO_ALLOW_MAX, "name": Msg("예외 허용 목록")},
}


def _add(which: str, body: EntryBody, request: Request, user: CurrentUser, conn: sqlite3.Connection, at: datetime) -> dict:
    L = LISTS[which]
    note = _note(body.note)
    with tx(conn):
        if conn.execute(f"SELECT COUNT(*) FROM {L['table']}").fetchone()[0] >= L["max"]:
            raise ApiError(409, "IP_LIST_FULL", "{name}은 {max}개까지 둘 수 있습니다.",
                           params={"name": L["name"], "max": L["max"]})
        st = read_state(conn)
        if body.network.strip():
            net = _network(body.network)
            if which == "deny" and touches_loopback(net):
                raise ApiError(400, "INVALID_NETWORK", "이 PC 주소(127.0.0.0/8 · ::1)는 막을 수 없습니다 — 위키 서버끼리 쓰는 주소입니다.")
            if conn.execute(f"SELECT 1 FROM {L['table']} WHERE kind = 'network' AND network = ?", (str(net),)).fetchone():
                raise ApiError(409, "IP_LIST_EXISTS", "이미 있는 범위입니다: {net}", params={"net": str(net)})
            if which == "deny":  # 예외를 넣는 것은 덜 막힐 뿐이라 자기 확인이 필요 없다
                refuse_self_block(request, conn, replace(st, deny=[*st.deny, net]))
            row = ("network", str(net), None, "", "")
        else:
            country = body.country.strip().upper()
            if len(country) != 2 or not country.isalpha():
                raise ApiError(400, "INVALID_PLACE", "주소 또는 나라를 고르세요.")
            region, city = body.region.strip()[:200], body.city.strip()[:200]
            if city and not region:
                raise ApiError(400, "INVALID_PLACE", "도시를 고를 때는 지역도 함께 고르세요.")
            if conn.execute(f"SELECT 1 FROM {L['table']} WHERE kind = 'place' AND country = ? AND region = ? AND city = ?",
                            (country, region, city)).fetchone():
                raise ApiError(409, "IP_LIST_EXISTS", "이미 있는 장소입니다.")
            if which == "deny":
                refuse_self_block(request, conn, replace(st, places=[*st.places, Place(country, region, city)]))
            row = ("place", None, country, region, city)
        cur = conn.execute(
            f"""INSERT INTO {L['table']} (kind, network, country, region, city, note, source, created_at, created_by)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""", (*row, note, body.source, iso(at), user.id))
        audit.append(conn, at=at, action=L["action"], actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type=L["table"], target_id=cur.lastrowid,
                     detail={"op": "add", "kind": row[0], "network": row[1], "country": row[2], "region": row[3], "city": row[4],
                             "note": note, "source": body.source},
                     client_ip=client_ip(request))
    request.app.state.ip_gate.reload()
    return _out(conn, request)


def _remove(which: str, entry_id: int, request: Request, user: CurrentUser, conn: sqlite3.Connection, at: datetime) -> dict:
    L = LISTS[which]
    with tx(conn):
        row = conn.execute(f"SELECT * FROM {L['table']} WHERE id = ?", (entry_id,)).fetchone()
        if row is None:
            raise ApiError(404, "IP_LIST_NOT_FOUND", "항목을 찾을 수 없습니다.")
        if which == "allow":  # 예외를 빼면 더 막힐 수 있다 — 차단 목록에서 빼는 것은 덜 막힐 뿐이라 확인하지 않는다
            st = read_state(conn)
            if row["kind"] == "network":
                st = replace(st, allow=[n for n in st.allow if str(n) != row["network"]])
            else:
                gone = Place(row["country"], row["region"], row["city"])
                st = replace(st, allow_places=[p for p in st.allow_places if p != gone])
            refuse_self_block(request, conn, st)
        conn.execute(f"DELETE FROM {L['table']} WHERE id = ?", (entry_id,))
        audit.append(conn, at=at, action=L["action"], actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type=L["table"], target_id=entry_id,
                     detail={"op": "remove", "kind": row["kind"], "network": row["network"], "country": row["country"],
                             "region": row["region"], "city": row["city"], "note": row["note"]},
                     client_ip=client_ip(request))
    request.app.state.ip_gate.reload()
    return _out(conn, request)


@router.post("/admin/ip-block/{which}")
def add_entry(which: Literal["deny", "allow"], body: EntryBody, request: Request, user: CurrentUser = Depends(primary_owner),
              conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    return _add(which, body, request, user, conn, at)


@router.delete("/admin/ip-block/{which}/{entry_id}")
def remove_entry(which: Literal["deny", "allow"], entry_id: int, request: Request, user: CurrentUser = Depends(primary_owner),
                 conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    return _remove(which, entry_id, request, user, conn, at)


@router.get("/admin/ip-block/seen")
def seen(request: Request, days: int = IP_SEEN_DAYS, user: CurrentUser = Depends(admin_user), conn: sqlite3.Connection = Depends(get_conn),
         at: datetime = Depends(now)):
    """차단 · 예외 허용 목록에 고를 접속 기록 — 최근 days 일 감사 로그의 접속 주소별 로그인 성공 · 실패 · 막힘 수. 실패가 많은 순."""
    days = max(1, min(days, 365))
    rows = conn.execute(
        """SELECT client_ip AS ip, COUNT(*) AS events,
                  SUM(action = 'auth.login') AS logins,
                  SUM(action IN ('auth.login_fail', 'auth.lock', 'auth.throttle')) AS failures,
                  SUM(action = 'ip.block') AS blocked,
                  MAX(at) AS last_at
           FROM audit_logs WHERE client_ip IS NOT NULL AND client_ip <> '' AND at >= ?
           GROUP BY client_ip ORDER BY failures DESC, last_at DESC LIMIT ?""",
        (iso(at - timedelta(days=days)), IP_SEEN_LIMIT)).fetchall()
    st = read_state(conn)

    def listed(ip: str, nets) -> bool:
        try:
            net = parse_network(ip)
        except ValueError:
            return False
        return any(net.version == n.version and net.subnet_of(n) for n in nets)

    out = []
    lang = i18n.locale_of(request)
    for r in rows:
        loc = ip_geo.locate(r["ip"], conn)
        out.append({**dict(r), "location": i18n.translate(loc["label"], None, lang), "scope": loc["scope"],
                    "denied": listed(r["ip"], st.deny), "allowed": listed(r["ip"], st.allow)})
    return {"days": days, "limit": IP_SEEN_LIMIT, "rows": out}
