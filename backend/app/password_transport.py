"""비밀번호 전송 봉투 — 브라우저가 비밀번호를 TLS 와 별도로 한 번 더 암호화해 보낸다 (FR-134, D-53).

TLS 를 푸는 곳(nginx 뒤 구간, 회사의 TLS 검사 장비)에서도 비밀번호가 평문으로 보이지 않게 한다.
암호 구현은 이 파일(서버)과 frontend/src/lib/passwordEnvelope.ts(브라우저) 두 곳에만 있다 —
검증필 암호모듈(KCMVP)로 바꿀 때 이 두 파일만 고친다.

| 단계 | 방식 |
|---|---|
| 키 교환 | ML-KEM-1024 (FIPS 203, NIST 보안 수준 5 — 2026-12-17 요청자 지시로 768 에서 올림). 서버 키 쌍은 기동할 때마다 새로 만들고 메모리에만 둔다 |
| 키 유도 | HKDF-SHA384 — salt = 일회용 challenge, info = 버전 + 용도 (CNSA 2.0 — HKDF 는 SHA-384, 2026-12-17) |
| 암호화 | AES-256-GCM — AAD = 버전 + 키 번호 + 용도 |

- challenge 는 한 번만 쓴다. 봉투를 가로채 다시 보내도(재전송) 받지 않는다.
- challenge 는 서버가 서명한 값이다 (난수 + 만료 + HMAC-SHA384 앞 16바이트). 내줄 때는 아무것도 기억하지 않고, 쓴 것만 만료까지 기억한다 —
  로그인 전 누구나 부를 수 있어도 기억할 표가 차지 않으므로 발급 횟수에 상한을 두지 않는다 (보안 점검 2차 F12).
- 용도(login · setup · change · reauth)를 키와 AAD 에 묶는다. 로그인 봉투를 비밀번호 변경에 쓰지 못한다.
- 평문 비밀번호 필드는 받지 않는다 — 봉투로만 받는다 (대비책으로 평문을 열어 두지 않는다).
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import secrets
import threading
import time
from collections import OrderedDict
from typing import Literal

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import mlkem
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pydantic import BaseModel

from .errors import ApiError
from .policy import PASSWORD_CHALLENGE_TTL_SECONDS, PASSWORD_CHALLENGE_USED_MAX

class _MlKem1024Suite:
    """3판 — ML-KEM-1024 → HKDF-SHA384 → AES-256-GCM (CNSA 2.0 알고리즘). 화면 짝: frontend/src/lib/passwordEnvelope.ts sealV3.
    지운 판 — 1판(ML-KEM-768 + HKDF-SHA256), 2판(ML-KEM-1024 + HKDF-SHA256). 둘 다 2026-12-17. 판 번호 · 라벨은 다시 쓰지 않는다.
    새 알고리즘도 이 꼴(alg · label · kem_ct_bytes · new_key · public_bytes · open)을 맞추면 SUITES 에 더할 수 있다"""

    alg = "ML-KEM-1024+HKDF-SHA384+AES-256-GCM"
    label = "wiki-pwenv-v3"
    kem_ct_bytes = 1568  # ML-KEM-1024 암호문 길이 (cryptography 로 캡슐화해 잰 값)

    @staticmethod
    def new_key():
        return mlkem.MLKEM1024PrivateKey.generate()

    @staticmethod
    def public_bytes(private) -> bytes:
        return private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)

    def open(self, private, salt: bytes, kem_ct: bytes, iv: bytes, ct: bytes, key_id: str, purpose: str) -> bytes:
        """InvalidTag · ValueError 를 그대로 올린다 (부른 쪽이 '읽을 수 없음' 으로 바꾼다)"""
        shared = private.decapsulate(kem_ct)
        key = HKDF(algorithm=hashes.SHA384(), length=32, salt=salt, info=f"{self.label}|{purpose}".encode()).derive(shared)
        return AESGCM(key).decrypt(iv, ct, f"{self.label}|{key_id}|{purpose}".encode())


# 판 번호 → 구현 (2026-12-09 요청자 지시 — 알고리즘 교체). 새 알고리즘은 판을 더하고 VERSION 을 올린다.
# 화면(passwordEnvelope.ts SUITES)도 같은 판을 함께 넣는다. 키를 내줄 때는 VERSION, 받을 때는 표에 있는 모든 판
SUITES: dict[int, _MlKem1024Suite] = {3: _MlKem1024Suite()}
VERSION = 3
ALG = SUITES[VERSION].alg

Purpose = Literal["login", "setup", "change", "reauth", "signup"]
# 봉투에 담는 필드. 로그인 · 최초 설정 · 회원가입 요청은 비밀번호뿐 아니라 사람이 입력한 개인정보(아이디 · 이름 · 소속 · 이메일 ·
# 사유 · 최초 등록 토큰)도 담는다 — HTTPS 가 없어도 이 값들이 평문으로 다니지 않게 (2026-12-16 요청자 지시)
FIELDS: dict[str, frozenset[str]] = {
    "login": frozenset({"login_id", "password"}),
    "setup": frozenset({"token", "login_id", "display_name", "password"}),
    "signup": frozenset({"login_id", "display_name", "department", "email", "reason"}),
    "change": frozenset({"current_password", "new_password"}),
    "reauth": frozenset({"password"}),  # 비밀값을 보기 전 본인 재확인 (FR-148-1)
}

_IV_BYTES = 12
_CT_MAX = 8192  # 회원가입 요청(사유 500자 등)이 들어가는 크기
# challenge 32바이트 = 난수 12 + 만료(기동 뒤 초, 4바이트) + HMAC-SHA384 앞 16바이트. 화면은 그대로 HKDF salt 로 쓴다
_NONCE_BYTES, _EXP_BYTES, _MAC_BYTES = 12, 4, 16


class Envelope(BaseModel):
    v: int
    key_id: str
    challenge: str
    kem_ct: str
    iv: str
    ct: str


def _b64d(s: str, *, exact: int | None = None, max_len: int | None = None) -> bytes:
    try:
        raw = base64.b64decode(s, validate=True)
    except (binascii.Error, ValueError):
        raise _invalid() from None
    if (exact is not None and len(raw) != exact) or (max_len is not None and len(raw) > max_len):
        raise _invalid()
    return raw


def _invalid() -> ApiError:
    return ApiError(400, "PASSWORD_ENVELOPE_INVALID", "비밀번호를 읽을 수 없습니다. 화면을 새로 고친 뒤 다시 시도하세요.")


def _expired() -> ApiError:
    # 화면은 이 코드를 받으면 새 키를 받아 한 번 더 보낸다 (서버 재기동 · challenge 만료)
    return ApiError(400, "PASSWORD_KEY_EXPIRED", "보안 키가 바뀌었습니다. 다시 시도하세요.")


class PasswordTransport:
    def __init__(self) -> None:
        self._private = {v: suite.new_key() for v, suite in SUITES.items()}  # 판마다 키 한 쌍 (기동마다 새로)
        self.key_id = secrets.token_hex(8)
        self._public_b64 = {v: base64.b64encode(SUITES[v].public_bytes(k)).decode() for v, k in self._private.items()}
        self._mac_key = secrets.token_bytes(32)  # challenge 서명 키 — 기동마다 새로, 메모리에만
        self._started = time.monotonic()
        # 쓴 challenge → (만료(monotonic), 용도). 쓴 순서대로. 재사용은 용도와 상관없이 이 표 하나로 본다(전과 같다)
        self._used: OrderedDict[bytes, tuple[float, str]] = OrderedDict()
        # 상한은 용도마다 센다 — 회원가입 · 비밀번호 변경 요청을 쏟아부어도 로그인은 503 이 되지 않는다 (보안 점검 F1)
        self._count: dict[str, int] = {p: 0 for p in FIELDS} | {"login_refused": 0}
        self._lock = threading.Lock()

    def _mac(self, body: bytes) -> bytes:
        return hmac.new(self._mac_key, body, hashlib.sha384).digest()[:_MAC_BYTES]

    def issue(self, client_versions: list[int] | None = None) -> dict:
        """공개 키 + 일회용 challenge. 서버는 아무것도 기억하지 않는다 — 서명으로 나중에 알아본다.
        client_versions — 화면이 만들 줄 아는 판들. 서버도 아는 판 중 가장 높은 판의 키를 준다 (배포 전에 열어 둔 화면도
        새로 고치지 않고 로그인할 수 있게). 없거나 겹치는 판이 없으면 지금 판(VERSION)"""
        common = [v for v in (client_versions or []) if v in SUITES]
        v = max(common) if common else VERSION
        expires = max(0, int(time.monotonic() - self._started + PASSWORD_CHALLENGE_TTL_SECONDS))  # 내림 — 1초 안쪽으로 짧아질 뿐
        body = secrets.token_bytes(_NONCE_BYTES) + min(expires, 2**32 - 1).to_bytes(_EXP_BYTES, "big")
        challenge = base64.b64encode(body + self._mac(body)).decode()
        return {"v": v, "alg": SUITES[v].alg, "key_id": self.key_id, "public_key": self._public_b64[v],
                "challenge": challenge, "expires_in": PASSWORD_CHALLENGE_TTL_SECONDS}

    def _check(self, raw: bytes) -> tuple[float, float]:
        """서명 · 만료를 본다. (만료, 지금) — 둘 다 monotonic. 틀리면 PASSWORD_KEY_EXPIRED"""
        body, mac = raw[:-_MAC_BYTES], raw[-_MAC_BYTES:]
        if not hmac.compare_digest(mac, self._mac(body)):
            raise _expired()  # 이 서버가 내준 것이 아니다 (다시 띄우기 전에 받은 것 포함)
        now = time.monotonic()
        expires = self._started + int.from_bytes(body[_NONCE_BYTES:], "big")
        if expires <= now:
            raise _expired()
        return expires, now

    def _take(self, raw: bytes, purpose: str) -> None:
        """서명 · 만료를 보고, 처음 쓰는 것이면 만료까지 기억한다. 아니면 PASSWORD_KEY_EXPIRED"""
        expires, now = self._check(raw)
        with self._lock:
            # 쓴 순서대로 쌓이므로 앞에서부터 지난 것을 버린다 (TTL 이 같아 늦어도 TTL 한 번 안에 비워진다)
            while self._used and next(iter(self._used.values()))[0] <= now:
                self._count[self._used.popitem(last=False)[1][1]] -= 1
            if raw in self._used:
                raise _expired()  # 이미 썼다 (재전송) — 다른 용도에 쓴 것도
            if self._count[purpose] >= PASSWORD_CHALLENGE_USED_MAX:
                # 다 찼을 때 오래된 것을 버리면 그 challenge 를 다시 쓸 수 있게 된다 — 받지 않는다 (재전송 방지를 지킨다)
                raise ApiError(503, "SERVER_BUSY", "로그인 요청이 몰려 있습니다. 잠시 후 다시 시도하세요.")  # auth_api.BUSY_MESSAGE 와 같은 문구 (번역 공유)
            self._used[raw] = (expires, purpose)
            self._count[purpose] += 1

    def open(self, env: Envelope, purpose: Purpose, *, consume: bool = True) -> dict[str, str]:
        """봉투를 열어 담긴 필드(FIELDS[purpose])를 돌려준다. 틀리면 400 (어디서 틀렸는지는 알려주지 않는다).
        consume=False — 쓴 표에 넣지 않고, 이미 쓴 것인지만 본다. 부르는 쪽이 성공한 뒤 consume() 으로 넣는다 (로그인)"""
        suite = SUITES.get(env.v)
        if suite is None:
            raise _invalid()
        if env.key_id != self.key_id:
            raise _expired()
        salt = _b64d(env.challenge, exact=_NONCE_BYTES + _EXP_BYTES + _MAC_BYTES)
        kem_ct = _b64d(env.kem_ct, exact=suite.kem_ct_bytes)
        iv = _b64d(env.iv, exact=_IV_BYTES)
        ct = _b64d(env.ct, max_len=_CT_MAX)
        if consume:
            self._take(salt, purpose)  # 맞든 틀리든 한 번 쓰면 끝
        else:
            self._check(salt)
            with self._lock:
                if salt in self._used:
                    raise _expired()  # 이미 썼다 (재전송)
        try:
            plain = suite.open(self._private[env.v], salt, kem_ct, iv, ct, self.key_id, purpose)
        except (ValueError, InvalidTag):
            raise _invalid() from None
        try:
            data = json.loads(plain.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise _invalid() from None
        if not isinstance(data, dict) or set(data) != FIELDS[purpose] or not all(isinstance(v, str) for v in data.values()):
            raise _invalid()
        # JSON 의 "\ud800" 같은 짝 없는 서로게이트는 파이썬 str 로는 열리지만 UTF-8 로 바꿀 수 없다.
        # 그대로 넘기면 해시(passwords._pepper)에서 예외가 나 실패 기록 없이 500 이 된다 (보안 점검 F2) — 여기서 거절한다
        if not all(_utf8_ok(v) for v in data.values()):
            raise _invalid()
        return data


    def refuse(self, env: Envelope) -> None:
        """거절한 로그인 봉투(틀림 · 상한 · 대기 · 혼잡)도 다시 쓰지 못하게 기억한다. 기억하지 않으면 맞는 비밀번호가 든 봉투가
        거절된 뒤 60초 안에 그대로 다시 보내 로그인할 수 있었다 (6차 F19). 표가 따로라 차도 로그인을 503 으로 만들지 않는다 —
        차면(쏟아붓는 중) 기억하지 않고 넘어간다 (보안 점검 F1 의 '표 채우기' 를 되살리지 않게)"""
        try:
            self._take(_b64d(env.challenge, exact=_NONCE_BYTES + _EXP_BYTES + _MAC_BYTES), "login_refused")
        except ApiError:
            pass  # 이미 썼거나 표가 찼다

    def consume(self, env: Envelope, purpose: Purpose) -> None:
        """open(consume=False) 로 연 봉투의 challenge 를 쓴 것으로 기록한다. 이미 썼으면(동시 재전송) PASSWORD_KEY_EXPIRED"""
        self._take(_b64d(env.challenge, exact=_NONCE_BYTES + _EXP_BYTES + _MAC_BYTES), purpose)


def _utf8_ok(s: str) -> bool:
    try:
        s.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def describe() -> str:
    """기동 로그 한 줄 — 무엇으로 도는지 (docs/design/07 §4)."""
    import importlib.metadata

    from cryptography.hazmat.backends.openssl.backend import backend

    return f"{ALG} · cryptography {importlib.metadata.version('cryptography')} ({backend.openssl_version_text()})"
