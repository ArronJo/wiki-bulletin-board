"""IP 차단 (FR-165, 2026-11-26 요청자 지시) — 시스템 설정 `ip_block` 이 켜져 있으면 서버 입구에서 막는다.

판정 순서 (판정은 decide() 한 곳 — 서버 입구 · 바꾸기 전 자기 주소 확인 · 화면의 '지금 내 접속' 이 같이 쓴다):
  0. IP 차단이 꺼져 있으면                       → 허용
  1. 이 PC (127.0.0.1 · ::1)                     → 허용 — 서버끼리(Next.js · 동기화 서버)가 여기로 온다. 차단 목록에 넣을 수 없다
  2. 예외 허용 목록(ip_allow)의 범위 · 장소에 들면 → 허용 — 차단 목록 · 해외 차단 모두의 예외 (2026-11-26 요청자 지시)
  3. 차단 목록(ip_deny)의 범위 · 장소에 들면       → 막음 (해외 차단 켜짐 여부 · 사내망과 상관없이)
  4. 해외 IP 차단(`geo_block`)이 꺼져 있으면      → 허용
  5. 사내망(사설 주소)                             → 허용
  6. GEO_ALLOWED_COUNTRIES(한국)로 확인된 주소     → 허용
  7. 그 밖 — 해외 · 위치를 모르는 주소             → 막음 (요청자 결정)
나라 판정은 ip_geo.py (DB 의 IP 위치 표 — 외부 조회 없음).

- 막으면 403 IP_BLOCKED. 화면은 이 코드를 받으면 /blocked 안내로 간다 (frontend/src/lib/api.ts)
- 막힌 접속은 감사 로그 ip.block — 같은 주소는 IP_BLOCK_LOG_SECONDS 에 한 번만 (대량 접속으로 로그가 넘치지 않게)
- 화면으로 끌 수 없게 됐을 때: scripts/wiki-admin.sh ip-block-off (서버에서 직접, 감사 로그에 남는다)
"""
from __future__ import annotations

import ipaddress
import json
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field

from starlette.requests import Request
from starlette.types import ASGIApp, Receive, Scope, Send

from . import audit, i18n, ip_geo, proxy_trust
from .db import connect, tx
from .policy import GEO_ALLOWED_COUNTRIES, IP_BLOCK_LOG_SECONDS, IP_BLOCK_LOOKUP_SECONDS, IP_BLOCK_STATE_SECONDS

Network = ipaddress.IPv4Network | ipaddress.IPv6Network
MAX_CACHE = 50_000
LOOPBACK = (ipaddress.ip_network("127.0.0.0/8"), ipaddress.ip_network("::1/128"))


@dataclass
class Decision:
    allowed: bool
    reason: str            # off · local · deny · deny_place · open · private · allowlist · country · blocked_country · unknown
    country: str | None = None
    label: str = ""


@dataclass(frozen=True)
class Place:
    country: str
    region: str = ""
    city: str = ""

    def matches(self, loc: dict) -> bool:
        return (loc.get("country") == self.country and (not self.region or loc.get("region") == self.region)
                and (not self.city or loc.get("city") == self.city))


@dataclass
class State:
    on: bool = False
    geo: bool = False
    allow: list[Network] = field(default_factory=list)
    allow_places: list[Place] = field(default_factory=list)
    deny: list[Network] = field(default_factory=list)
    places: list[Place] = field(default_factory=list)
    read_at: float = 0.0


def parse_network(text: str) -> Network:
    """'203.0.113.7' · '203.0.113.0/24' · '2001:db8::/32' → 정규화한 범위. 틀리면 ValueError."""
    return ipaddress.ip_network(text.strip(), strict=False)


def touches_loopback(net: Network) -> bool:
    return any(net.version == lo.version and net.overlaps(lo) for lo in LOOPBACK)


def decide(ip: str | None, st: State, locate) -> Decision:
    if not st.on:
        return Decision(True, "off")
    try:
        addr = ipaddress.ip_address((ip or "").strip())
    except ValueError:
        if st.geo:
            return Decision(False, "unknown", label="주소를 읽을 수 없음")
        return Decision(True, "open", label="주소를 읽을 수 없음")
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    if addr.is_loopback:
        return Decision(True, "local", label="이 PC")
    if any(addr in n for n in st.allow):
        return Decision(True, "allowlist", label="예외 허용 목록의 주소")
    loc: dict | None = None
    if st.allow_places and addr.is_global:
        loc = locate(str(addr))
        if any(p.matches(loc) for p in st.allow_places):
            return Decision(True, "allowlist_place", loc.get("country"), loc.get("label", ""))
    if any(addr in n for n in st.deny):
        return Decision(False, "deny", label="차단 목록의 주소")
    if st.places and addr.is_global:
        loc = loc or locate(str(addr))
        hit = next((p for p in st.places if p.matches(loc)), None)
        if hit:
            return Decision(False, "deny_place", loc.get("country"), loc.get("label", ""))
    if not st.geo:
        return Decision(True, "open", label="차단 목록에 없음")
    if not addr.is_global:
        return Decision(True, "private", label="사내망 (사설 주소)")
    loc = loc or locate(str(addr))
    if loc["country"] is None:
        return Decision(False, "unknown", label=loc["label"])
    if loc["country"] in GEO_ALLOWED_COUNTRIES:
        return Decision(True, "country", loc["country"], loc["label"])
    return Decision(False, "blocked_country", loc["country"], loc["label"])


