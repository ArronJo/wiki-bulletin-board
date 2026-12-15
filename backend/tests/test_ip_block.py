"""IP 차단 (FR-165) — 차단 목록(주소 · 장소)은 켜져 있으면 언제나, 해외 IP 차단은 그 위에 해외 · 위치 미확인까지."""
from __future__ import annotations

import ipaddress

from app import cli
from app.db import connect
from tests.conftest import do_setup

KR, KR2, US, UNKNOWN, PRIVATE = "1.1.1.9", "1.1.1.77", "8.8.8.8", "1.0.0.1", "10.1.2.3"


def _seed(settings):
    conn = connect(settings.db_path)
    with conn:
        conn.execute("INSERT INTO ip_places (id, country, region, city) VALUES (1, 'KR', 'Seoul', 'Seoul'), (2, 'US', 'California', 'LA')")
        conn.execute("INSERT INTO ip_v4 (start, place_id) VALUES (?, 1), (?, 2)",
                     (int(ipaddress.ip_address("1.1.1.0")), int(ipaddress.ip_address("8.8.8.0"))))
    conn.close()


def _h(ip):
    return {"X-Forwarded-For": ip}


def _set(client, key, value, ip=KR):
    return client.put(f"/api/admin/settings/{key}", json={"value": value}, headers=_h(ip))


def _get(client, ip):
    return client.get("/api/health", headers=_h(ip)).status_code


def _start(env):
    client, clock, console, settings = env
    do_setup(client, console)
    _seed(settings)
    return client, settings


def test_off_by_default(env):
    client, _ = _start(env)
    assert _get(client, US) == 200


def test_deny_list_without_geo(env):
    client, _ = _start(env)
    assert _set(client, "ip_block", "on").status_code == 200
    assert _get(client, US) == 200  # 해외 차단이 꺼져 있으면 목록에 없는 것은 들어온다
    r = client.post("/api/admin/ip-block/deny", json={"network": KR, "note": "실패가 많은 주소", "source": "access"}, headers=_h(KR))
    assert r.status_code == 409 and r.json()["code"] == "IP_SELF_BLOCK"  # 자기 주소는 막지 않는다
    assert client.post("/api/admin/ip-block/deny", json={"network": KR2, "source": "access"}, headers=_h(KR)).status_code == 200
    assert client.post("/api/admin/ip-block/deny", json={"network": "127.0.0.1"}, headers=_h(KR)).json()["code"] == "INVALID_NETWORK"
    r = client.get("/api/health", headers=_h(KR2))
    assert r.status_code == 403 and r.json()["code"] == "IP_BLOCKED" and r.json()["reason"] == "deny"
    # 장소 — IP 위치 데이터에서 고른 나라 · 지역
    assert client.post("/api/admin/ip-block/deny", json={"country": "US", "region": "California", "source": "location"},
                       headers=_h(KR)).status_code == 200
    assert client.get("/api/health", headers=_h(US)).json()["reason"] == "deny_place"
    assert _get(client, KR) == 200 and _get(client, PRIVATE) == 200 and _get(client, UNKNOWN) == 200
    info = client.get("/api/admin/ip-block", headers=_h(KR)).json()
    assert [d["kind"] for d in info["deny"]] == ["network", "place"]
    client.delete(f"/api/admin/ip-block/deny/{info['deny'][1]['id']}", headers=_h(KR))
    assert _get(client, US) == 200


def test_geo_blocks_abroad_and_unknown_and_deny_still_applies(env):
    client, settings = _start(env)
    _set(client, "ip_block", "on")
    r = _set(client, "geo_block", "on", ip=US)  # 켜는 사람 자신이 막히면 켜지 않는다
    assert r.status_code == 409 and r.json()["code"] == "IP_SELF_BLOCK"
    assert _set(client, "geo_block", "on").status_code == 200
    for ip in (KR, PRIVATE, "127.0.0.1"):
        assert _get(client, ip) == 200, ip
    for ip in (US, UNKNOWN, "not-an-ip"):
        assert _get(client, ip) == 403, ip
    client.post("/api/admin/ip-block/allow", json={"network": "8.8.8.0/24", "note": "미국 지사 VPN"}, headers=_h(KR))
    assert _get(client, US) == 200
    client.post("/api/admin/ip-block/deny", json={"network": PRIVATE}, headers=_h(KR))
    assert _get(client, PRIVATE) == 403  # 차단 목록은 사내망보다 먼저
    client.post("/api/admin/ip-block/deny", json={"network": "8.8.0.0/16"}, headers=_h(KR))
    assert _get(client, US) == 200  # 예외 허용 목록은 차단 목록보다도 먼저 (차단 목록 · 해외 차단 모두의 예외)
    allow_id = client.get("/api/admin/ip-block", headers=_h(KR)).json()["allow"][0]["id"]
    r = client.delete(f"/api/admin/ip-block/allow/{allow_id}", headers=_h(US))
    assert r.status_code == 409 and r.json()["code"] == "IP_SELF_BLOCK"
    _get(client, UNKNOWN)  # 같은 주소는 감사 로그에 한 번만
    with connect(settings.db_path) as conn:
        logged = [r[0] for r in conn.execute("SELECT client_ip FROM audit_logs WHERE action = 'ip.block'")]
    assert sorted(logged) == sorted([US, UNKNOWN, "not-an-ip", PRIVATE])


