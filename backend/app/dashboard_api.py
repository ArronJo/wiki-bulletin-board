"""대시보드 — DAU · MAU · 일자별 · 시간대별 활동 사용자 수 (2026-12-01 요청자 지시). 관리자(owner 이상)만.

- 활동 = 로그인한 요청이 한 번이라도 온 것 (user_activity, schema_039 — 사용자 · 시간마다 한 줄). 몇 번 썼는지는 세지 않는다.
- 날짜 · 시각은 한국 시간(KST, UTC+9) 으로 묶는다. 저장은 UTC 시간 단위.
- DAU = 그날 활동한 사람 수. MAU = 그날을 포함한 최근 DASHBOARD_MAU_DAYS 일 동안 활동한 사람 수 (달력 달이 아니다).
- 남의 개인 스페이스와 상관없는 숫자라 사람 이름은 내보내지 않는다 — 수만.
"""

from __future__ import annotations

import shutil
import sqlite3
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request

from .deps import get_conn, now
from .errors import ApiError
from .policy import DASHBOARD_DAILY_DAYS, DASHBOARD_MAU_DAYS, DISK_FREE_WARN_BYTES
from .sessions import CurrentUser, admin_user

router = APIRouter(prefix="/api")

KST = timezone(timedelta(hours=9))


def _utc_hour(d: date, hour: int = 0) -> str:
    """KST 날짜 · 시 → 저장 형식(UTC 'YYYY-MM-DDTHH')"""
    return datetime(d.year, d.month, d.day, hour, tzinfo=KST).astimezone(timezone.utc).strftime("%Y-%m-%dT%H")


def _users_between(conn: sqlite3.Connection, start: date, end: date) -> int:
    """KST start ~ end(포함) 날짜에 활동한 사람 수"""
    return conn.execute("SELECT COUNT(DISTINCT user_id) FROM user_activity WHERE hour >= ? AND hour < ?",
                        (_utc_hour(start), _utc_hour(end + timedelta(days=1)))).fetchone()[0]


@router.get("/admin/dashboard")
def dashboard(request: Request, day: str | None = None, user: CurrentUser = Depends(admin_user),
              conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    """day — 시간대별을 볼 날 (KST 'YYYY-MM-DD', 없으면 오늘). 일자별은 오늘까지 DASHBOARD_DAILY_DAYS 일"""
    today = at.astimezone(KST).date()
    try:
        pick = date.fromisoformat(day) if day else today
    except ValueError as exc:
        raise ApiError(400, "INVALID_DATE", "날짜 형식이 올바르지 않습니다.") from exc
    if pick > today or pick < today - timedelta(days=DASHBOARD_DAILY_DAYS - 1):
        raise ApiError(400, "INVALID_DATE", "날짜 형식이 올바르지 않습니다.")

    first = today - timedelta(days=DASHBOARD_DAILY_DAYS - 1)
    rows = conn.execute("SELECT user_id, hour FROM user_activity WHERE hour >= ? AND hour < ?",
                        (_utc_hour(first), _utc_hour(today + timedelta(days=1)))).fetchall()
    per_day: dict[date, set[int]] = {}
    per_hour: dict[int, set[int]] = {}
    for uid, h in rows:
        k = datetime.strptime(h, "%Y-%m-%dT%H").replace(tzinfo=timezone.utc).astimezone(KST)
        per_day.setdefault(k.date(), set()).add(uid)
        if k.date() == pick:
            per_hour.setdefault(k.hour, set()).add(uid)

    daily = []
    for i in range(DASHBOARD_DAILY_DAYS):
        d = first + timedelta(days=i)
        daily.append({"date": d.isoformat(), "users": len(per_day.get(d, ())),
                      "mau": _users_between(conn, d - timedelta(days=DASHBOARD_MAU_DAYS - 1), d)})
    dau = len(per_day.get(today, ()))
    mau = daily[-1]["mau"]
    yesterday = daily[-2] if len(daily) > 1 else None
    total = conn.execute("SELECT COUNT(*) FROM users WHERE deleted_at IS NULL").fetchone()[0]
    since = conn.execute("SELECT MIN(hour) FROM user_activity").fetchone()[0]
    return {
        "today": today.isoformat(),
        "dau": dau, "dau_yesterday": yesterday["users"] if yesterday else None,
        "mau": mau, "mau_days": DASHBOARD_MAU_DAYS,
        "stickiness": round(dau / mau * 100, 1) if mau else None,  # DAU / MAU (%) — 매일 다시 오는 정도
        "users_total": total,
        "daily": daily,
        "hourly": {"date": pick.isoformat(), "hours": [{"hour": h, "users": len(per_hour.get(h, ()))} for h in range(24)]},
        "since": since and datetime.strptime(since, "%Y-%m-%dT%H").replace(tzinfo=timezone.utc).astimezone(KST).date().isoformat(),
        "tz": "Asia/Seoul",
        "disk": _disk(request.app.state.settings.data_dir),
    }


def _disk(path) -> dict | None:
    """데이터 폴더가 있는 디스크의 남은 공간. 감사 로그 · 백업은 계속 늘어나므로 모자라기 전에 알린다 (보안 점검 F18)"""
    try:
        u = shutil.disk_usage(path)
    except OSError:
        return None
    return {"free_bytes": u.free, "total_bytes": u.total, "warn": u.free < DISK_FREE_WARN_BYTES,
            "warn_below_bytes": DISK_FREE_WARN_BYTES}