def read_state(conn) -> State:
    from .system_api import get_setting  # 순환 import 를 피한다 (system_api → ip_block)
    deny = conn.execute("SELECT kind, network, country, region, city FROM ip_deny ORDER BY id").fetchall()
    allow = conn.execute("SELECT kind, network, country, region, city FROM ip_allow ORDER BY id").fetchall()
    return State(
        on=get_setting(conn, "ip_block") == "on",
        geo=get_setting(conn, "geo_block") == "on",
        allow=[parse_network(r["network"]) for r in allow if r["kind"] == "network"],
        allow_places=[Place(r["country"], r["region"], r["city"]) for r in allow if r["kind"] == "place"],
        deny=[parse_network(r["network"]) for r in deny if r["kind"] == "network"],
        places=[Place(r["country"], r["region"], r["city"]) for r in deny if r["kind"] == "place"],
        read_at=time.monotonic(),
    )


class IpGate:
    """서버 입구의 판정기. 설정 · 목록은 IP_BLOCK_STATE_SECONDS 마다(또는 바꾼 직후 reload) 다시 읽고,
    주소별 위치 판정은 IP_BLOCK_LOOKUP_SECONDS 동안 다시 쓴다."""

    def __init__(self, db_path) -> None:
        self.db_path = db_path
        self._lock = threading.Lock()
        self.state = State()
        self._lookups: OrderedDict[str, tuple[dict, float]] = OrderedDict()
        self._logged: OrderedDict[str, float] = OrderedDict()

    def reload(self) -> None:
        conn = connect(self.db_path)
        try:
            st = read_state(conn)
        finally:
            conn.close()
        with self._lock:
            self.state = st
            self._lookups.clear()

    def locate(self, ip: str) -> dict:
        now = time.monotonic()
        with self._lock:
            hit = self._lookups.get(ip)
            if hit and now - hit[1] < IP_BLOCK_LOOKUP_SECONDS:
                return hit[0]
        conn = connect(self.db_path)
        try:
            loc = ip_geo.locate(ip, conn)
        finally:
            conn.close()
        with self._lock:
            self._lookups[ip] = (loc, now)
            while len(self._lookups) > MAX_CACHE:
                self._lookups.popitem(last=False)
        return loc

    def check(self, ip: str | None) -> Decision:
        if time.monotonic() - self.state.read_at > IP_BLOCK_STATE_SECONDS:
            self.reload()
        return decide(ip, self.state, self.locate)

    def should_log(self, ip: str | None) -> bool:
        key, now = ip or "-", time.monotonic()
        with self._lock:
            last = self._logged.get(key)
            if last is not None and now - last < IP_BLOCK_LOG_SECONDS:
                return False
            self._logged[key] = now
            self._logged.move_to_end(key)
            while len(self._logged) > MAX_CACHE:
                self._logged.popitem(last=False)
        return True


MESSAGES = {
    "deny": i18n.Msg("접속이 막힌 주소입니다. 관리자에게 문의하세요."),
    "deny_place": i18n.Msg("접속이 막힌 지역입니다. 관리자에게 문의하세요."),
    "blocked_country": i18n.Msg("해외에서는 접속할 수 없습니다."),
    "unknown": i18n.Msg("위치를 확인할 수 없는 주소에서는 접속할 수 없습니다."),
}


def _ip_of(scope: Scope) -> str | None:
    """deps.client_ip 와 같은 규칙 — nginx 가 덮어쓴 X-Forwarded-For 의 맨 뒤, 없으면 직접 붙은 주소."""
    h = {k: v.decode("latin-1") for k, v in scope.get("headers") or [] if k in (b"x-forwarded-for", proxy_trust.HEADER.encode())}
    fwd = proxy_trust.forwarded_ip(h.get(b"x-forwarded-for"), h.get(proxy_trust.HEADER.encode()))
    if fwd:
        return fwd
    client = scope.get("client")
    return client[0] if client else None


class IpBlockMiddleware:
    def __init__(self, app: ASGIApp, gate: IpGate, clock) -> None:
        self.app = app
        self.gate = gate
        self.clock = clock

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        ip = _ip_of(scope)
        d = self.gate.check(ip)
        if d.allowed:
            await self.app(scope, receive, send)
            return
        if self.gate.should_log(ip):
            conn = connect(self.gate.db_path)
            try:
                with tx(conn):
                    audit.append(conn, at=self.clock(), action="ip.block",
                                 detail={"reason": d.reason, "country": d.country, "path": scope.get("path", "")[:200]},
                                 client_ip=ip, user_agent=None)
            finally:
                conn.close()
        body = json.dumps({"code": "IP_BLOCKED", "reason": d.reason, "message": MESSAGES.get(d.reason, i18n.Msg("접속할 수 없는 주소입니다.")).render(i18n.locale_of(Request(scope)))},
                          ensure_ascii=False).encode()
        await send({"type": "http.response.start", "status": 403,
                    "headers": [(b"content-type", b"application/json; charset=utf-8"), (b"content-length", str(len(body)).encode()),
                                (b"cache-control", b"no-store")]})
        await send({"type": "http.response.body", "body": body})
