"""API 오류 형식 (docs/design/05. API 명세.md §1-5)."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from . import i18n


class ApiError(Exception):
    """message 는 한국어 원문. 바뀌는 값은 {이름} 자리로 두고 params 로 넘긴다 — 원문이 번역의 열쇠다 (i18n.py)"""

    def __init__(self, status: int, code: str, message: str, extra: dict | None = None, params: dict | None = None):
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra or {}
        self.params = params

    @property
    def msg(self) -> i18n.Msg:
        """원문 + 자리 값 — 다른 문장 안에 넣을 때 (가져오기 실패 사유 등)"""
        return i18n.Msg(self.message, **(self.params or {}))


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status,
            content={"code": exc.code, "message": i18n.translate(exc.message, exc.params, i18n.locale_of(request)), **exc.extra},
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        # 입력값을 그대로 돌려주지 않는다 — 비밀번호가 섞일 수 있다 (NFR-09)
        fields = sorted({".".join(str(p) for p in e.get("loc", [])[1:]) for e in exc.errors()})
        return JSONResponse(
            status_code=400,
            content={"code": "INVALID_INPUT", "message": i18n.translate("입력값이 올바르지 않습니다.", None, i18n.locale_of(request)), "fields": fields},
        )
