"""구글 지도 키 (시스템 설정 · 비밀값) · 지도 주소 찾기 API."""

from __future__ import annotations

import pytest

from app import map_geocode
from app.db import connect
from app.policy import LOGIN_MAX_FAILURES, MAP_GEOCODE_USER_CALLS
from tests.conftest import GOOD_PW
from tests.helpers import add_user, login, setup_with_member
from tests.pwenv import seal

KEY = "AIzaSyTESTkey0000000000000000000000wxyz"
URL = "/api/admin/google-maps-key"  # /admin/settings/{key} 와 겹치지 않게 따로


def _audit(settings, action):
    conn = connect(settings.db_path)
    rows = [r[0] for r in conn.execute("SELECT detail_json FROM audit_logs WHERE action = ? ORDER BY id", (action,))]
    conn.close()
    return rows


def test_key_is_admin_only_never_returned_and_audited_without_value(env):
    client, _, settings = setup_with_member(env)
    assert client.get(URL).json() == {"set": False, "hint": None, "updated_at": None}
    assert client.get("/api/features").json()["map_geocode"] is False
    assert client.put(URL, json={"value": "짧다"}).status_code == 400
    r = client.put(URL, json={"value": f"  {KEY}  "})
    assert client.get("/api/features").json()["map_geocode"] is False  # 키만 있고 스위치는 기본 꺼짐
    assert client.put("/api/admin/settings/map_geocode", json={"value": "on"}).status_code == 200
    assert r.status_code == 200 and r.json()["set"] is True and r.json()["hint"] == "…wxyz"
    assert KEY not in r.text and KEY not in client.get(URL).text  # 값은 어디에도 내보내지 않는다
    assert KEY not in client.get("/api/admin/settings").text
    assert client.get("/api/features").json()["map_geocode"] is True
    login(client, "kim")
    assert client.get(URL).status_code == 403
    assert client.put(URL, json={"value": KEY}).status_code == 403
    assert client.delete(URL).status_code == 403
    login(client, "chief")
    assert client.delete(URL).json()["set"] is False
    assert client.get("/api/features").json()["map_geocode"] is False
    logs = [d for d in _audit(settings, "system.setting") if "google_maps_key" in d]
    assert len(logs) == 2 and all(KEY not in d for d in logs)


def test_geocode_needs_switch_key_and_valid_query(env, monkeypatch):
    client, _, _ = setup_with_member(env)
    monkeypatch.setattr(map_geocode, "geocode", lambda q, k: pytest.fail("꺼져 있거나 키가 없으면 나가지 않는다"))
    client.put(URL, json={"value": KEY})
    r = client.get("/api/map/geocode", params={"q": "서울시청"})
    assert r.status_code == 409 and r.json()["code"] == "MAP_GEOCODE_OFF"  # 기본 꺼짐 — 키가 있어도
    client.put("/api/admin/settings/map_geocode", json={"value": "on"})
    client.delete(URL)
    r = client.get("/api/map/geocode", params={"q": "서울시청"})
    assert r.status_code == 409 and r.json()["code"] == "MAP_KEY_OFF"
    client.put(URL, json={"value": KEY})
    assert client.get("/api/map/geocode", params={"q": "a\nb"}).status_code == 400


def test_geocode_returns_address_audits_without_query_and_limits(env, monkeypatch):
    client, _, settings = setup_with_member(env)
    client.put(URL, json={"value": KEY})
    client.put("/api/admin/settings/map_geocode", json={"value": "on"})
    seen = []
    monkeypatch.setattr(map_geocode, "geocode", lambda q, k: seen.append((q, k)) or "대한민국 서울특별시 중구 세종대로 110")
    login(client, "kim")  # 로그인한 사람이면 누구나
    r = client.get("/api/map/geocode", params={"q": " 서울시청 "})
    assert r.json() == {"address": "대한민국 서울특별시 중구 세종대로 110"}
    assert seen == [("서울시청", KEY)]
    logs = _audit(settings, "map.geocode")
    assert len(logs) == 1 and "서울시청" not in logs[0] and KEY not in logs[0]  # 검색어 · 키는 남기지 않는다
    for _ in range(MAP_GEOCODE_USER_CALLS - 1):
        client.get("/api/map/geocode", params={"q": "서울시청"})
    r = client.get("/api/map/geocode", params={"q": "서울시청"})
    assert r.status_code == 429 and r.json()["code"] == "MAP_GEOCODE_LIMIT"


def test_geocode_failure_is_502_with_safe_message(env, monkeypatch):
    client, _, settings = setup_with_member(env)
    client.put(URL, json={"value": KEY})
    client.put("/api/admin/settings/map_geocode", json={"value": "on"})

    def boom(q, k):
        raise map_geocode.GeocodeError("구글 지도가 거절했습니다 (REQUEST_DENIED).")

    monkeypatch.setattr(map_geocode, "geocode", boom)
    r = client.get("/api/map/geocode", params={"q": "서울시청"})
    assert r.status_code == 502 and r.json()["code"] == "MAP_GEOCODE_FAILED" and KEY not in r.text
    assert '"ok": false' in _audit(settings, "map.geocode")[0]


