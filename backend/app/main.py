"""FastAPI 진입점. 127.0.0.1 에서만 띄운다 (docs/design/03. 아키텍처.md §2-2)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI

from . import search_index
from . import breach_notice_api, roles_guide_api, timeline_api, dashboard_api, files_api, access_api, audit, branding_api, ip_block, ip_block_api, signup_api, comments_api, devices_api, ip_location_api, image_store, link_preview, passwords, recent_api, audit_api, auth_api, data_jobs, health, projects_api, request_guard, collab, images_api, jobs, pages_api, search_api, setup_token, system_api, trash_api, users_api
from .config import Settings, load_settings
from .db import connect, migrate, tx
from .deps import Clock, utc_now
from .errors import install_error_handlers
from .origin_guard import LoopbackHostGuard, OriginGuard
from .startup_checks import run_startup_checks
from .password_transport import PasswordTransport
from .unknown_logins import UnknownLoginFailures
from . import backup_policy, file_store, secret_store
from .policy import ENVELOPE_USER_REQUESTS, ENVELOPE_USER_WINDOW, LOGIN_ID_IP_REQUESTS, LOGIN_IP_REQUESTS, LOGIN_IP_WINDOW
from .security_headers import ApiSecurityHeaders

log = logging.getLogger("wiki")


def _setup_logging(settings: Settings) -> None:
    settings.logs_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    root = logging.getLogger("wiki")
    root.setLevel(logging.INFO)
    for old in list(root.handlers):  # 같은 프로세스에서 다시 만들 때 옛 경로로 쓰지 않게
        root.removeHandler(old)
        old.close()
    for handler in (
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(settings.logs_dir / "app.log", encoding="utf-8"),
    ):
        handler.setFormatter(fmt)
        root.addHandler(handler)


def create_app(
    settings: Settings | None = None,
    clock: Clock = utc_now,
    console: setup_token.Console = setup_token.stdout_console,
) -> FastAPI:
    settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        for d in (settings.db_path.parent, settings.uploads_dir, settings.backup_dir):
            d.mkdir(parents=True, exist_ok=True)
        # 데이터 폴더는 이 계정만 읽는다 (DB · 올린 파일 · 로그 · 백업 · 내보내기 zip). 이미 넓게 만들어진 폴더도 여기서 고친다.
        # Windows 는 chmod 가 읽기 전용 표시만 바꾼다 — 폴더 권한(ACL)은 설치한 사람이 정한다 (docs/07. 보안과 유출 대비.md)
        settings.logs_dir.mkdir(parents=True, exist_ok=True)
        if os.name == "posix":
            for d in (settings.data_dir, settings.db_path.parent, settings.uploads_dir, settings.backup_dir, settings.logs_dir):
                try:
                    os.chmod(d, 0o700)
                except OSError as exc:
                    log.warning("폴더 권한을 0700 으로 바꾸지 못했습니다: %s (%s)", d, exc)
        _setup_logging(settings)
        log.info("data_dir = %s", settings.data_dir)
        log.info("backup_dir = %s (기본 폴더 · 아래 경로는 시스템 설정 backup_subdir)", settings.backup_dir)
        log.info("keys_file = %s", settings.keys_file or "없음 (환경변수 · 기본 위치)")
        log.info("cookie_secure = %s", settings.cookie_secure)
        log.info("branding = name %s · logo %s · font %s", "있음" if settings.branding.name else "없음", settings.branding.logo or "없음", settings.branding.font or "없음")
        app.state.checks = run_startup_checks()
        # 링크 미리보기가 외부 https 를 확인할 CA 묶음 (FR-144). 무엇을 쓰는지 찍는다
        app.state.checks["link_preview_ca"] = link_preview.configure(settings.ca_file)
        log.info("link_preview_ca = %s", app.state.checks["link_preview_ca"])
        log.info("schema version = %s", migrate(settings.db_path))
        app.state.ip_gate.reload()
        st = app.state.ip_gate.state
        log.info("ip_block = %s · 해외 차단 %s · 차단 목록 %d (주소 %d · 장소 %d) · 예외 허용 %d (FR-165)",
                 "켜짐" if st.on else "꺼짐", "켜짐" if st.geo else "꺼짐", len(st.deny) + len(st.places), len(st.deny),
                 len(st.places), len(st.allow) + len(st.allow_places))
        conn = connect(settings.db_path)
        try:
            log.info("audit = %s", audit.prepare(settings, conn, clock(), open_segment=True))
            log.info("audit anchor = %s", audit.check_anchor(conn, clock()))  # 끝부분 잘림 확인 (보안 점검 L3)
            log.info("search index = compact %s", search_index.ensure(conn) or "ok")  # 띄어쓰기 무시 색인 (보안 점검 F10)
            # 비밀번호 페퍼 키 (FR-135). 없거나 DB 와 안 맞으면 기동하지 않는다
            app.state.checks["password_pepper"] = passwords.prepare(settings, conn)
            log.info("password_pepper = %s", app.state.checks["password_pepper"])
            # DB 에 넣는 비밀값 (D-66). 키가 없거나 안 맞으면 기동하지 않는다. 남은 평문은 여기서 암호화한다
            app.state.secret_box, secret_status = secret_store.prepare(settings, conn, clock())
            log.info("secret_store = %s", secret_status)
            # 업로드 파일 암호화 (2026-12-04) — 키를 설치하고, 남아 있는 평문 파일을 암호문으로 바꾼다
            file_store.install(app.state.secret_box.file_box())
            sealed = file_store.seal_existing(settings.uploads_dir)
            if sealed:
                with tx(conn):
                    audit.append(conn, at=clock(), action="system.file_encrypt", detail={"files": sealed})
            log.info("file_store = aes-256-gcm (secret-store.key 에서 HKDF 로 뽑은 키) · 이번에 암호화 %d개", sealed)
            # 사용자가 없으면 최초 등록 토큰을 발급해 콘솔에 찍는다 (FR-73)
            setup_token.ensure_token(conn, clock(), console)
            app.state.collab_secret = collab.prepare(settings)
            # 내보내기 · 가져오기 도중에 꺼졌으면 넣다 만 것을 지우고 잠금을 푼다 (FR-130)
            recovered = data_jobs.recover(settings, conn, clock())
            if recovered:
                log.warning("data jobs recovered after restart = %s", recovered)
            # 예전 위치(uploads 바로 아래)의 파일 · 이동 중 꺼져 남은 파일을 제자리로 옮긴다
            placed = image_store.settle(conn, settings.uploads_dir)
            log.info("image_store = %s · moved %s · missing %s", image_store.LAYOUT, placed["moved"], placed["missing"])
            log.info("collab = 127.0.0.1:%s · key %s", settings.collab_port, settings.collab_key_path)
        finally:
            conn.close()
        conn = connect(settings.db_path)
        try:  # 시스템 설정 값 (backup_policy). 화면에서 바꾸면 정기 작업이 바로 따른다 — 이 줄은 기동 때 값
            log.info("backup every %s, keep %s, auto prune %s, to %s", backup_policy.interval(conn), backup_policy.retention(conn),
                     "on" if backup_policy.auto_prune(conn) else "off", backup_policy.backup_dir(settings, conn))
        finally:
            conn.close()
        task = asyncio.create_task(jobs.run_forever(settings, clock)) if settings.jobs_enabled else None
        try:
            yield
        finally:
            if task:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    app = FastAPI(title="wiki", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.clock = clock
    app.state.console = console
    app.state.unknown_logins = UnknownLoginFailures()
    app.state.signup_throttle = signup_api.SignupThrottle()
    # 로그인 전에 부를 수 있는 무거운 요청의 주소별 상한 (대량 요청으로 CPU · 메모리를 채우지 못하게)
    app.state.login_throttle = signup_api.SignupThrottle(LOGIN_IP_REQUESTS, LOGIN_IP_WINDOW)
    app.state.login_id_throttle = signup_api.SignupThrottle(LOGIN_ID_IP_REQUESTS, LOGIN_IP_WINDOW)
    app.state.envelope_user_throttle = signup_api.SignupThrottle(ENVELOPE_USER_REQUESTS, ENVELOPE_USER_WINDOW)  # 사용자별 (F1)
    app.state.breach_notice_guard = breach_notice_api.PublicReadGuard()  # 인증 없이 받는 유출 안내 조회의 요청 수 제한
    app.state.breach_lookup_guard = breach_notice_api.PublicReadGuard()  # 개인별 유출 항목 조회 — 같은 규칙, 따로 센다
    app.state.ip_gate = ip_block.IpGate(settings.db_path)
    app.state.password_transport = PasswordTransport()  # 기동마다 새 키 쌍 (FR-134)
    install_error_handlers(app)
    # 가장 안쪽 — 다른 사이트에서 온 요청(OriginGuard)을 먼저 버린 뒤 같은 요청을 거른다
    app.add_middleware(request_guard.RequestGuard, db_path=settings.db_path, window_ms=settings.request_guard_ms)
    app.add_middleware(OriginGuard, allowed_origins=settings.allowed_origins)
    # IP 차단 (FR-165) — 다른 검사보다 먼저 막는다. 감사 로그의 브라우저 정보는 남기지 않는다
    app.add_middleware(ip_block.IpBlockMiddleware, gate=app.state.ip_gate, clock=clock)
    app.add_middleware(audit.RequestUserAgent)
    app.add_middleware(LoopbackHostGuard)  # DNS 리바인딩 (5차 F12)
    app.add_middleware(ApiSecurityHeaders)  # 맨 바깥 — 위 검사들이 거절한 응답에도 붙는다 (D-65)
    app.include_router(auth_api.router)
    app.include_router(devices_api.router)
    app.include_router(ip_location_api.router)
    app.include_router(system_api.router)
    app.include_router(pages_api.router)
    app.include_router(comments_api.router)
    app.include_router(images_api.router)
    app.include_router(files_api.router)
    app.include_router(dashboard_api.router)
    app.include_router(roles_guide_api.router)  # 도움말의 역할과 권한 (관리자 전용)
    app.include_router(trash_api.router)
    app.include_router(users_api.router)
    app.include_router(signup_api.router)
    app.include_router(ip_block_api.router)
    app.include_router(search_api.router)
    app.include_router(recent_api.router)
    app.include_router(access_api.router)
    app.include_router(collab.router)
    app.include_router(audit_api.router)
    app.include_router(timeline_api.spaces)  # /api/projects/{id}/timelines — 스페이스 타임라인 (WBS)
    app.include_router(timeline_api.router)
    app.include_router(data_jobs.router)  # /api/projects/export · import 를 /{project_id} 보다 먼저
    app.include_router(projects_api.router)

    app.include_router(health.router)
    app.include_router(branding_api.router)
    app.include_router(breach_notice_api.router)  # 개인정보 유출 안내 — 게시 중인 것은 인증 없이 (로그인 화면)

    return app
