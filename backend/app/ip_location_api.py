"""IP 위치 데이터 (FR-159-2 · 159-3).

- 보기 · 검색(IP 주소 · 나라 · 지역 · 도시): 관리자(owner 이상)만 — 관리 ▾ 메뉴 화면 (2026-11-30 요청자 지시. 그 전엔 누구나). 찾은 말은 저장 · 기록하지 않는다
- 업로드: 관리자(owner 이상). DB-IP City Lite CSV(.csv · .csv.gz)를 받아 '초기화 후 새로 넣기'(replace) 또는 '합치기'(merge).
  받은 파일은 디스크(data/jobs/<작업>/)에 두고 백그라운드 작업(data_jobs, kind ip_location)으로 넣는다 — 한 번에 하나,
  진행률은 GET /api/data-jobs/{id}. 서버가 도중에 다시 시작되면 data_jobs.recover 가 작업용 표를 지운다
- 이 경로(/api/ip-location/upload)는 nginx 가 Next.js 를 거치지 않고 FastAPI 로 바로 보낸다 (본문이 크다 — lib/nginx.conf.template)
"""

from __future__ import annotations

import re
import shutil
import sqlite3
import threading
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request

from . import audit, data_jobs, i18n, ip_geo, ip_location_load
from .db import connect, tx
from .deps import client_ip, get_conn, now
from .errors import ApiError
from .i18n import Msg
from .policy import IP_LOCATION_UPLOAD_MAX_BYTES, IP_PLACE_SEARCH_LIMIT
from .sessions import CurrentUser, admin_user
from .signup_api import primary_owner  # 차단 판정에 쓰는 위치 데이터 — 차단 설정과 같이 최고 관리자만 바꾼다 (2026-12-08 요청자 결정, 보안 점검 F26)

_CHUNK = 1024 * 1024
_NAME = re.compile(r"[^A-Za-z0-9._-]")

router = APIRouter(prefix="/api/ip-location")


@router.get("")
def overview(user: CurrentUser = Depends(admin_user), conn: sqlite3.Connection = Depends(get_conn)):
    src = conn.execute("SELECT provider, file_name, sha256, ranges, places, loaded_at FROM ip_location_source WHERE id = 1").fetchone()
    running = conn.execute("SELECT id FROM data_jobs WHERE active = 1 AND kind = 'ip_location'").fetchone()
    base = {"can_upload": user.role == "primary-owner", "running_job": running[0] if running else None,
            "upload_max_bytes": IP_LOCATION_UPLOAD_MAX_BYTES}
    if src is None:
        return {"source": None, "countries": [], **base}
    countries = [{"country": r[0], "places": r[1]} for r in conn.execute(
        "SELECT country, COUNT(*) AS n FROM ip_places WHERE country <> 'ZZ' GROUP BY country ORDER BY n DESC, country")]
    return {"source": {"provider": src["provider"], "file": src["file_name"], "sha256": src["sha256"], "ranges": src["ranges"],
                       "places": src["places"], "loaded_at": src["loaded_at"], "attribution": ip_geo.ATTRIBUTION},
            "countries": countries, **base}


def _like(q: str) -> str:
    return "%" + re.sub(r"([%_\\])", r"\\\1", q) + "%"


@router.get("/search")
def search(request: Request, q: str = "", country: str = "", region: str = "", user: CurrentUser = Depends(admin_user),
           conn: sqlite3.Connection = Depends(get_conn)):
    """검색 하나로 (FR-159-2):
    - q 가 IP 주소면 그 주소의 위치 {ip: {ip, location}}
    - 아니면 지역(주/도) · 도시 이름에 q 가 들어간 장소. 나라 이름 찾기는 화면이 한다 (한글 이름은 브라우저 이름표 — 서버에는 코드만 있다)
    - country 만 주면 그 나라의 지역 목록, country + region 이면 그 지역의 도시 목록 (좁혀 들어가기)
    묶음마다 IP_PLACE_SEARCH_LIMIT 줄까지, 넘으면 more=True. 찾은 말은 저장 · 기록하지 않는다."""
    q, country, region = q.strip()[:100], country.strip().upper()[:2], region.strip()[:200]
    if q:
        hit = ip_geo.locate(q, conn)
        if hit["scope"] != "unknown":  # IP 주소 형식이면 주소 조회로 끝
            return {"ip": {"ip": q, "location": i18n.localized_location(hit, i18n.locale_of(request))}, "regions": [], "cities": [], "more": {}}
    lim = IP_PLACE_SEARCH_LIMIT
    regions: list[dict] = []
    cities: list[dict] = []
    if country and region:
        rows = conn.execute("SELECT country, region, city FROM ip_places WHERE country = ? AND region = ? AND city <> '' "
                            "ORDER BY city LIMIT ?", (country, region, lim + 1)).fetchall()
        cities = [dict(r) for r in rows]
    elif country:
        rows = conn.execute("SELECT country, region, COUNT(*) AS cities FROM ip_places WHERE country = ? AND region <> '' "
                            "GROUP BY region ORDER BY cities DESC, region LIMIT ?", (country, lim + 1)).fetchall()
        regions = [dict(r) for r in rows]
    elif q:
        like = _like(q)
        rows = conn.execute("SELECT country, region, COUNT(*) AS cities FROM ip_places WHERE region LIKE ? ESCAPE '\\' "
                            "AND country <> 'ZZ' GROUP BY country, region ORDER BY cities DESC, region LIMIT ?", (like, lim + 1)).fetchall()
        regions = [dict(r) for r in rows]
        rows = conn.execute("SELECT country, region, city FROM ip_places WHERE city LIKE ? ESCAPE '\\' AND country <> 'ZZ' "
                            "ORDER BY city, country LIMIT ?", (like, lim + 1)).fetchall()
        cities = [dict(r) for r in rows]
    more = {"regions": len(regions) > lim, "cities": len(cities) > lim}
    return {"ip": None, "regions": regions[:lim], "cities": cities[:lim], "more": more, "limit": lim}