def test_reveal_is_admin_only_audited_and_not_cached(env):
    client, _, settings = setup_with_member(env)
    assert client.post(f"{URL}/reveal", json={"password": GOOD_PW}).status_code == 404  # 키가 없으면
    client.put(URL, json={"value": KEY})
    r = client.post(f"{URL}/reveal", json={"password": GOOD_PW})
    assert r.status_code == 200 and r.json() == {"value": KEY}
    assert r.headers["cache-control"] == "no-store"
    assert client.get(f"{URL}/reveal").status_code == 405  # GET 으로는 안 준다
    login(client, "kim")
    assert client.post(f"{URL}/reveal", json={"password": GOOD_PW}).status_code == 403
    logs = _audit(settings, "system.secret_view")
    assert len(logs) == 1 and KEY not in logs[0] and "wxyz" in logs[0]  # 본 기록 — 값 없이 끝 4자리만


def test_reveal_needs_current_password_in_envelope(env):
    client, _, settings = setup_with_member(env)
    client.put(URL, json={"value": KEY})
    # 세션만으로는 · 평문으로는 · 다른 용도의 봉투로는 받지 않는다
    assert client.post(f"{URL}/reveal", raw=True).status_code in (400, 422)
    r = client.post(f"{URL}/reveal", raw=True, json={"password": GOOD_PW})
    assert r.status_code in (400, 422) and KEY not in r.text
    env_login = seal(client, "login", {"password": GOOD_PW})
    r = client.post(f"{URL}/reveal", raw=True, json={"password_envelope": env_login})
    assert r.status_code == 400 and KEY not in r.text
    # 같은 봉투를 다시 보내도 받지 않는다
    once = seal(client, "reauth", {"password": GOOD_PW})
    assert client.post(f"{URL}/reveal", raw=True, json={"password_envelope": once}).status_code == 200
    r = client.post(f"{URL}/reveal", raw=True, json={"password_envelope": once})
    assert r.status_code != 200 and KEY not in r.text
    # 틀리면 키를 주지 않고 기록한다 (입력한 값은 남기지 않는다)
    r = client.post(f"{URL}/reveal", json={"password": "Wrong-Pass1!"})
    assert r.status_code == 400 and r.json()["code"] == "CURRENT_PASSWORD_WRONG" and KEY not in r.text
    fails = _audit(settings, "system.secret_view_fail")
    assert len(fails) == 1 and "Wrong-Pass1!" not in fails[0] and KEY not in fails[0]
    assert len(_audit(settings, "system.secret_view")) == 1


def test_reveal_failures_share_login_lock(env):
    client, _, settings = setup_with_member(env)
    client.put(URL, json={"value": KEY})
    add_user(settings, "boss", role="owner")
    login(client, "boss")
    codes = [client.post(f"{URL}/reveal", json={"password": "Wrong-Pass1!"}).status_code for _ in range(LOGIN_MAX_FAILURES)]
    assert codes == [400] * (LOGIN_MAX_FAILURES - 1) + [423]
    conn = connect(settings.db_path)
    assert conn.execute("SELECT locked_at FROM users WHERE login_id = 'boss'").fetchone()[0] is not None
    conn.close()
    r = client.post(f"{URL}/reveal", json={"password": GOOD_PW})  # 잠기면 맞는 비밀번호로도 못 본다
    assert r.status_code != 200 and KEY not in r.text


def test_reveal_success_resets_failure_count(env):
    client, _, settings = setup_with_member(env)
    client.put(URL, json={"value": KEY})
    add_user(settings, "boss", role="owner")
    login(client, "boss")
    assert client.post(f"{URL}/reveal", json={"password": "Wrong-Pass1!"}).status_code == 400
    assert client.post(f"{URL}/reveal", json={"password": GOOD_PW}).status_code == 200
    conn = connect(settings.db_path)
    assert conn.execute("SELECT failed_login_count FROM users WHERE login_id = 'boss'").fetchone()[0] == 0
    conn.close()


def test_geocode_one_call_at_a_time_per_user(env, monkeypatch):
    """같은 사람이 동시에 여러 번 부르면 기록 전의 같은 수를 보고 상한을 넘는다 — 진행 중이면 429 (F35)"""
    from app import system_api
    client, _, settings = setup_with_member(env)
    client.put(URL, json={"value": KEY})
    client.put("/api/admin/settings/map_geocode", json={"value": "on"})
    inside = []
    monkeypatch.setattr(map_geocode, "geocode", lambda q, k: inside.append(set(system_api._geocoding)) or "주소")
    me = client.get("/api/auth/me").json()["id"]
    assert client.get("/api/map/geocode", params={"q": "서울시청"}).status_code == 200
    assert inside == [{me}] and system_api._geocoding == set()  # 부르는 동안만 표시, 끝나면 푼다
    monkeypatch.setattr(system_api, "_geocoding", {me})  # 앞 요청이 아직 구글을 부르는 중
    r = client.get("/api/map/geocode", params={"q": "서울시청"})
    assert r.status_code == 429 and len(_audit(settings, "map.geocode")) == 1
