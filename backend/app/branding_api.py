"""로그인 화면의 회사 이름 · 로고 (FR-164) — 로그인 전에 보여야 해서 인증 없이 받는다 (tests/test_auth_required.py PUBLIC)."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import Response

from .errors import ApiError
from .i18n import Msg

router = APIRouter(prefix="/api")


@router.get("/branding")
def branding(request: Request):
    b = request.app.state.settings.branding
    return {"name": b.name, "has_logo": b.logo is not None, "has_favicon": b.favicon is not None,
            "logo_type": b.logo_type, "favicon_type": b.favicon_type, "has_font": b.font is not None}


def _image(path, media_type, code: str, label: Msg) -> Response:
    if path is None:
        raise ApiError(404, code, "{label} 설정되지 않았습니다.", params={"label": label})
    try:
        data = path.read_bytes()
    except OSError:
        raise ApiError(404, code, "{label} 파일을 읽을 수 없습니다.", params={"label": label})
    return Response(data, media_type=media_type, headers={
        "Cache-Control": "no-cache",            # 그림을 바꾸고 재기동하면 바로 보이게 (매번 바뀌었는지 묻는다)
        "X-Content-Type-Options": "nosniff",
        # SVG 를 주소로 바로 열어도 스크립트가 돌지 않게 — <img> · 파비콘으로 그릴 때는 원래 돌지 않는다
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
    })


@router.get("/branding/logo")
def branding_logo(request: Request):
    b = request.app.state.settings.branding
    return _image(b.logo, b.logo_type, "NO_LOGO", Msg("로고가"))


@router.get("/branding/favicon")
def branding_favicon(request: Request):
    b = request.app.state.settings.branding
    return _image(b.favicon, b.favicon_type, "NO_FAVICON", Msg("파비콘이"))


@router.get("/branding/font")
def branding_font(request: Request):
    """회사 이름 글자용 글꼴 — 화면이 FontFace 로 읽어 회사 이름에만 입힌다 (frontend/src/lib/branding.ts)"""
    b = request.app.state.settings.branding
    return _image(b.font, b.font_type, "NO_FONT", Msg("글꼴이"))
