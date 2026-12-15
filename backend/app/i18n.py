"""화면 언어 (다국어, 2026-11-30 요청자 지시).

- 언어는 쿠키 wiki_locale 하나로 정한다. 화면(Next.js)과 서버(FastAPI)가 같은 쿠키를 읽는다.
  쿠키가 없으면 브라우저 언어(Accept-Language), 그것도 맞는 게 없으면 한국어.
- 로그인한 사용자가 고른 언어는 users.locale 에 남기고, 로그인할 때 쿠키로 다시 내려 준다 (다른 기기에서도 같게).
- 서버 오류 메시지는 한국어 원문을 열쇠로 영어 문장을 찾는다 (i18n_en.py). 원문에 {이름} 자리가 있으면 ApiError 의 params 로 채운다.
  번역이 없으면 한국어 원문 그대로 — tests/test_i18n.py 가 모든 원문에 번역이 있는지 확인한다.
"""

from __future__ import annotations

from fastapi import Request, Response

from .i18n_en import EN

LOCALES = ("ko", "en")
DEFAULT_LOCALE = "ko"
COOKIE_NAME = "wiki_locale"
COOKIE_MAX_AGE = 400 * 24 * 3600  # 브라우저가 받아 주는 최대 (400일)


def from_accept_language(header: str | None) -> str | None:
    """'en-US,en;q=0.9,ko;q=0.8' → 지원하는 언어 중 가중치가 가장 큰 것"""
    best: tuple[float, str] | None = None
    for part in (header or "").split(","):
        tag, _, rest = part.strip().partition(";")
        lang = tag.strip().lower().split("-")[0]
        if lang not in LOCALES:
            continue
        q = 1.0
        if rest.strip().startswith("q="):
            try:
                q = float(rest.strip()[2:])
            except ValueError:
                q = 0.0
        if best is None or q > best[0]:
            best = (q, lang)
    return best[1] if best else None


def locale_of(request: Request) -> str:
    cookie = request.cookies.get(COOKIE_NAME)
    if cookie in LOCALES:
        return cookie
    return from_accept_language(request.headers.get("accept-language")) or DEFAULT_LOCALE


def set_cookie(request: Request, response: Response, locale: str) -> None:
    # 언어는 비밀이 아니고 화면(브라우저 JS)도 읽을 수 있어야 해서 HttpOnly 를 붙이지 않는다
    response.set_cookie(COOKIE_NAME, locale, max_age=COOKIE_MAX_AGE, samesite="lax", path="/",
                        secure=request.app.state.settings.cookie_secure)


MSG_TAG = "__msg__"
PARAM_TEXT_MAX = 200  # 글자 · 숫자가 아닌 자리 값을 글자로 바꿀 때의 상한


def _param(v):
    """자리 값은 문장 · 글자 · 숫자 · 참거짓 · 없음만 둔다. 그 밖(사전 · 목록 등)은 짧은 글자로 바꾼다 (보안 점검 2차 F2).

    가져오기 파일의 값(스페이스 이름 · 마크 종류)이 사전으로 들어와 그대로 저장되면, 읽을 때 문장으로 되살아나
    파일이 정한 글자가 서식 틀(str.format)이 됐다 — '{a:>2000000000}' 같은 폭 지정 하나로 수 GB 를 잡아 서버를 멈출 수 있었다."""
    if v is None or isinstance(v, (Msg, str, bool, int, float)):
        return v
    return str(v)[:PARAM_TEXT_MAX]


def _is_msg(v) -> bool:
    """저장된 값 중 문장으로 되살릴 것 — 표시가 붙었거나, 표시 전에 저장된 행이면 원문이 번역표에 있는 것(코드가 만든 문장)만"""
    if not isinstance(v, dict) or not isinstance(v.get("text"), str):
        return False
    return v.get(MSG_TAG) is True or v["text"] in EN


class Msg:
    """원문 + 자리 값을 묶어 둔 문장 — 나중에 고른 언어로 바꾼다.

    - 자리 값에 Msg 를 넣으면 안의 문장도 같은 언어로 바꾼다 (가져오기 실패 사유처럼 문장 안에 문장이 든 것).
    - str() 은 한국어 — 기록 · 명령행 출력 · 예전 열(data_jobs.message)은 지금처럼 한국어로 남는다.
    - to_json / from_json 으로 DB 에 남겼다가 읽을 때 언어를 고른다 (data_jobs.message_i18n · phase_i18n).
    """

    __slots__ = ("text", "params")

    def __init__(self, text: str, /, **params) -> None:
        self.text = text
        self.params = {k: _param(v) for k, v in params.items()}

    def render(self, locale: str) -> str:
        return translate(self.text, self.params, locale)

    def __str__(self) -> str:
        return self.render(DEFAULT_LOCALE)

    def __repr__(self) -> str:
        return f"Msg({self.text!r}, **{self.params!r})"

    def __eq__(self, other) -> bool:
        return isinstance(other, Msg) and (self.text, self.params) == (other.text, other.params)

    def to_json(self) -> dict:
        # 안의 문장에는 표시(MSG_TAG)를 붙인다 — 읽을 때 표시 붙은 사전만 문장으로 되살린다 (보안 점검 2차 F2)
        return {MSG_TAG: True, "text": self.text,
                "params": {k: v.to_json() if isinstance(v, Msg) else v for k, v in self.params.items()}}

    @classmethod
    def from_json(cls, d: dict) -> "Msg":
        params = {k: cls.from_json(v) if _is_msg(v) else v for k, v in (d.get("params") or {}).items()}
        return cls(d["text"], **params)


class MsgError(Exception):
    """사람에게 보여 줄 사유를 Msg 로 가진 예외. str() 은 한국어 (기록 · 명령행), 화면에는 e.msg 를 고른 언어로"""

    def __init__(self, text: str, /, **params) -> None:
        self.msg = Msg(text, **params)
        super().__init__(str(self.msg))


def _values(params: dict, locale: str) -> dict:
    return {k: v.render(locale) if isinstance(v, Msg) else v for k, v in params.items()}


def localized_location(loc: dict, locale: str) -> dict:
    """ip_geo.locate 결과의 이름표를 화면 언어로 — '이 PC' · '사내망' 같은 정해진 말만 바뀐다. 'KR · Seoul' 같은 장소는 그대로"""
    return {**loc, "label": translate(loc["label"], None, locale)} if loc.get("label") else loc


def translate(message: str, params: dict | None, locale: str) -> str:
    text = EN.get(message, message) if locale == "en" else message
    if params:
        try:
            return text.format(**_values(params, locale))
        except (KeyError, IndexError, ValueError):
            return message.format(**_values(params, DEFAULT_LOCALE))
    return text
