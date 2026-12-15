"""X-Forwarded-For 를 믿어도 되는지 — nginx 를 거친 요청인지 확인한다 (2026-12-07 보안 점검 F38).

nginx 는 모든 경로에서 X-Forwarded-For 를 실제 접속 주소로 덮어쓰고, 기동할 때마다 새로 만든 표(X-Wiki-Proxy)를 붙인다.
같은 PC 의 다른 프로그램이 Next.js(3310) · FastAPI(8300)에 바로 붙으면 X-Forwarded-For 를 마음대로 넣을 수 있어
감사 로그 · 세션의 IP 를 위조하고 남의 주소별 횟수 상한을 채울 수 있었다. 표가 맞을 때만 X-Forwarded-For 를 쓰고,
아니면 직접 붙은 주소(127.0.0.1)를 쓴다.

표 파일: board-ctl.sh(· Windows board_ctl_win.py)가 기동마다 만들고 WIKI_PROXY_TOKEN_FILE 로 알려 준다 (권한 600).
이 값이 없으면(시험 · 기동 스크립트 밖에서 직접 띄운 경우) 예전처럼 X-Forwarded-For 를 그대로 쓴다.
"""

from __future__ import annotations

import hmac
import os
from functools import lru_cache
from pathlib import Path

HEADER = "x-wiki-proxy"


@lru_cache(maxsize=1)
def _token() -> str | None:
    """None: 확인하지 않음(설정 없음). "": 설정은 있는데 읽지 못함 — 아무 표도 맞지 않는다."""
    path = os.environ.get("WIKI_PROXY_TOKEN_FILE")
    if not path:
        return None
    try:
        return Path(path).read_text().strip()
    except OSError:
        return ""


def trusted(token: str | None) -> bool:
    want = _token()
    if want is None:
        return True
    return bool(want) and token is not None and hmac.compare_digest(token.encode(), want.encode())


def forwarded_ip(xff: str | None, token: str | None) -> str | None:
    """믿을 수 있는 X-Forwarded-For 의 맨 뒤 주소. 믿을 수 없거나 없으면 None (부른 쪽이 직접 붙은 주소를 쓴다)."""
    if not xff or not trusted(token):
        return None
    return xff.split(",")[-1].strip()[:64] or None
