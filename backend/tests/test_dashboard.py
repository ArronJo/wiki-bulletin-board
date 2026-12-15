"""대시보드 — DAU · MAU · 일자별 · 시간대별 (user_activity, schema_039)."""

from __future__ import annotations

from app.db import connect
from tests.helpers import add_user, login, setup_with_member


def test_activity_is_recorded_once_per_hour_and_counted_in_kst(env):
    client, clock, settings = setup_with_member(env)  # 시계: 2026-11-12 00:00 UTC = 09:00 KST
    client.get("/api/auth/me")
    client.get("/api/auth/me")
    c = connect(settings.db_path)
    assert c.execute("SELECT COUNT(*) FROM user_activity WHERE hour = '2026-11-12T00'").fetchone()[0] >= 1
    n = c.execute("SELECT COUNT(*) FROM user_activity").fetchone()[0]
    client.get("/api/auth/session")  # 남은 시간 보기는 활동으로 치지 않는다 (세션을 연장하지 않는 조회)
    assert c.execute("SELECT COUNT(*) FROM user_activity").fetchone()[0] == n
    c.close()
    login(client, "kim")
    clock.advance(hours=2)  # 11:00 KST
    login(client, "kim")
    client.get("/api/auth/me")
    login(client, "chief")
    d = client.get("/api/admin/dashboard").json()
    assert d["today"] == "2026-11-12" and d["dau"] == 2 and d["mau"] == 2 and d["stickiness"] == 100.0
    assert len(d["daily"]) == 30 and d["daily"][-1] == {"date": "2026-11-12", "users": 2, "mau": 2}
    hours = {h["hour"]: h["users"] for h in d["hourly"]["hours"]}
    assert hours[9] >= 1 and hours[11] == 2 and len(hours) == 24


def test_dashboard_is_admin_only_and_checks_date(env):
    client, _, settings = setup_with_member(env)
    assert client.get("/api/admin/dashboard", params={"day": "2026-11-13"}).status_code == 400  # 미래
    assert client.get("/api/admin/dashboard", params={"day": "어제"}).status_code == 400
    assert client.get("/api/admin/dashboard", params={"day": "2026-11-01"}).json()["hourly"]["date"] == "2026-11-01"
    add_user(settings, "boss", role="owner")
    login(client, "kim")
    assert client.get("/api/admin/dashboard").status_code == 403


def test_dashboard_warns_when_disk_is_low(env, monkeypatch):
    """감사 로그는 지울 수 없어 계속 는다 — 디스크가 모자라기 전에 대시보드가 알린다 (F18)"""
    import shutil
    from collections import namedtuple
    from app import dashboard_api
    from app.policy import DISK_FREE_WARN_BYTES
    client, _, _ = setup_with_member(env)
    Usage = namedtuple("Usage", "total used free")
    monkeypatch.setattr(dashboard_api.shutil, "disk_usage", lambda p: Usage(100 * DISK_FREE_WARN_BYTES, 0, DISK_FREE_WARN_BYTES - 1))
    assert client.get("/api/admin/dashboard").json()["disk"]["warn"] is True
    monkeypatch.setattr(dashboard_api.shutil, "disk_usage", lambda p: Usage(100 * DISK_FREE_WARN_BYTES, 0, DISK_FREE_WARN_BYTES))
    assert client.get("/api/admin/dashboard").json()["disk"]["warn"] is False
    assert shutil.disk_usage is not None
