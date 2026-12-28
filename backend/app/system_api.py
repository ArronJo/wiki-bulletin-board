"""시스템 설정 (FR-144) · 링크 미리보기 API.

시스템 설정 — 관리자(owner 이상)만 바꾼다. 바꿀 때마다 감사 로그(system.setting)에 남긴다.

| 키 | 값 | 기본 | 뜻 |
|---|---|---|---|
| `link_preview` | `on` · `off` | `off` (2026-11-26 요청자 지시. 2026-11-20 ~ 26 에는 on, 그 전엔 off) | 서버가 외부 주소에 접속해 OG 정보를 가져와도 되는가 |
| `map_geocode` | `on` · `off` | `off` (2026-11-21 요청자 지시) | 구글 지도 API(주소 자동 채우기)를 써도 되는가 — 켜져 있고 키도 있어야 동작한다 |
| `external_image` | `on` · `off` | `off` (2026-11-26 요청자 지시. 2026-11-23 ~ 26 에는 on) | 본문의 외부 이미지를 보는 사람의 브라우저가 불러와도 되는가 |
| `ip_block` | `on` · `off` | `off` (2026-11-26 요청자 지시) | IP 차단 (FR-165, ip_block.py) — 켜면 차단 목록의 주소 · 장소를 막는다. **primary-owner 만 바꾼다**. 켜는 사람 자신의 주소가 막히면 켜지 않는다 |
| `geo_block` | `on` · `off` | `off` (2026-11-26 요청자 지시) | IP 차단 안의 해외 IP 차단 — 켜면 해외 · 위치 미확인 인터넷 주소도 막는다 (예외 허용 목록 ip_allow 는 차단 목록 · 해외 차단 모두의 예외). IP 차단이 꺼져 있으면 아무것도 막지 않는다. **primary-owner 만** |
| `signup_request` | `on` · `off` | `off` (2026-11-26 요청자 지시) | 로그인 화면에서 회원가입 요청을 받는가 (FR-87). **primary-owner 만 바꾼다** — 승인하는 사람이 입구도 연다 |
| `password_breach_check` | `on` · `off` | `off` (2026-12-03 요청자 지시) | 유출된 비밀번호 체크 — 켜면 본인 변경 · 최초 등록 때 서버가 HIBP 에 SHA-1 앞 5자를 보내 유출 여부를 묻고(pwned_check.py), 유출된 비밀번호를 거절한다. **primary-owner 만** |
| `password_breach_login` | `on` · `off` | `off` (2026-12-03 요청자 지시) | 로그인 때마다 체크 — 위 설정도 켜져 있을 때만. 로그인한 비밀번호가 유출됐으면 바꾸기 전에는 다른 기능을 막는다 (users.password_breached_at). 조회가 안 되면 로그인은 그대로 들인다. **primary-owner 만** |
| `backup_interval_hours` · `backup_retention_days` · `backup_auto_prune` · `backup_subdir` | backup_policy.py | 24 · 15 · `on` · `""` (2026-12-04 요청자 지시) | DB 백업 주기(시간) · 보관 일수 · 보관 기간이 지난 백업 자동 삭제. **primary-owner 만** |
| `password_remind_days` · `inactive_days` · `dormant_lock_days` | 일 수 (범위는 policy.py `*_RANGE`) | `90` · `30` · `90` (2026-12-03 요청자 지시) | 계정 보안 정책 (account_policy.py). **primary-owner 만**. 표시는 잠금보다 짧아야 한다. 잠금을 줄이면 바로 잠길 사람이 생긴다 — 화면이 impact 로 수를 먼저 보여 준다 |
| `upload_quota_gb` | `1` ~ `100` (policy.py `UPLOAD_QUOTA_RANGE_GB`) | `2` (2026-12-10 요청자 결정) | 한 사람이 올린 파일(이미지 · 타임라인 첨부) 합계 상한, GB (upload_quota.py, 보안 점검 2차 F6). **primary-owner 만** |
| `trash_retention_days` | `7` ~ `365` | `30` (2026-11-30 요청자 지시) | 휴지통 페이지 · 삭제한 파일을 영구 삭제하기 전 보관 일수 (FR-168, retention.py). **primary-owner 만**. 줄이면 다음 정리 때 오래된 것이 바로 영구 삭제된다 — 화면이 impact 로 개수를 먼저 보여 준다 |

링크 미리보기 — 로그인한 사람이면 누구나. 꺼져 있으면 409 LINK_PREVIEW_OFF (캐시에 있어도 내주지 않는다).

구글 지도 키 (`google_maps_key`) — 지도 블록의 주소 자동 채우기(Geocoding)에 쓴다. 비밀값이라 위 표의 설정과 따로 다룬다:
값은 어떤 응답에도 내보내지 않고 '설정됨 · 끝 4자리' 만 보인다. 바꾸거나 지울 때 감사 로그(system.setting)에 값 없이 남긴다.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import sqlite3
import threading
from datetime import datetime
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

from . import account_policy, audit, backup_policy, doc_types, dormant, link_preview, map_geocode, upload_quota
from .access import can_edit
from .auth_api import confirm_password, open_for_user
from .content import _map_query
from .db import iso, parse_iso, tx
from .deps import client_ip, get_conn, now
from .errors import ApiError
from .password_transport import Envelope
from .secret_store import SecretBox
from .policy import (
    BACKUP_INTERVAL_CHOICES_HOURS,
    BACKUP_RETENTION_MAX_DAYS,
    BACKUP_RETENTION_MIN_DAYS,
    LINK_PREVIEW_FAIL_TTL,
    LINK_PREVIEW_PARALLEL,
    LINK_PREVIEW_TTL,
    LINK_PREVIEW_USER_PARALLEL,
    LINK_PREVIEW_USER_FETCHES,
    LINK_PREVIEW_USER_WINDOW,
    MAP_GEOCODE_USER_CALLS,
    MAP_GEOCODE_USER_WINDOW,
    PASSWORD_BREACH_TIMEOUT_SECONDS,
    TRASH_RETENTION,
    TRASH_RETENTION_MAX_DAYS,
    TRASH_RETENTION_MIN_DAYS,
    UPLOAD_QUOTA_DEFAULT_GB,
    UPLOAD_QUOTA_RANGE_GB,
)
from .sessions import CurrentUser, admin_user, current_user

log = logging.getLogger("wiki.system")

router = APIRouter(prefix="/api")

SETTINGS: dict[str, tuple[str, set[str]]] = {  # 키 → (기본값, 허용 값)
    "link_preview": ("off", {"on", "off"}),
    "map_geocode": ("off", {"on", "off"}),
    "external_image": ("off", {"on", "off"}),  # 끄면 브라우저가 외부 이미지 사이트에 접속하지 않는다 (FR-150-1)
    "signup_request": ("off", {"on", "off"}),  # 로그인 화면 회원가입 요청 (FR-87)
    "ip_block": ("off", {"on", "off"}),   # IP 차단 (FR-165)
    "geo_block": ("off", {"on", "off"}),  # IP 차단 안의 해외 IP 차단 (FR-165)
    "password_breach_check": ("off", {"on", "off"}),  # 유출된 비밀번호 체크 — 외부(HIBP)에 묻는다 (pwned_check.py)
    "password_breach_login": ("off", {"on", "off"}),  # 로그인 때마다 체크 — password_breach_check 가 켜져 있을 때만 동작
    # 휴지통 · 삭제한 파일 보관 일수 (FR-168). 읽는 곳은 retention.py — 범위 밖 값은 서버가 거절한다
    "trash_retention_days": (str(TRASH_RETENTION.days), {str(n) for n in range(TRASH_RETENTION_MIN_DAYS, TRASH_RETENTION_MAX_DAYS + 1)}),
    # 계정 보안 정책 (2026-12-03). 읽는 곳은 account_policy.py
    **{k: (str(d.days), {str(n) for n in range(lo, hi + 1)}) for k, (d, (lo, hi)) in account_policy.KEYS.items()},
    # DB 백업 주기 · 보관 · 자동 삭제 (2026-12-04). 읽는 곳은 backup_policy.py
    **backup_policy.SETTINGS,
    # 한 사람이 올린 파일 합계 상한 (GB, 2026-12-10 보안 점검 2차 F6). 읽는 곳은 upload_quota.py
    upload_quota.KEY: (str(UPLOAD_QUOTA_DEFAULT_GB), {str(n) for n in range(UPLOAD_QUOTA_RANGE_GB[0], UPLOAD_QUOTA_RANGE_GB[1] + 1)}),
    # 타임라인 문서로 받는 형식 묶음 (2026-12-17 요청자 지시). 묶음 · 형식은 doc_types.GROUPS, 읽는 곳은 doc_types.enabled_groups
    **{f"doc_type_{g}": ("on", {"on", "off"}) for g in doc_types.GROUPS},
}
PRIMARY_OWNER_ONLY = {"signup_request", "ip_block", "geo_block", "password_breach_check", "password_breach_login", "trash_retention_days", upload_quota.KEY, *account_policy.KEYS, *backup_policy.SETTINGS}
IP_BLOCK_KEYS = {"ip_block": "on", "geo_block": "geo"}  # 설정 키 → ip_block.State 의 칸  # owner 는 볼 수만 있다


def get_setting(conn: sqlite3.Connection, key: str) -> str:
    default, _ = SETTINGS[key]
    row = conn.execute("SELECT value FROM system_settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def _settings(conn: sqlite3.Connection) -> dict:
    """설정 값 + updated_at(마지막으로 바꾼 때, 한 번도 안 바꿨으면 None — 기본값) + defaults(기본값 — 화면에 보여 준다. 원본은 SETTINGS)."""
    out: dict = {k: get_setting(conn, k) for k in SETTINGS}
    rows = conn.execute(f"SELECT key, updated_at FROM system_settings WHERE key IN ({','.join('?' * len(SETTINGS))})",
                        tuple(SETTINGS)).fetchall()
    changed = {r["key"]: r["updated_at"] for r in rows}
    out["updated_at"] = {k: changed.get(k) for k in SETTINGS}
    out["defaults"] = {k: v[0] for k, v in SETTINGS.items()}
    # 계정 보안 정책 — 화면에서 바꾸지 않는 값 (policy.py). 화면 상단에 읽기 전용으로 보여 준다 (2026-12-03 요청자 지시)
    # 값 · 바꾼 때 · 기본값은 위의 키에 있다. 여기는 지금 적용 중인 일 수와 범위 (화면 안내 · 입력 칸)
    out["account_policy"] = {k: account_policy.days(conn, k) for k in account_policy.KEYS} | {
        "ranges": {k: list(r) for k, (_, r) in account_policy.KEYS.items()}}
    # DB 백업 — 화면의 고르기 칸 · 입력 범위 (원본은 policy.py)
    out["backup"] = {"interval_choices": list(BACKUP_INTERVAL_CHOICES_HOURS),
                     "retention_range": [BACKUP_RETENTION_MIN_DAYS, BACKUP_RETENTION_MAX_DAYS]}
    out["upload_quota_range"] = list(UPLOAD_QUOTA_RANGE_GB)  # 화면 입력 범위 (원본은 policy.py)
    out["doc_type_groups"] = {g: list(types) for g, types in doc_types.GROUPS.items()}  # 타임라인 문서 형식 묶음 → 확장자 (화면 안내)
    return out


@router.get("/admin/settings")
def read_settings(user: CurrentUser = Depends(admin_user), conn: sqlite3.Connection = Depends(get_conn)):
    return _settings(conn)


class SettingBody(BaseModel):
    value: str


@router.put("/admin/settings/{key}")
def write_setting(key: str, body: SettingBody, request: Request, user: CurrentUser = Depends(admin_user),
                  conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    if key not in SETTINGS:
        raise ApiError(404, "SETTING_NOT_FOUND", "없는 설정입니다.")
    if key in backup_policy.FREE_TEXT:  # 백업 경로 — 상대 경로만 (backup_policy.check_subdir)
        if key in PRIMARY_OWNER_ONLY and user.role != "primary-owner":
            raise ApiError(403, "PRIMARY_OWNER_ONLY", "이 설정은 최고 관리자(primary-owner)만 바꿀 수 있습니다.")
        try:
            body = SettingBody(value=backup_policy.check_subdir(request.app.state.settings, body.value))
        except backup_policy.BackupDirError as exc:
            raise ApiError(400, "INVALID_BACKUP_DIR", exc.args[0]) from None
    elif body.value not in SETTINGS[key][1]:
        raise ApiError(400, "INVALID_SETTING", "허용되지 않는 값입니다.")
    if key in PRIMARY_OWNER_ONLY and user.role != "primary-owner":
        raise ApiError(403, "PRIMARY_OWNER_ONLY", "이 설정은 최고 관리자(primary-owner)만 바꿀 수 있습니다.")
    if key in ("inactive_days", "dormant_lock_days"):
        mark = int(body.value) if key == "inactive_days" else account_policy.days(conn, "inactive_days")
        lock = int(body.value) if key == "dormant_lock_days" else account_policy.days(conn, "dormant_lock_days")
        if mark >= lock:
            raise ApiError(400, "INVALID_SETTING", "장기 미사용 표시 기간은 자동 잠금 기간보다 짧아야 합니다.")
    if key in IP_BLOCK_KEYS and body.value == "on":
        from dataclasses import replace
        from .ip_block import read_state  # 순환 import 를 피한다
        from .ip_block_api import refuse_self_block
        refuse_self_block(request, conn, replace(read_state(conn), **{IP_BLOCK_KEYS[key]: True}))
    with tx(conn):
        before = get_setting(conn, key)
        conn.execute(
            """INSERT INTO system_settings (key, value, updated_at, updated_by) VALUES (?, ?, ?, ?)
               ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at,
                                              updated_by = excluded.updated_by""",
            (key, body.value, iso(at), user.id),
        )
        if before != body.value:
            audit.append(conn, at=at, action="system.setting", actor_user_id=user.id, actor_login_id=user.login_id,
                         target_type="setting", target_id=key, detail={"key": key, "from": before, "to": body.value},
                         client_ip=client_ip(request))
    if key in IP_BLOCK_KEYS:
        request.app.state.ip_gate.reload()  # 서버 입구에 바로 적용
    return _settings(conn)


# 유출된 비밀번호 체크 — 연결 시험 (2026-12-03 요청자 지시). 켜 둘지 정하기 전에 이 서버에서 HIBP 가 실제로 되는지 본다.
# 사람의 비밀번호는 쓰지 않는다 — 유출 자료에 있는 것으로 널리 알려진 값과, 매번 새로 만든 난수 값을 묻는다.
# 앞은 '유출', 뒤는 '유출 아님' 이 나와야 정상. 설정이 꺼져 있어도 시험할 수 있다 (켜기 전에 확인하려는 것이므로).
BREACH_TEST_KNOWN = "P@ssw0rd"  # 공개 유출 자료에 흔한 값 (2026-12-03 실제 조회로 '유출' 확인)


@router.post("/admin/password-breach/test")
def password_breach_test(request: Request, user: CurrentUser = Depends(admin_user),
                         conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    if user.role != "primary-owner":
        raise ApiError(403, "PRIMARY_OWNER_ONLY", "이 설정은 최고 관리자(primary-owner)만 바꿀 수 있습니다.")
    import secrets
    import time
    from . import pwned_check
    started = time.monotonic()
    result: dict = {"ok": False, "known_breached": None, "random_breached": None, "error": None}
    try:
        result["known_breached"] = pwned_check.is_breached(BREACH_TEST_KNOWN)
        result["random_breached"] = pwned_check.is_breached(secrets.token_urlsafe(24))
        result["ok"] = result["known_breached"] is True and result["random_breached"] is False
    except pwned_check.BreachCheckError as exc:
        result["error"] = str(exc)  # 'OSError' · 'HTTP 503' 같은 까닭만 — 비밀번호 · 해시는 담지 않는다
    result["elapsed_ms"] = int((time.monotonic() - started) * 1000)
    result["timeout_seconds"] = PASSWORD_BREACH_TIMEOUT_SECONDS
    with tx(conn):
        audit.append(conn, at=at, action="system.password_breach_test", actor_user_id=user.id, actor_login_id=user.login_id,
                     detail={"ok": result["ok"], "error": result["error"], "elapsed_ms": result["elapsed_ms"]},
                     client_ip=client_ip(request))
    return result


@router.get("/admin/settings/dormant_lock_days/impact")
def dormant_impact(days: int, user: CurrentUser = Depends(admin_user), conn: sqlite3.Connection = Depends(get_conn),
                   at: datetime = Depends(now)):
    """잠금 기간을 days 로 바꾸면 바로(다음 정리 · 로그인 때) 잠길 사람 수 — 줄이기 전에 화면이 보여 준다. 이름은 내보내지 않는다"""
    lo, hi = account_policy.KEYS["dormant_lock_days"][1]
    if not lo <= days <= hi:
        raise ApiError(400, "INVALID_SETTING", "허용되지 않는 값입니다.")
    from datetime import timedelta
    return {"days": days, "users": dormant.would_lock(conn, at, timedelta(days=days))}


@router.get("/admin/settings/trash_retention_days/impact")
def retention_impact(days: int, user: CurrentUser = Depends(admin_user), conn: sqlite3.Connection = Depends(get_conn),
                     at: datetime = Depends(now)):
    """보관 기간을 days 로 바꾸면 다음 정리 때 영구 삭제될 휴지통 페이지 · 삭제한 파일 수 — 줄이기 전에 화면이 보여 준다"""
    if not TRASH_RETENTION_MIN_DAYS <= days <= TRASH_RETENTION_MAX_DAYS:
        raise ApiError(400, "INVALID_SETTING", "허용되지 않는 값입니다.")
    from datetime import timedelta
    cutoff = iso(at - timedelta(days=days))
    pages = conn.execute("SELECT COUNT(*) FROM pages WHERE deleted_at IS NOT NULL AND deleted_at < ?", (cutoff,)).fetchone()[0]
    files = conn.execute("SELECT COUNT(*) FROM images WHERE deleted_at IS NOT NULL AND deleted_at < ?", (cutoff,)).fetchone()[0]
    return {"days": days, "pages": pages, "files": files}


@router.get("/admin/backups/status")
def backup_status(request: Request, user: CurrentUser = Depends(admin_user), conn: sqlite3.Connection = Depends(get_conn),
                  at: datetime = Depends(now)):
    """DB 백업 현황 — 개수 · 전체 크기 · 마지막 · 다음 예정 시각 · 백업 기본 폴더 위치(데이터 폴더 기준) (시스템 설정 화면 안내용)."""
    from . import jobs
    settings = request.app.state.settings
    found = jobs.backups(settings)
    last = found[-1][1] if found else None
    nxt = max(at, last + backup_policy.interval(conn)) if last else at
    # 백업 기본 폴더를 데이터 폴더 기준 상대 경로로 (화면 미리보기용). 데이터 폴더 밖이면 None — 서버의 절대 경로는 화면에 내보내지 않는다
    base = settings.backup_dir.resolve()
    data = settings.data_dir.resolve()
    base_in_data = base.relative_to(data).as_posix() if base.is_relative_to(data) else None
    return {"count": len(found), "bytes": jobs.backup_bytes(settings), "oldest_at": iso(found[0][1]) if found else None,
            "last_at": iso(last) if last else None, "next_at": iso(nxt), "base_in_data": base_in_data}


@router.get("/admin/backups/impact")
def backup_impact(days: int, request: Request, user: CurrentUser = Depends(admin_user),
                  at: datetime = Depends(now)):
    """보관 기간을 days 로 두고 자동 삭제가 켜져 있으면 바로 지워질 백업 수 (가장 새 백업은 남긴다 — jobs.prune_backups) — 줄이거나 자동 삭제를 켜기 전에 화면이 보여 준다."""
    from . import jobs
    if str(days) not in backup_policy.SETTINGS[backup_policy.RETENTION][1]:
        raise ApiError(400, "INVALID_SETTING", "허용되지 않는 값입니다.")
    from datetime import timedelta
    found = jobs.backups(request.app.state.settings)
    return {"days": days, "backups": sum(1 for _, made in found[:-1] if at - made > timedelta(days=days)), "total": len(found)}


# 키 보관 위치 (2026-12-04 요청자 지시) — 화면에서는 보기만 한다. 바꾸는 것은 서버 파일(conf/keys.env 의 WIKI_KEY_DIR)로만.
# 화면에서 바꾸게 하면 관리자 계정 하나로 키를 다른 폴더로 옮겨 빼낼 수 있고, 키는 기동 때 읽어 바로 적용되지도 않으며,
# 비상 도구(keys.sh)가 읽는 값과 두 곳이 된다 (요청자와 확인, 2026-12-04).
# 위치는 서버의 절대 경로 대신 '~/…'(홈 폴더 아래일 때) 또는 설정 변수 이름으로만 보여 준다.
KEY_FILES = ("audit", "pepper", "secret", "collab", "tls_key", "tls_cert", "tls_pq_key", "tls_pq_cert")


@router.get("/admin/keys/status")
def key_status(request: Request, user: CurrentUser = Depends(admin_user)):
    import os
    import stat
    from pathlib import Path
    s = request.app.state.settings
    folder = s.key_folder.resolve()
    source = "keys_env" if s.keys_file else ("env" if os.environ.get("WIKI_KEY_DIR") else "default")
    home = Path.home().resolve()
    shown = "~/" + folder.relative_to(home).as_posix() if folder.is_relative_to(home) else None
    paths = {"audit": s.audit_key_path, "pepper": s.pepper_key_path, "secret": s.secret_key_path,
             "collab": s.collab_key_path, "tls_key": s.tls_key_path, "tls_cert": s.tls_cert_path,
             "tls_pq_key": s.tls_pq_key_path, "tls_pq_cert": s.tls_pq_cert_path}
    # 권한 확인은 POSIX(macOS · Linux)만 — Windows 는 권한 비트를 쓰지 않아(ACL) 확인하지 않고 None 으로 둔다
    posix = os.name == "posix"

    def private(p: Path) -> bool | None:
        """본인만 읽을 수 있나 (그룹 · 다른 사람 권한 없음 — 파일 600 · 폴더 700)."""
        if not posix or not p.exists():
            return None
        return stat.S_IMODE(p.stat().st_mode) & 0o077 == 0

    files = [{"kind": k, "name": paths[k].name, "exists": paths[k].is_file(),
              "private": None if k.endswith("_cert") else private(paths[k])} for k in KEY_FILES]  # 인증서는 공개해도 된다
    return {"source": source, "folder": shown, "folder_private": private(folder),
            "outside_data": not (folder.is_relative_to(s.data_dir.resolve()) or folder.is_relative_to(s.backup_dir.resolve())),
            "files": files}


@router.get("/features")
def features(user: CurrentUser = Depends(current_user), conn: sqlite3.Connection = Depends(get_conn)):
    """화면이 기능을 보일지 정할 때 쓴다 (판정은 각 API 가 다시 한다)."""
    # upload_accept — 페이지 파일 고르기 창의 형식 필터: 본문 이미지(설정과 상관없이) + 켠 형식 묶음 (images_api.detect_upload)
    docs = doc_types.accept(doc_types.enabled_groups(conn)).split(",")
    accept = list(dict.fromkeys([".png", ".jpg", ".jpeg", ".gif", ".webp", *filter(None, docs)]))
    return {"link_preview": get_setting(conn, "link_preview") == "on", "map_geocode": _geocode_on(conn),
            "external_image": get_setting(conn, "external_image") == "on", "upload_accept": ",".join(accept)}


def _geocode_on(conn: sqlite3.Connection) -> bool:
    """주소 자동 채우기 — 스위치가 켜져 있고 키도 있어야 한다."""
    return get_setting(conn, "map_geocode") == "on" and _has_maps_key(conn)


# ---------------------------------------------------------------- 구글 지도 키 (비밀값)

MAPS_KEY = "google_maps_key"


def _has_maps_key(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM system_settings WHERE key = ? AND value <> ''", (MAPS_KEY,)).fetchone() is not None


def _maps_key(conn: sqlite3.Connection, box: SecretBox) -> str | None:
    """DB 에는 암호문만 있다 (secret_store.py, D-66). 쓰는 순간에만 푼다."""
    row = conn.execute("SELECT value FROM system_settings WHERE key = ?", (MAPS_KEY,)).fetchone()
    return box.open(MAPS_KEY, row["value"]) if row and row["value"] else None


def _maps_key_out(conn: sqlite3.Connection, box: SecretBox) -> dict:
    row = conn.execute("SELECT updated_at FROM system_settings WHERE key = ? AND value <> ''", (MAPS_KEY,)).fetchone()
    key = _maps_key(conn, box)
    if row is None or key is None:
        return {"set": False, "hint": None, "updated_at": None}
    return {"set": True, "hint": "…" + key[-4:], "updated_at": row["updated_at"]}


@router.get("/admin/google-maps-key")
def read_maps_key(request: Request, user: CurrentUser = Depends(admin_user), conn: sqlite3.Connection = Depends(get_conn)):
    return _maps_key_out(conn, request.app.state.secret_box)


@router.put("/admin/google-maps-key")
def write_maps_key(body: SettingBody, request: Request, user: CurrentUser = Depends(admin_user),
                   conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    value = body.value.strip()
    if not map_geocode.KEY_RE.fullmatch(value):
        raise ApiError(400, "INVALID_SETTING", "구글 API 키 형식이 아닙니다 (영문 · 숫자 · _ · - 20~100자).")
    with tx(conn):
        conn.execute(
            """INSERT INTO system_settings (key, value, updated_at, updated_by) VALUES (?, ?, ?, ?)
               ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at,
                                              updated_by = excluded.updated_by""",
            (MAPS_KEY, request.app.state.secret_box.protect(MAPS_KEY, value), iso(at), user.id),
        )
        audit.append(conn, at=at, action="system.setting", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="setting", target_id=MAPS_KEY, detail={"key": MAPS_KEY, "to": "set", "hint": value[-4:]},
                     client_ip=client_ip(request))
    return _maps_key_out(conn, request.app.state.secret_box)


class RevealBody(BaseModel):
    password_envelope: Envelope  # {password} 를 담은 봉투 (FR-134)


@router.post("/admin/google-maps-key/reveal")
def reveal_maps_key(body: RevealBody, request: Request, response: Response, user: CurrentUser = Depends(admin_user),
                    conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    """키 값 보기 (2026-11-21 요청자 지시). 관리자만, 볼 때마다 감사 로그(system.secret_view, 값 없이).
    현재 비밀번호를 서버가 다시 확인해야 내준다 (FR-148-1) — 열려 있는 세션만으로는 볼 수 없다.
    틀리면 로그인과 같은 실패 횟수가 쌓이고 감사 로그(system.secret_view_fail)에 남는다.
    다른 응답에는 여전히 끝 4자리만 나간다. POST + no-store — 주소창 · 캐시 · 미리 가져오기에 남지 않게."""
    password = open_for_user(request, body.password_envelope, "reauth", user, at)["password"]
    key = _maps_key(conn, request.app.state.secret_box)
    if key is None:  # 볼 것이 없으면 비밀번호 시도를 쓰지 않는다
        raise ApiError(404, "NOT_FOUND", "구글 지도 키가 설정되어 있지 않습니다.")
    confirm_password(conn, user, password, at, client_ip(request), "system.secret_view_fail")
    with tx(conn):
        audit.append(conn, at=at, action="system.secret_view", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="setting", target_id=MAPS_KEY, detail={"key": MAPS_KEY, "hint": key[-4:]},
                     client_ip=client_ip(request))
    response.headers["Cache-Control"] = "no-store"
    return {"value": key}


@router.delete("/admin/google-maps-key")
def clear_maps_key(request: Request, user: CurrentUser = Depends(admin_user),
                   conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    with tx(conn):
        cur = conn.execute("DELETE FROM system_settings WHERE key = ?", (MAPS_KEY,))
        if cur.rowcount:
            audit.append(conn, at=at, action="system.setting", actor_user_id=user.id, actor_login_id=user.login_id,
                         target_type="setting", target_id=MAPS_KEY, detail={"key": MAPS_KEY, "to": "cleared"},
                         client_ip=client_ip(request))
    return _maps_key_out(conn, request.app.state.secret_box)


@router.get("/map/geocode")
def map_geocode_api(q: str, request: Request, user: CurrentUser = Depends(current_user),
                    conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    """장소 이름 · 주소 → 주소 한 줄 {address} (없으면 null). 키가 없으면 409 MAP_KEY_OFF."""
    if get_setting(conn, "map_geocode") != "on":
        raise ApiError(409, "MAP_GEOCODE_OFF", "구글 지도 API 가 꺼져 있습니다.")
    key = _maps_key(conn, request.app.state.secret_box)
    if key is None:
        raise ApiError(409, "MAP_KEY_OFF", "구글 지도 키가 설정되어 있지 않습니다.")
    query = _map_query(q)
    if query is None:
        raise ApiError(400, "INVALID_QUERY", "장소 이름이나 주소를 확인하세요.")
    # 한 사람이 서버를 구글 호출 통로로 쓰지 못하게 (과금). 감사 로그의 호출 기록으로 센다.
    # 한 사람당 한 번에 하나씩만 — 동시에 여러 개를 보내면 모두 기록 전의 같은 수를 보고 상한을 넘었다 (보안 점검 F35)
    with _geocoding_lock:
        if user.id in _geocoding:
            raise ApiError(429, "MAP_GEOCODE_LIMIT", "잠시 뒤 다시 시도하세요.")
        _geocoding.add(user.id)
    try:
        n = conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'map.geocode' AND actor_user_id = ? AND at > ?",
                         (user.id, iso(at - MAP_GEOCODE_USER_WINDOW))).fetchone()[0]
        if n >= MAP_GEOCODE_USER_CALLS:
            raise ApiError(429, "MAP_GEOCODE_LIMIT", "잠시 뒤 다시 시도하세요.")
        address, reason = None, None
        try:
            address = map_geocode.geocode(query, key)  # 트랜잭션 밖 — 외부 접속은 느리다
        except map_geocode.GeocodeError as exc:
            reason = exc.msg
        _record_geocode(conn, request, user, at, reason, address)
    finally:
        with _geocoding_lock:
            _geocoding.discard(user.id)
    if reason:
        raise ApiError(502, "MAP_GEOCODE_FAILED", reason.text, params=reason.params)
    return {"address": address}


_geocoding: set[int] = set()  # 지금 구글을 부르는 중인 사람
_geocoding_lock = threading.Lock()


def _record_geocode(conn, request, user, at, reason, address) -> None:
    with tx(conn):
        # 서버가 외부로 나간 기록 (통제 대상). 검색어(장소 · 주소)는 남기지 않는다
        audit.append(conn, at=at, action="map.geocode", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="url", detail={"host": map_geocode.HOST, "ok": reason is None, "found": address is not None},
                     client_ip=client_ip(request))


# ---------------------------------------------------------------- 링크 미리보기

def _out(row: sqlite3.Row, page_id: int) -> dict:
    return {
        "url": row["url"], "ok": bool(row["ok"]), "title": row["title"], "description": row["description"],
        "site_name": row["site_name"], "host": urlsplit(row["url"]).hostname,
        "image": f"/api/link-previews/{row['id']}/image?page_id={page_id}&k={_image_key(row['url'])}" if row["image"] is not None else None,
    }


def _linked(conn: sqlite3.Connection, url: str, page_id: int) -> bool:
    """이 페이지를 위해 가져온(편집 화면에서 받은) 미리보기인가 (6차 F25 · F26)"""
    return conn.execute("SELECT 1 FROM link_preview_pages WHERE url = ? AND page_id = ?", (url, page_id)).fetchone() is not None


def _image_key(url: str) -> str:
    """축소본 주소에 붙는 값 — 그 링크 주소를 아는 사람만 만들 수 있다 (번호만 바꿔 남의 축소본을 훑지 못하게)."""
    return hashlib.sha256(b"link-preview-image:" + url.encode()).hexdigest()[:32]


# 동시에 밖으로 나가는 수 — 느린 서버를 여러 개 걸어 요청 처리 스레드를 다 붙잡지 못하게 (사람별 · 전체)
_fetching: dict[int, int] = {}
_fetching_lock = threading.Lock()


def _fetch_enter(user_id: int) -> bool:
    with _fetching_lock:
        if _fetching.get(user_id, 0) >= LINK_PREVIEW_USER_PARALLEL or sum(_fetching.values()) >= LINK_PREVIEW_PARALLEL:
            return False
        _fetching[user_id] = _fetching.get(user_id, 0) + 1
        return True


def _fetch_leave(user_id: int) -> None:
    with _fetching_lock:
        n = _fetching.get(user_id, 0) - 1
        if n > 0:
            _fetching[user_id] = n
        else:
            _fetching.pop(user_id, None)


def _fresh(row: sqlite3.Row, at: datetime) -> bool:
    ttl = LINK_PREVIEW_TTL if row["ok"] else LINK_PREVIEW_FAIL_TTL
    return parse_iso(row["fetched_at"]) + ttl > at


def _in_page(conn: sqlite3.Connection, page_id: int, version_no: int | None, *urls: str) -> bool:
    """화면이 보는 판(version_no — 예전 판 보기 화면, 없으면 지금 판)의 본문에 이 주소가 들어 있는가.
    판 하나만 본다 — 모든 판을 훑으면 큰 판을 많이 쌓은 페이지 하나로 요청마다 수 GB 를 읽게 할 수 있었다 (6차 점검 F9)"""
    row = conn.execute(
        "SELECT body_json FROM page_versions WHERE page_id = ? AND version_no = ?" if version_no is not None
        else "SELECT v.body_json FROM pages p JOIN page_versions v ON v.id = p.current_version_id WHERE p.id = ?",
        (page_id, version_no) if version_no is not None else (page_id,)).fetchone()
    return row is not None and any(n in row[0] for url in urls for n in (url, json.dumps(url)[1:-1]))


@router.get("/link-preview")
def get_preview(url: str, request: Request, page_id: int | None = None, mode: str = "", version_no: int | None = None, user: CurrentUser = Depends(current_user),
                conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    """page_id — 화면이 지금 보는 페이지 번호. version_no — 예전 판 보기 화면의 판 번호. mode=edit — 편집 화면.

    - 저장된 미리보기는 그 페이지를 볼 수 있고 그 페이지(화면이 보는 판)에 이 주소가 있을 때만 준다 (보안 점검 2차 F16).
      예전에는 주소만 알면 누구나 받아, 남(개인 스페이스 포함)이 그 주소를 미리 봤는지 알 수 있었다.
      판은 화면이 보는 판 하나만 본다 (6차 F9).
    - 밖에 나가 새로 가져오는 것은 편집 화면에서 그 페이지를 편집할 수 있을 때만 — 보기만 하는 사람의 이름 · 횟수로
      가져오지 않게 (2026-12-08 요청자 결정, 보안 점검 F36). 편집 중에는 아직 저장하지 않은 주소도 가져온다."""
    if get_setting(conn, "link_preview") != "on":
        raise ApiError(409, "LINK_PREVIEW_OFF", "링크 미리보기가 꺼져 있습니다.")
    try:
        target = link_preview.check_url(url)
    except link_preview.PreviewError:
        raise ApiError(400, "INVALID_URL", "미리보기를 만들 수 없는 주소입니다.") from None
    bare = {"url": target, "ok": False, "title": None, "description": None, "site_name": None,
            "host": urlsplit(target).hostname, "image": None}  # 주소만 보이는 카드
    if page_id is None:
        return bare
    from .pages_api import load_page  # 함수 안 — pages_api 가 이 모듈(get_setting)을 먼저 읽는다 (순환 import)
    page = load_page(conn, page_id, viewer=user)  # 볼 수 없으면 404
    editing = mode == "edit" and can_edit(conn, user, page)
    row = conn.execute("SELECT * FROM link_previews WHERE url = ?", (target,)).fetchone()
    # 저장된 것은 이 페이지를 위해 가져온 것만 준다 — 캐시는 주소마다 하나라, 자기 페이지에 주소를 적으면 남이 그 주소를
    # 미리 봤는지 알 수 있었다 (6차 F25). 편집 화면에서 묶이지 않은 주소는 새로 가져온다 (밖의 공개된 내용일 뿐이다)
    linked = row is not None and _linked(conn, target, page_id)
    if not editing:  # 보기 화면 — 그 페이지에 있는 주소의 저장된 것(오래됐어도)만
        return _out(row, page_id) if linked and _in_page(conn, page_id, version_no, url, target) else bare
    if linked and _fresh(row, at):
        return _out(row, page_id)

    # 한 사람이 서버를 외부 접속 통로로 쓰지 못하게 — 새로 가져오는 수만 센다 (캐시는 세지 않는다)
    since = iso(at - LINK_PREVIEW_USER_WINDOW)
    n = conn.execute("SELECT COUNT(*) FROM link_previews WHERE fetched_by = ? AND fetched_at > ?",
                     (user.id, since)).fetchone()[0]
    if n >= LINK_PREVIEW_USER_FETCHES:
        raise ApiError(429, "LINK_PREVIEW_LIMIT", "잠시 뒤 다시 시도하세요.")

    if not _fetch_enter(user.id):
        raise ApiError(429, "LINK_PREVIEW_LIMIT", "잠시 뒤 다시 시도하세요.")
    reason = None
    try:
        p = link_preview.fetch(target)  # 트랜잭션 밖 — 외부 접속은 느리다
    except link_preview.PreviewError as exc:
        p, reason = None, str(exc)
    except Exception as exc:  # noqa: BLE001 — 밖으로 나간 시도는 어떤 예외로 끝나도 횟수 · 감사 기록에 남긴다 (보안 점검 F24)
        log.error("링크 미리보기 가져오기 예외 (%s)", type(exc).__name__)
        p, reason = None, type(exc).__name__
    finally:
        _fetch_leave(user.id)
    parts = urlsplit(target)
    with tx(conn):
        conn.execute(
            """INSERT INTO link_previews (url, ok, title, description, site_name, image, image_type, fetched_at, fetched_by)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(url) DO UPDATE SET ok = excluded.ok, title = excluded.title, description = excluded.description,
                 site_name = excluded.site_name, image = excluded.image, image_type = excluded.image_type,
                 fetched_at = excluded.fetched_at, fetched_by = excluded.fetched_by""",
            (target, 1 if p else 0, p and p.title, p and p.description, p and p.site_name,
             p and p.image, p and p.image_type, iso(at), user.id),
        )
        conn.execute("INSERT OR IGNORE INTO link_preview_pages (url, page_id) VALUES (?, ?)", (target, page_id))
        # 서버가 외부로 나간 기록 (통제 대상). 주소의 ?뒤(검색어 · 토큰이 들어갈 수 있다)는 남기지 않는다
        audit.append(conn, at=at, action="link_preview.fetch", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="url", detail={"host": parts.hostname, "path": parts.path[:200], "ok": p is not None, "page_id": page_id,
                                                **({"reason": reason} if reason else {})},
                     client_ip=client_ip(request))
    row = conn.execute("SELECT * FROM link_previews WHERE url = ?", (target,)).fetchone()
    return _out(row, page_id)


@router.get("/link-previews/{preview_id}/image")
def preview_image(preview_id: int, page_id: int = 0, k: str = "", user: CurrentUser = Depends(current_user),
                  conn: sqlite3.Connection = Depends(get_conn)):
    """축소본 — 볼 수 있는 페이지를 위해 가져온 미리보기의 것만. 번호 · 열쇠만 보면 주소를 짐작해 남이 그 주소를 미리 봤는지
    알 수 있었다 (6차 F26)"""
    if get_setting(conn, "link_preview") != "on":
        raise ApiError(409, "LINK_PREVIEW_OFF", "링크 미리보기가 꺼져 있습니다.")
    from .pages_api import load_page  # 함수 안 — 순환 import
    load_page(conn, page_id, viewer=user)  # 볼 수 없으면 404
    row = conn.execute("SELECT url, image, image_type FROM link_previews WHERE id = ?", (preview_id,)).fetchone()
    if (row is None or row["image"] is None or not hmac.compare_digest(k, _image_key(row["url"]))
            or not _linked(conn, row["url"], page_id)):
        raise ApiError(404, "NOT_FOUND", "이미지가 없습니다.")
    return Response(row["image"], media_type=row["image_type"],
                    headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600"})

