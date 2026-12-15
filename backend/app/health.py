"""서버 상태 (FR-133, D-52).

| 경로 | 누가 | 내용 |
|---|---|---|
| `GET /api/health` | 공개 (로그인 화면 · board-ctl.sh) | 항목마다 `ok` · `error` 만. **버전을 보이지 않는다** — 로그인 전에 버전이 보이면 알려진 취약점을 고르기 쉽다 |
| `GET /api/health/details` | 로그인 | 기동 때 확인한 라이브러리 · 버전 (도움말). `DETAIL_KEYS` 만 — 키 파일 경로 · 계정 수가 든 항목은 기동 로그에만 남긴다 (보안 점검 F19) |

공개 경로라 아무나 자주 부를 수 있다 — 확인 결과를 몇 초 동안 재사용해 DB · 동기화 서버로 요청이 불어나지 않게 한다.
"""

from __future__ import annotations

import threading
import time

from fastapi import APIRouter, Depends, Request

from .db import connect
from .policy import HEALTH_CACHE_SECONDS
from .sessions import CurrentUser, current_user

router = APIRouter(prefix="/api/health")

_lock = threading.Lock()
_cache: dict = {"at": -1e9, "value": None}


def _probe(settings) -> dict:
    services = {"api": "ok", "db": "ok", "collab": "ok"}
    try:
        conn = connect(settings.db_path)
        try:
            conn.execute("SELECT 1").fetchone()
        finally:
            conn.close()
    except Exception:
        services["db"] = "error"
    try:
        from .collab import collab_call  # 함수 안에서 — collab 은 pages_api 등을 불러 health 를 먼저 읽는 곳에서 순환이 된다

        collab_call(settings, "GET", "/healthz", timeout=1)
    except Exception:
        services["collab"] = "error"
    return services


def services(settings) -> dict:
    with _lock:
        if _cache["value"] is None or time.monotonic() - _cache["at"] >= HEALTH_CACHE_SECONDS:
            _cache["value"], _cache["at"] = _probe(settings), time.monotonic()
        return dict(_cache["value"])


@router.get("")
def health(request: Request) -> dict:
    s = services(request.app.state.settings)
    return {"status": "ok" if all(v == "ok" for v in s.values()) else "degraded", "services": s}


# 도움말 화면(help/page.tsx)이 보여 주는 항목만 내보낸다. password_pepper(키 파일 경로 · 버전별 계정 수) ·
# link_preview_ca(CA 파일 경로)는 모든 사용자에게 보일 값이 아니다 (2026-12-07 보안 점검 F19)
DETAIL_KEYS = ("sqlite", "password_hash", "image_check")


@router.get("/details")
def details(request: Request, user: CurrentUser = Depends(current_user)) -> dict:
    checks = request.app.state.checks
    return {"checks": {k: checks[k] for k in DETAIL_KEYS if k in checks}}
