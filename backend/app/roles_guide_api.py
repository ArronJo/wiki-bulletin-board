"""역할과 권한 안내 (2026-12-03 요청자 지시) — 도움말의 관리자 전용 절. owner 이상만 받는다.

내용을 서버에 두는 까닭: 화면 문구 파일(messages/*.json)은 모든 사용자의 브라우저로 내려가므로, 화면에서 숨겨도
member 가 글자를 볼 수 있다. 여기 두면 member 의 브라우저에는 오지 않는다.

표의 근거 — 판정은 각 모듈이 한다. 규칙을 바꾸면 이 표도 함께 고친다:
  페이지 · 개인 스페이스: access.py · privacy.py / 스페이스: projects_api.py / 사용자: users_api.py MANAGEABLE ·
  signup_api.py / 시스템 설정: system_api.py PRIMARY_OWNER_ONLY / 유출 안내: breach_notice_api.py / 잠금: dormant.py · auth_api.py (로그인 실패)
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from . import i18n
from .policy import LOGIN_MAX_FAILURES, LOGIN_THROTTLE_FIRST, LOGIN_THROTTLE_MAX
from .sessions import CurrentUser, admin_user

router = APIRouter(prefix="/api/admin")

ROLES = [
    ("primary-owner", "최고 관리자", "위키를 처음 설정할 때 만든 계정. 한 명뿐이며 삭제 · 초기화할 수 없습니다."),
    ("owner", "관리자", "최고 관리자가 지정한 관리자. 관리 메뉴를 쓰고 member 를 관리합니다."),
    ("member", "일반 사용자", "페이지를 읽고 쓰는 사용자. 관리 메뉴는 보이지 않습니다."),
]

# (할 일, member, owner, primary-owner)
MATRIX = [
    ("공개 스페이스의 페이지 보기", "O", "O", "O"),
    ("페이지 만들기 · 댓글 · 타임라인 일정 넣기", "O", "O", "O"),
    ("페이지 편집", "내 글 · 권한 받은 글 · 편집자인 스페이스", "내 글 · 권한 받은 글 · 편집자인 스페이스", "모든 페이지"),
    ("페이지 삭제 · 이동", "내 글 · 권한 받은 글 · 편집자인 스페이스", "모든 페이지", "모든 페이지"),
    ("지난 버전 되돌리기 · 편집 권한 주고 빼기", "등록한 글만", "등록한 글만", "등록한 글만"),
    ("페이지 복제", "X", "X", "O"),
    ("남의 개인 스페이스", "X", "X", "읽기만 (볼 때 감사 로그)"),
    ("스페이스 만들기 · 이름 바꾸기 · 지우기 · 편집자 지정", "X", "O", "O"),
    ("관리 메뉴 (사용자 · 휴지통 · 파일 · 감사 로그 · 데이터 · 대시보드 · IP 위치 · 시스템 설정)", "X", "O", "O"),
    ("사용자 등록 · 비밀번호 초기화 · 잠금 해제 · 삭제", "X", "member 만", "owner · member"),
    ("회원가입 요청 승인 · 거절", "X", "X", "O"),
    ("시스템 설정 — 링크 미리보기 · 외부 이미지 · 구글 지도", "X", "O", "O"),
    ("시스템 설정 — 회원가입 요청 · IP 차단 · 휴지통 보관 기간 · 계정 보안 정책", "X", "보기만", "O"),
    ("개인정보 유출 안내 — 쓰기 · 게시 · 게시 끝내기", "X", "보기만", "O"),
    ("장기 미사용 자동 잠금", "대상", "대상", "제외"),
    ("로그인 연속 실패", "{n}회면 잠금", "{n}회면 잠금", "잠그지 않고 기다리게 함 ({first}분부터 두 배, 최대 {max}분)"),
]

NOTES = [
    "개인 스페이스는 위 표보다 앞섭니다 — 주인만 편집 · 삭제 · 이동하고, 최고 관리자도 읽기만 합니다.",
    "owner 는 권한을 받거나 스페이스 편집자로 지정되어야 남의 글을 편집합니다. 삭제 · 이동은 권한 없이 합니다.",
    "등록한 사람이 삭제된 글은 읽기 전용이 되고, 최고 관리자만 편집합니다.",
    "이 안내는 관리자에게만 보입니다. 다만 매뉴얼의 '8. 역할과 권한' 은 모든 사용자가 볼 수 있습니다.",
]


@router.get("/roles-guide")
def roles_guide(request: Request, user: CurrentUser = Depends(admin_user)):
    loc = i18n.locale_of(request)
    tr = lambda s, **p: i18n.translate(s, p or None, loc)  # noqa: E731
    params = {"n": LOGIN_MAX_FAILURES, "first": int(LOGIN_THROTTLE_FIRST.total_seconds() // 60),
              "max": int(LOGIN_THROTTLE_MAX.total_seconds() // 60)}
    return {
        "roles": [{"role": r, "name": tr(n), "desc": tr(d)} for r, n, d in ROLES],
        "matrix": [{"task": tr(task), "member": tr(m, **params), "owner": tr(o, **params), "primary_owner": tr(p, **params)}
                   for task, m, o, p in MATRIX],
        "notes": [tr(n) for n in NOTES],
    }
