"""서버 상태 — 공개는 정상/이상만, 버전은 로그인 (FR-133, D-52)."""

from __future__ import annotations

from app import health
from tests.helpers import setup_with_member


def test_public_status_has_no_versions_and_details_need_login(env, monkeypatch):
    monkeypatch.setattr(health, "_cache", {"at": -1e9, "value": None})  # 다른 시험이 남긴 결과를 쓰지 않게
    client, _, settings = setup_with_member(env)
    r = client.get("/api/health/details")
    assert r.status_code == 200 and "argon2-cffi" in r.json()["checks"]["password_hash"]
    # 키 파일 경로 · 계정 수가 든 항목은 내보내지 않는다 (F19)
    assert set(r.json()["checks"]) <= {"sqlite", "password_hash", "image_check"}
    assert str(settings.key_folder) not in r.text

    client.post("/api/auth/logout")
    client.cookies.clear()
    assert client.get("/api/health/details").status_code == 401
    body = client.get("/api/health").json()
    # 시험의 동기화 서버 포트는 닫혀 있다 (conftest collab_port=9) — 그래서 '이상'
    assert body == {"status": "degraded", "services": {"api": "ok", "db": "ok", "collab": "error"}}


def test_probe_is_reused_for_a_few_seconds(env, monkeypatch):
    _, _, settings = env[0], env[1], env[3]
    calls = []
    monkeypatch.setattr(health, "_probe", lambda s: calls.append(1) or {"api": "ok", "db": "ok", "collab": "ok"})
    monkeypatch.setattr(health, "_cache", {"at": -1e9, "value": None})
    for _ in range(5):
        health.services(settings)
    assert len(calls) == 1
