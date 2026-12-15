"""지도 주소 찾기 — 구글 Geocoding API (지도 블록의 주소 자동 채우기).

- 접속 대상은 고정 호스트 하나(maps.googleapis.com:443)뿐이다 — 사용자가 주소를 고르지 않으므로 내부망 접속 걱정이 없다.
- 키는 서버에만 있다 (system_settings.google_maps_key, secret_store.py 로 암호화). 브라우저 · 응답 · 감사 로그에 키를 내보내지 않는다.
- HTTP 는 표준 http.client, 인증서 확인은 링크 미리보기와 같은 CA 설정(link_preview._context)을 쓴다 (새 패키지 없음).
- 응답 형식: https://developers.google.com/maps/documentation/geocoding/requests-geocoding
  (status · results[].formatted_address · ZERO_RESULTS · REQUEST_DENIED — 2026-11-21 문서에 있는 것 확인).
  실측 2026-11-21: 틀린 키로 부르면 {"status": "REQUEST_DENIED", "error_message": "The provided API key is invalid. ", "results": []}.
  올바른 키로 OK 응답을 받아 본 적은 없다 (**미검증**).
"""

from __future__ import annotations

import http.client
import json
import re
from urllib.parse import urlencode

from . import link_preview
from .i18n import MsgError

HOST = "maps.googleapis.com"
PATH = "/maps/api/geocode/json"
TIMEOUT = 5.0  # 초
MAX_BYTES = 256 * 1024

# 구글 API 키 모양 — 글자 종류 · 길이만 본다 (진짜인지는 구글이 판정한다)
KEY_RE = re.compile(r"^[A-Za-z0-9_-]{20,100}$")


class GeocodeError(MsgError):
    """찾지 못한 것(결과 없음)이 아니라 호출 자체가 실패한 것. 메시지는 화면에 보여도 되는 말만."""


def geocode(q: str, key: str) -> str | None:
    """장소 이름 · 주소 → 한국어 주소 한 줄. 결과가 없으면 None."""
    query = urlencode({"address": q, "language": "ko", "key": key})
    conn = http.client.HTTPSConnection(HOST, 443, timeout=TIMEOUT, context=link_preview._context())
    try:
        conn.request("GET", f"{PATH}?{query}", headers={"Accept": "application/json", "User-Agent": "wiki-bulletin-board"})
        res = conn.getresponse()
        body = res.read(MAX_BYTES + 1)
    except (OSError, http.client.HTTPException) as exc:
        raise GeocodeError("구글 지도 서버에 접속하지 못했습니다 ({error}).", error=type(exc).__name__) from None
    finally:
        conn.close()
    if len(body) > MAX_BYTES:
        raise GeocodeError("구글 지도 응답이 너무 큽니다.")
    try:
        data = json.loads(body)
    except ValueError:
        raise GeocodeError("구글 지도 응답을 읽지 못했습니다 (HTTP {status}).", status=res.status) from None
    status = data.get("status") if isinstance(data, dict) else None
    if status == "OK":
        results = data.get("results") or []
        addr = results[0].get("formatted_address") if results and isinstance(results[0], dict) else None
        return addr.strip()[:200] if isinstance(addr, str) and addr.strip() else None
    if status == "ZERO_RESULTS":
        return None
    # REQUEST_DENIED(키 오류 · API 미사용 설정) · OVER_QUERY_LIMIT · INVALID_REQUEST 등. error_message 에 키가 섞일 일은 없지만 내보내지 않는다
    raise GeocodeError("구글 지도가 거절했습니다 ({status}). 시스템 설정의 키와 Geocoding API 사용 설정을 확인하세요.",
                       status=status or "HTTP " + str(res.status))
