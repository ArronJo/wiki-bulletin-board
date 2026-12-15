"""접속 주소(IP) → 나라 · 지역 (디바이스 관리, FR-159). 교체할 수 있는 경계 — 위치 데이터 출처는 이 파일과 ip_location_load.py 에서만 다룬다.

- 이 PC (127.0.0.1 · ::1) · 사내망(사설 주소 10/8 · 172.16/12 · 192.168/16 · fc00::/7 등)은 위치 데이터가 있어도 나라 · 지역을 알 수 없다
- 인터넷 주소는 DB 의 IP 위치 표(schema_029)에서 찾는다. 표는 관리자가 화면(IP 위치 데이터 → 업로드)에서 출처 파일로 넣는다 (ip_location_load.py)
- 표가 비어 있으면 '위치 미확인 — 위치 데이터 없음'
외부 위치 조회 API 는 쓰지 않는다 (망분리 · 접속 주소가 밖으로 나간다).
"""

from __future__ import annotations

import ipaddress
import sqlite3

ATTRIBUTION = {"text": "IP Geolocation by DB-IP", "href": "https://db-ip.com"}  # CC BY 4.0 표기 조건 (ip_location_load.py)


def _find(conn: sqlite3.Connection, addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> sqlite3.Row | None:
    if addr.version == 4:
        q, key = "SELECT place_id FROM ip_v4 WHERE start <= ? ORDER BY start DESC LIMIT 1", int(addr)
    else:
        q, key = "SELECT place_id FROM ip_v6 WHERE start <= ? ORDER BY start DESC LIMIT 1", addr.packed
    hit = conn.execute(q, (key,)).fetchone()
    if hit is None:
        return None
    return conn.execute("SELECT country, region, city FROM ip_places WHERE id = ?", (hit[0],)).fetchone()


def locate(ip: str | None, conn: sqlite3.Connection | None = None) -> dict:
    """{"scope": local|private|public|unknown, "country": ISO 두 글자|None, "region", "city", "label": 표에 없을 때 쓸 한 줄}"""
    try:
        addr = ipaddress.ip_address((ip or "").strip())
    except ValueError:
        return {"scope": "unknown", "country": None, "region": None, "city": None, "label": "주소 없음"}
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    if addr.is_loopback:
        return {"scope": "local", "country": None, "region": None, "city": None, "label": "이 PC"}
    if not addr.is_global:
        return {"scope": "private", "country": None, "region": None, "city": None, "label": "사내망 (사설 주소)"}
    place = _find(conn, addr) if conn is not None else None
    if place is None or place["country"] == "ZZ":
        return {"scope": "public", "country": None, "region": None, "city": None, "label": "위치 미확인 — 위치 데이터 없음"}
    return {"scope": "public", "country": place["country"], "region": place["region"] or None, "city": place["city"] or None,
            "label": " · ".join(x for x in (place["country"], place["region"], place["city"]) if x)}


def source(conn: sqlite3.Connection) -> dict | None:
    """지금 들어 있는 위치 데이터 — 없으면 None. 화면은 있을 때만 출처를 표기한다."""
    r = conn.execute("SELECT provider, file_name, loaded_at FROM ip_location_source WHERE id = 1").fetchone()
    if r is None:
        return None
    return {"provider": r["provider"], "file": r["file_name"], "loaded_at": r["loaded_at"], "attribution": ATTRIBUTION}
