"""유출된 비밀번호 확인 — HIBP(Have I Been Pwned) Pwned Passwords 범위 조회 (2026-12-03 요청자 지시).

시스템 설정 `password_breach_check` 가 켜졌을 때만 쓴다 (기본 꺼짐). 원문: https://haveibeenpwned.com/API/v3 (2026-12-03 확인)

| 단계 | 하는 일 |
|---|---|
| 1 | 비밀번호의 SHA-1 (대문자 16진수 40자) — HIBP 가 정한 조회 형식. 비밀번호를 지키는 데 쓰는 해시가 아니다 |
| 2 | 앞 5자만 `GET https://api.pwnedpasswords.com/range/{앞 5자}` 로 보낸다. 비밀번호 · 나머지 35자는 보내지 않는다 |
| 3 | 응답 `뒷 35자:횟수` 줄 중 내 뒷 35자가 있고 횟수가 0 보다 크면 유출된 비밀번호 |

- `Add-Padding: true` — 응답을 800~1,000 줄로 채워 응답 크기로 어떤 앞 5자를 물었는지 짐작하지 못하게 한다. 채운 줄은 횟수 0.
- API 키 · 회원가입 없음, 요청 수 제한 없음 (원문). User-Agent 는 필수는 아니지만 원문이 권한다 — 개인 정보 없는 이름만 보낸다.
- 접속 실패 · 이상한 응답은 BreachCheckError — 조용히 통과시키지 않는다. 부르는 쪽(auth_api)이 처리한다.
"""

from __future__ import annotations

import hashlib
import http.client

from . import link_preview
from .policy import PASSWORD_BREACH_TIMEOUT_SECONDS

HOST = "api.pwnedpasswords.com"
PATH = "/range/"
MAX_BYTES = 256 * 1024  # 보통 800~1,000 줄 × 40자 안팎


class BreachCheckError(Exception):
    """HIBP 에 묻지 못했다 (접속 실패 · 응답 이상). 비밀번호는 담지 않는다."""


def _fetch(prefix: str) -> bytes:
    conn = http.client.HTTPSConnection(HOST, 443, timeout=PASSWORD_BREACH_TIMEOUT_SECONDS, context=link_preview._context())
    try:
        conn.request("GET", PATH + prefix, headers={"Add-Padding": "true", "User-Agent": "wiki-bulletin-board"})
        res = conn.getresponse()
        body = res.read(MAX_BYTES + 1)
        if res.status != 200:
            raise BreachCheckError(f"HTTP {res.status}")
    except (OSError, http.client.HTTPException) as exc:
        raise BreachCheckError(type(exc).__name__) from None
    finally:
        conn.close()
    if len(body) > MAX_BYTES:
        raise BreachCheckError("too large")
    return body


def is_breached(password: str) -> bool:
    digest = hashlib.sha1(password.encode("utf-8")).hexdigest().upper()  # HIBP 조회 형식 (보안 용도 아님)
    prefix, suffix = digest[:5], digest[5:]
    try:
        text = _fetch(prefix).decode("ascii")
    except UnicodeDecodeError:
        raise BreachCheckError("bad response") from None
    for line in text.splitlines():
        got, _, count = line.strip().partition(":")
        if got.upper() == suffix:
            try:
                return int(count) > 0  # 채운 줄은 0
            except ValueError:
                raise BreachCheckError("bad response") from None
    return False
