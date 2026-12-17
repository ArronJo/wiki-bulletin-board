"""FastAPI ↔ 동기화 서버 내부 요청 서명 (HMAC-SHA384, CNSA 2.0 — 2026-12-17 에 SHA-256 에서 올림). 짝: collab/server.mjs 의 sign · verifySig — 형식을 함께 바꾼다.

collab.key 원문을 보내지 않고, 요청마다 서명만 보낸다. 127.0.0.1 포트는 같은 PC 의 다른 계정이 먼저 잡을 수 있어,
원문을 보내면 한 번 받아 간 키로 내부 API 를 계속 부를 수 있었다 (보안 점검 4차 F3 · F4, 5차 F4 · F14).
서명은 그 요청 하나에만 맞고(방법 · 경로 · 본문), 시각이 SKEW_S 안이어야 하며, 같은 1회용 값은 두 번 받지 않는다.
모든 OS 에서 같다.

    머리글 x-collab-sig: v2.<유닉스 초>.<1회용 값 32자 hex>.<HMAC hex>
    서명할 글: <방법>\\n<경로?질의>\\n<초>\\n<1회용 값>\\n<본문 SHA-384 hex>
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time

SKEW_S = 60  # 서명 시각과 받은 시각의 차이 상한 (초). 두 프로세스는 같은 PC 라 시계가 같다
HEADER = "x-collab-sig"
_FORM = re.compile(r"v2\.(\d{1,12})\.([0-9a-f]{32})\.([0-9a-f]{96})")
_seen: dict[str, float] = {}  # 1회용 값 → 지울 시각. 넣은 순서 = 지울 시각 순서
_lock = threading.Lock()


def _base(method: str, path: str, ts: int, nonce: str, body: bytes) -> bytes:
    return f"{method.upper()}\n{path}\n{ts}\n{nonce}\n{hashlib.sha384(body).hexdigest()}".encode()


def sign(key: str, method: str, path: str, body: bytes = b"") -> str:
    ts, nonce = int(time.time()), secrets.token_hex(16)
    mac = hmac.new(key.encode(), _base(method, path, ts, nonce, body), hashlib.sha384).hexdigest()
    return f"v2.{ts}.{nonce}.{mac}"


def verify(key: str, header: str | None, method: str, path: str, body: bytes = b"") -> bool:
    m = _FORM.fullmatch(header or "")
    if not m or len(key) < 32:
        return False
    ts, nonce, mac = int(m[1]), m[2], m[3]
    now = time.time()
    if abs(now - ts) > SKEW_S:
        return False
    want = hmac.new(key.encode(), _base(method, path, ts, nonce, body), hashlib.sha384).hexdigest()
    if not hmac.compare_digest(want, mac):
        return False
    with _lock:
        for n in list(_seen):  # 지난 것을 지운다 (앞쪽부터 만료)
            if _seen[n] > now:
                break
            del _seen[n]
        if nonce in _seen:
            return False
        _seen[nonce] = now + 2 * SKEW_S
    return True
