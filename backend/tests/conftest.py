from __future__ import annotations

import re
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from tests.pwenv import SealingClient as TestClient

from app.config import load_settings
from app.db import connect
from app.main import create_app

ORIGIN = "http://testserver"
GOOD_PW = "Abcdef1!"


class FakeClock:
    def __init__(self) -> None:
        self.t = datetime(2026, 11, 12, 0, 0, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.t

    def advance(self, **kw) -> None:
        self.t += timedelta(**kw)


class Console:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def __call__(self, text: str) -> None:
        self.lines.append(text)

    def last_token(self) -> str:
        m = re.findall(r"토큰\s+: ([A-Z0-9-]+)", "\n".join(self.lines))
        assert m, "콘솔에 토큰이 없다"
        return m[-1]


@pytest.fixture(autouse=True)
def _no_login_fail_floor(monkeypatch):
    """로그인 실패 응답 하한(6차 F37)은 시험마다 0.3초씩 늘린다 — test_auth 의 시험 하나에서만 켠다.
    외부 이미지 이름 조회도 끈다 — test_external_image_switch 의 시험 하나에서 가짜 조회로 켠다"""
    from app import auth_api, pages_api
    monkeypatch.setattr(auth_api, "LOGIN_FAIL_MIN_SECONDS", 0)
    monkeypatch.setattr(pages_api, "_EXTERNAL_DNS_BUDGET", 0)  # 외부 이미지 이름 조회(6차 F39)는 시험에서 밖으로 나가지 않게 끈다


@pytest.fixture
def env(tmp_path: Path):
    src = tmp_path / "src"
    src.mkdir()
    settings = replace(
        load_settings(env={"WIKI_DATA_DIR": str(tmp_path / "data"),
                           "WIKI_KEY_DIR": str(tmp_path / "keys")}, source_root=src),
        cookie_secure=False,  # TestClient 는 http 라 Secure 쿠키를 다시 보내지 않는다
        jobs_enabled=False,   # 백그라운드 작업은 test_jobs 에서 직접 부른다
        request_guard_ms=0,
        collab_port=9,        # 닫힌 포트 — 시험이 떠 있는 동기화 서버(운영)에 알림을 보내지 않게   # 같은 요청 거르기는 test_request_guard 에서만 켠다 (시험은 같은 요청을 일부러 연달아 보낸다)
    )
    clock, console = FakeClock(), Console()
    app = create_app(settings, clock=clock, console=console)
    with TestClient(app, headers={"Origin": ORIGIN}) as client:
        # 서버는 기본 스페이스 없이 뜬다 (schema_021). 시험들은 id 1 '기본' 을 공용 스페이스로 쓴다 (helpers.DEFAULT_PROJECT)
        conn = connect(settings.db_path)
        conn.execute("INSERT INTO projects (id, name, created_at, updated_at) VALUES (1, '기본', ?, ?)",
                     ("2026-11-12T00:00:00Z", "2026-11-12T00:00:00Z"))
        conn.close()
        yield client, clock, console, settings


def do_setup(client, console, login_id="chief", password=GOOD_PW):
    return client.post("/api/setup", json={
        "token": console.last_token(), "login_id": login_id, "display_name": "관리자", "password": password,
    })