def test_allow_list_place_and_access_beat_both_blocks(env):
    client, settings = _start(env)
    _set(client, "ip_block", "on")
    assert _set(client, "geo_block", "on").status_code == 200
    client.post("/api/admin/ip-block/deny", json={"country": "US", "source": "location"}, headers=_h(KR))
    assert _get(client, US) == 403
    # 장소 예외 — 나라 전체를 막아도 그 안의 지역을 예외로 들인다 (해외 차단 · 차단 목록 모두를 넘는다)
    r = client.post("/api/admin/ip-block/allow", json={"country": "US", "region": "California", "note": "미국 지사", "source": "location"},
                    headers=_h(KR))
    assert r.status_code == 200 and r.json()["allow"][0]["kind"] == "place" and r.json()["allow"][0]["source"] == "location"
    assert _get(client, US) == 200
    assert client.post("/api/admin/ip-block/allow", json={"country": "US", "region": "California"}, headers=_h(KR)).json()["code"] == "IP_LIST_EXISTS"
    # 주소 예외 — 접속 기록에서 고른 주소
    assert _get(client, UNKNOWN) == 403
    assert client.post("/api/admin/ip-block/allow", json={"network": UNKNOWN, "source": "access"}, headers=_h(KR)).status_code == 200
    assert _get(client, UNKNOWN) == 200
    # 예외를 빼면 자기 주소가 막히게 되면 거절
    place_id = client.get("/api/admin/ip-block", headers=_h(KR)).json()["allow"][0]["id"]
    r = client.delete(f"/api/admin/ip-block/allow/{place_id}", headers=_h(US))
    assert r.status_code == 409 and r.json()["code"] == "IP_SELF_BLOCK"
    assert client.delete(f"/api/admin/ip-block/allow/{place_id}", headers=_h(KR)).status_code == 200
    assert _get(client, US) == 403
    seen = client.get("/api/admin/ip-block/seen", headers=_h(KR)).json()["rows"]
    assert any(r["ip"] == UNKNOWN and r["allowed"] for r in seen)
    with connect(settings.db_path) as conn:
        acts = [r[0] for r in conn.execute("SELECT id FROM audit_logs WHERE action = 'system.ip_allow'")]
    assert len(acts) == 3


def test_seen_lists_access_ips(env):
    client, clock, console, settings = env
    do_setup(client, console)
    _seed(settings)
    for _ in range(3):
        client.post("/api/auth/login", json={"login_id": "chief", "password": "Wrong123!x"}, headers=_h(US))
    from tests.helpers import login
    login(client, "chief")
    rows = {r["ip"]: r for r in client.get("/api/admin/ip-block/seen", headers=_h(KR)).json()["rows"]}
    assert rows[US]["failures"] == 3 and rows[US]["location"].startswith("US") and rows[US]["denied"] is False


def test_cli_turns_it_off(env, monkeypatch, capsys):
    client, settings = _start(env)
    _set(client, "ip_block", "on")
    _set(client, "geo_block", "on")
    monkeypatch.setenv("WIKI_DATA_DIR", str(settings.data_dir))
    monkeypatch.setenv("WIKI_KEY_DIR", str(settings.key_folder))
    assert cli.ip_block_off() == 0
    client.app.state.ip_gate.reload()  # 떠 있는 서버는 IP_BLOCK_STATE_SECONDS 안에 다시 읽는다
    assert _get(client, US) == 200
    assert cli.ip_block_off() == 0 and "이미 꺼져" in capsys.readouterr().out