def _run(settings, job: str, path, mode: str, name: str, at: datetime, actor: data_jobs.Actor) -> None:
    conn = connect(settings.db_path)
    progress = data_jobs._Progress(settings, job)
    try:
        r = ip_location_load.load(conn, path, at, actor.login_id, mode, progress, file_name=name)
        with tx(conn):
            audit.append(conn, at=at, action="ip_location.load", actor_user_id=actor.id, actor_login_id=actor.login_id,
                         target_type="ip_location", detail={**r, "job": job}, client_ip=actor.ip)
        data_jobs._finish(conn, job, "done", datetime.now(timezone.utc), result=r)
    except Exception as exc:  # noqa: BLE001 — 무엇이든 작업을 실패로 남기고 작업용 표를 지운다
        reason = exc.msg if isinstance(exc, ip_location_load.LoadRejected) else Msg("내부 오류 ({error})", error=type(exc).__name__)
        if not isinstance(exc, ip_location_load.LoadRejected):
            data_jobs.log.exception("ip_location job %s failed", job)
        ip_location_load.discard(conn)
        with tx(conn):
            audit.append(conn, at=at, action="ip_location.load_rejected", actor_user_id=actor.id, actor_login_id=actor.login_id,
                         target_type="ip_location", detail={"job": job, "mode": mode, "file": name, "reason": str(reason)[:300]},
                         client_ip=actor.ip)
        data_jobs._finish(conn, job, "failed", datetime.now(timezone.utc), message=reason)
    finally:
        shutil.rmtree(path.parent, ignore_errors=True)
        progress.close()
        conn.close()


@router.post("/upload")
async def upload(request: Request, mode: str, name: str = "upload.csv.gz", user: CurrentUser = Depends(primary_owner),
                 at: datetime = Depends(now)):
    """본문 = 파일 그대로 (application/octet-stream). mode = replace · merge. name = 원래 파일 이름 (기록 · 화면 표시용)."""
    if mode not in ip_location_load.MODES:
        raise ApiError(400, "INVALID_INPUT", "방식은 replace(초기화 후 새로 넣기) · merge(합치기) 중 하나입니다.")
    name = _NAME.sub("_", name.strip())[:120] or "upload.csv"
    if not name.lower().endswith((".csv", ".csv.gz")):
        raise ApiError(400, "INVALID_INPUT", ".csv 또는 .csv.gz 파일을 올리세요.")
    try:
        declared = int(request.headers["content-length"])
    except (KeyError, ValueError):
        raise ApiError(411, "LENGTH_REQUIRED", "요청 길이(Content-Length)가 필요합니다.") from None
    if declared > IP_LOCATION_UPLOAD_MAX_BYTES:
        raise ApiError(413, "UPLOAD_TOO_LARGE", "파일이 너무 큽니다.")
    if declared == 0:
        raise ApiError(400, "INVALID_INPUT", "빈 파일입니다.")
    settings = request.app.state.settings
    conn = connect(settings.db_path)
    try:
        with tx(conn):
            job = data_jobs._start(conn, "ip_location", user, [], at)  # 자리를 먼저 잡는다 — 다른 작업이 돌면 받지 않는다
    finally:
        conn.close()
    folder = data_jobs.jobs_dir(settings) / job
    path = folder / "upload"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        got = 0
        with open(path, "wb") as out:  # 디스크에 조금씩 옮긴다 (메모리에 다 올리지 않는다)
            async for chunk in request.stream():
                got += len(chunk)
                if got > IP_LOCATION_UPLOAD_MAX_BYTES:
                    raise ApiError(413, "UPLOAD_TOO_LARGE", "파일이 너무 큽니다.")
                out.write(chunk)
        if got == 0:
            raise ApiError(400, "INVALID_INPUT", "빈 파일입니다.")
    except BaseException as exc:
        shutil.rmtree(folder, ignore_errors=True)
        c = connect(settings.db_path)
        try:
            data_jobs._finish(c, job, "failed", at, message=exc.msg if isinstance(exc, ApiError) else Msg("올리지 못했습니다."))
        finally:
            c.close()
        raise
    actor = data_jobs.Actor(user.id, user.login_id, client_ip(request))
    threading.Thread(target=_run, args=(settings, job, path, mode, name, at, actor),
                     name=f"ip-location-{job[:8]}", daemon=True).start()
    return {"job_id": job}
