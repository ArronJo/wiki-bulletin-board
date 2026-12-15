"""모든 API 는 인증이 필수다. 인증 없이 받는 것은 아래 예외 목록뿐 (FR-141, docs/design/10. API 인증.html).

새 경로를 만들면서 인증 의존성(any_user · current_user · admin_user · peek_user)을 빠뜨리면 이 시험이 실패한다.
예외를 늘리려면 여기 목록과 문서를 함께 고친다 — 목록에 없는 공개 경로는 생기지 않는다.
"""

from __future__ import annotations

import re

from fastapi.routing import APIRoute

AUTH_DEPS = {"any_user", "current_user", "admin_user", "peek_user"}  # peek_user — 세션을 연장하지 않고 확인

# (방법, 경로) → 왜 인증 없이 받는가
PUBLIC = {
    ("POST", "/api/auth/login"): "로그인",
    ("GET", "/api/auth/password-key"): "로그인 비밀번호 봉투용 공개 키 · 일회용 값",
    ("GET", "/api/auth/password-policy"): "비밀번호 규칙 안내",
    ("GET", "/api/setup/status"): "최초 설정 필요 여부",
    ("POST", "/api/setup/token"): "최초 등록 토큰 발급(콘솔에만)",
    ("POST", "/api/setup"): "최초 관리자 등록(토큰 필요)",
    ("GET", "/api/health"): "로그인 화면 서버 상태",
    ("GET", "/api/branding"): "로그인 화면 회사 이름 (FR-164)",
    ("GET", "/api/branding/logo"): "로그인 화면 로고 (FR-164)",
    ("GET", "/api/branding/favicon"): "파비콘 — 로그인 화면 탭에도 보인다 (FR-164)",
    ("GET", "/api/branding/font"): "로그인 화면 회사 이름 글꼴 (FR-164)",
    ("GET", "/api/signup/status"): "로그인 화면 회원가입 요청 버튼 표시 여부 (FR-87)",
    ("POST", "/api/signup"): "회원가입 요청 — 설정이 켜져 있을 때만 받는다 (FR-87)",
    ("GET", "/api/breach-notices"): "게시 중인 개인정보 유출 안내 — 로그인하지 못하는 사람도 로그인 화면에서 본다 (breach_notice_api.py)",
    ("POST", "/api/breach-notices/{notice_id}/lookup"): "개인별 유출 항목 조회 — 식별값 + 조회 코드로 확인한다. 대상자는 위키 계정이 없을 수 있다 (breach_notice_api.py)",
    ("PUT", "/api/auth/locale"): "로그인 화면에서 화면 언어 고르기 — 로그인했으면 사용자 정보에도 남긴다 (다국어)",
}
# 서버끼리만 — 로그인 쿠키 대신 비밀값 헤더(x-collab-secret)로 확인한다
INTERNAL = {
    ("POST", "/internal/collab/auth"),
    ("GET", "/internal/collab/{page_id}/state"),
    ("PUT", "/internal/collab/{page_id}/state"),
    ("GET", "/internal/collab/{page_id}/latest"),
    ("GET", "/internal/collab/{page_id}/saved"),  # 채우기가 저장본 그대로였는지 대조 (F25)  # 'saved:N' 알림 확인 (마지막 버전 · 만든 사람)
    ("POST", "/internal/collab/recheck"),  # 열린 공동 편집 연결 다시 확인 (권한 회수 · 로그아웃 뒤 끊기)
}


def all_routes(app) -> list[APIRoute]:
    out: list[APIRoute] = []

    def walk(rs):
        for r in rs:
            if isinstance(r, APIRoute):
                out.append(r)
            elif hasattr(r, "include_context"):
                walk(r.include_context.included_router.routes)
            elif hasattr(r, "routes"):
                walk(r.routes)

    walk(app.router.routes)
    return out


def _deps(d, acc: set[str]) -> set[str]:
    for x in d.dependencies:
        acc.add(getattr(x.call, "__name__", str(x.call)))
        _deps(x, acc)
    return acc


def test_only_listed_routes_are_public(env):
    client, *_ = env
    open_routes = {
        (m, r.path) for r in all_routes(client.app) for m in r.methods
        if not (_deps(r.dependant, set()) & AUTH_DEPS)
    }
    assert open_routes == set(PUBLIC) | INTERNAL


def test_every_other_route_answers_401_without_cookie(env):
    client, *_ = env
    client.cookies.clear()
    for r in all_routes(client.app):
        for m in r.methods:
            if (m, r.path) in PUBLIC or (m, r.path) in INTERNAL:
                continue
            res = client.request(m, re.sub(r"\{[^}]+\}", "1", r.path), json={})
            assert res.status_code == 401, (m, r.path, res.status_code)
    assert client.get("/api/auth/session").status_code == 401


def test_internal_routes_need_secret(env):
    client, *_ = env
    for m, p in INTERNAL:
        assert client.request(m, p.replace("{page_id}", "1"), json={}).status_code == 403
