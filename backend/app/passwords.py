"""비밀번호 규칙 판정과 해시.

- 규칙 판정은 이 파일의 check_password_rule() 한 곳뿐이다 (FR-63).
  비밀번호를 저장하는 모든 경로(최초 등록 · 본인 변경 · 관리자 초기화 · 비상 CLI)가 이것을 부른다.
  스키마(pydantic) 에 길이 제한을 따로 적지 않는다.
- 유출된 비밀번호 체크 (2026-12-03 요청자 지시, 시스템 설정 `password_breach_check`, 기본 꺼짐) — 켜져 있으면
  check_password_rule(..., breach_check=True) 가 HIBP 범위 조회(pwned_check.py)로 유출된 적 있는 값을 BREACHED 로 거절한다.
  규칙 위반이 있으면 외부에 묻지 않는다. 묻지 못하면 BreachCheckError — 조용히 통과시키지 않는다.
- 해시는 PasswordHasher 경계 뒤에 둔다 (docs/design/03. 아키텍처.md §4). 암호 계산은 이 파일에만 있다.

저장 방식 (FR-135, D-54):

| 단계 | 방식 |
|---|---|
| 1. 페퍼 | HMAC-SHA256(페퍼 키, 비밀번호) — 페퍼는 DB 밖 키 파일에만 있다 (DB 만 유출되면 대입 불가) |
| 2. 해시 | Argon2id(1 의 결과) — argon2-cffi 기본 설정, 사용자마다 다른 솔트 |
| 3. 저장 | `pv<버전>:` + Argon2 문자열. 버전으로 어떤 페퍼 키를 썼는지 안다 |

- 페퍼 키는 버전으로 관리한다. 유출되면 새 버전을 만들고(rotate), 로그인할 때 새 버전으로 다시 해시한다.
- 접두사가 없는 해시는 페퍼 도입 전 해시(버전 0)다. 로그인에 성공하면 그때 새 방식으로 바꾼다.
- 키 파일이 없거나 DB 가 쓰는 버전이 키 파일에 없으면 기동하지 않는다 (페퍼 없이 도는 상태를 허용하지 않는다).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import re
import secrets
import sqlite3
import string
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from argon2 import PasswordHasher as _Argon2
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from . import keygen
from .policy import PASSWORD_HASH_PARALLEL, PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH, TEMP_PASSWORD_LENGTH

log = logging.getLogger("wiki.passwords")

_SPECIAL = set(string.punctuation)


def utf8_encodable(password: str) -> bool:
    """UTF-8 로 바꿀 수 있나. JSON "\\ud800" 처럼 짝 없는 서로게이트가 든 str 은 바꿀 수 없다."""
    try:
        password.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def check_password_rule(password: str, *, breach_check: bool = False) -> list[str]:
    """규칙 위반 코드 목록. 빈 목록이면 통과 (docs/design/01 §7).

    breach_check — 유출된 적 있으면 BREACHED (시스템 설정 password_breach_check 가 켜졌을 때 사람이 고른 계정 비밀번호에만).
    HIBP 에 묻지 못하면 pwned_check.BreachCheckError.
    """
    violations: list[str] = []
    if not utf8_encodable(password):  # 짝 없는 서로게이트 — 해시 · 유출 조회에서 UTF-8 로 바꿀 수 없다 (보안 점검 F2)
        violations.append("ENCODING")
    if not (PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH):
        violations.append("LENGTH")
    if any(c.isspace() for c in password):
        violations.append("WHITESPACE")
    if not any("a" <= c <= "z" for c in password):
        violations.append("LOWER")
    if not any("A" <= c <= "Z" for c in password):
        violations.append("UPPER")
    if not any("0" <= c <= "9" for c in password):
        violations.append("DIGIT")
    if not any(c in _SPECIAL for c in password):
        violations.append("SPECIAL")
    if breach_check and not violations:  # 규칙에 안 맞으면 외부에 묻지 않는다
        from . import pwned_check
        if pwned_check.is_breached(password):
            violations.append("BREACHED")
    return violations


# 임시 비밀번호 — 헷갈리는 글자(0 O o 1 l I |)는 뺀다. 화면에서 보고 옮겨 적는 값이다
# 스프레드시트가 칸 맨 앞에 오면 수식으로 읽는 글자 — 임시 비밀번호는 이 글자로 시작하지 않는다 (CSV 로 내려받는다)
CSV_FORMULA_LEAD = "=+-@\t\r"
_TEMP_CLASSES = ("abcdefghijkmnpqrstuvwxyz", "ABCDEFGHJKLMNPQRSTUVWXYZ", "23456789", "!@#$%^&*-_=+?")


def generate_temp_password() -> str:
    """관리자 등록 · 초기화 · 비상 CLI 가 발급하는 임시 비밀번호 (FR-64).

    secrets(운영체제 난수)로 만든다. 네 종류를 한 글자씩 넣은 뒤 나머지를 채우고 섞는다.
    규칙을 만족하지 않으면 내보내지 않는다 — 판정은 check_password_rule() 한 곳이다.
    """
    rng = secrets.SystemRandom()
    chars = [secrets.choice(c) for c in _TEMP_CLASSES]
    pool = "".join(_TEMP_CLASSES)
    chars += [secrets.choice(pool) for _ in range(TEMP_PASSWORD_LENGTH - len(chars))]
    rng.shuffle(chars)
    while chars[0] in CSV_FORMULA_LEAD:  # 엑셀이 수식으로 읽지 않게 (보안 점검 2차 F11) — 글자 · 숫자가 있어 곧 끝난다
        rng.shuffle(chars)
    pw = "".join(chars)
    if check_password_rule(pw):
        raise RuntimeError("임시 비밀번호가 비밀번호 규칙을 만족하지 않습니다 (TEMP_PASSWORD_LENGTH 확인)")
    return pw


# ---------------------------------------------------------------- 페퍼 키 파일

PEPPER_ALG = "hmac-sha384"  # CNSA 2.0 (2026-12-17). 옛 hmac-sha256 해시(pv<n>:)는 로그인 성공 때 다시 만든다 (needs_rehash)
_PEPPER_BYTES = keygen.KEY_BYTES
LEGACY_VERSION = 0  # 접두사 없는 해시 — 페퍼 도입 전
# 저장 형식: p384v<키 버전>:<argon2 해시> (HMAC-SHA384 페퍼). 옛 형식 pv<키 버전>: 는 HMAC-SHA256 페퍼
_PREFIX_RE = re.compile(r"^p(384)?v([1-9][0-9]{0,8}):(.+)$", re.S)
_PEPPER_DIGEST = {"384": hashlib.sha384, None: hashlib.sha256}


class PepperKeyError(RuntimeError):
    """페퍼 키 파일 · DB 상태가 맞지 않아 진행할 수 없을 때."""


@dataclass(frozen=True)
class PepperKeyring:
    """버전 → 키. 가장 큰 버전이 현재 버전이다 (새 해시는 그것으로 만든다)."""
    path: Path
    keys: dict[int, bytes]

    @property
    def current(self) -> int:
        return max(self.keys)


def read_keyring(path: Path) -> PepperKeyring:
    """한 줄에 `<버전> <키 64자리 16진수>`. `#` 줄은 주석."""
    return PepperKeyring(path, parse_keyring_text(path.read_text(encoding="utf-8"), path))


def parse_keyring_text(text: str, path: Path | str = "(키 백업 파일)") -> dict[int, bytes]:
    """키 파일 내용 → 버전별 키. 형식이 틀리면 PepperKeyError (키 백업을 들여올 때도 쓴다)."""
    keys: dict[int, bytes] = {}
    for n, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        try:
            ver, key = int(parts[0]), bytes.fromhex(parts[1])
        except (ValueError, IndexError):
            raise PepperKeyError(f"페퍼 키 파일 {n} 번째 줄 형식이 맞지 않습니다: {path}") from None
        if len(parts) != 2 or ver < 1 or len(key) != _PEPPER_BYTES or ver in keys:
            raise PepperKeyError(f"페퍼 키 파일 {n} 번째 줄 형식이 맞지 않습니다: {path}")
        keys[ver] = key
    if not keys:
        raise PepperKeyError(f"페퍼 키 파일에 키가 없습니다: {path}")
    return keys


def _write_keyring(path: Path, keys: dict[int, bytes]) -> None:
    """임시 파일(600)에 다 쓴 뒤 제자리로 옮긴다 — 쓰다 멈춰도 반쪽 파일이 남지 않게."""
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    tmp = path.with_name(path.name + ".new")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:  # newline: 어느 OS 에서나 \n 으로 — 키 파일 바이트가 OS 마다 다르면 keys import 가 "다른 키" 로 본다
        f.write("# 비밀번호 페퍼 키 (FR-135). 지우거나 고치면 해당 버전 사용자가 로그인하지 못한다. 따로 보관할 것\n")
        for ver in sorted(keys):
            f.write(f"{ver} {keys[ver].hex()}\n")
    os.replace(tmp, path)


def create_keyring(path: Path) -> PepperKeyring:
    _write_keyring(path, {1: keygen.password_pepper()})
    return read_keyring(path)


def rotate_keyring(path: Path) -> tuple[int, int]:
    """새 버전을 붙인다. (옛 현재 버전, 새 현재 버전)."""
    ring = read_keyring(path)
    keys = dict(ring.keys)
    new = ring.current + 1
    keys[new] = keygen.password_pepper()
    _write_keyring(path, keys)
    return ring.current, new


def retire_key(path: Path, version: int) -> None:
    """옛 버전 키를 지운다. 현재 버전은 지우지 못한다 (쓰는 해시가 남았는지는 부르는 쪽이 확인)."""
    ring = read_keyring(path)
    if version not in ring.keys:
        raise PepperKeyError(f"페퍼 키 파일에 버전 {version} 이 없습니다")
    if version == ring.current:
        raise PepperKeyError(f"버전 {version} 은 현재 버전이라 지울 수 없습니다. 먼저 rotate-pepper 를 하세요")
    keys = {v: k for v, k in ring.keys.items() if v != version}
    _write_keyring(path, keys)


# ---------------------------------------------------------------- 해시

def version_of(stored_hash: str) -> int:
    m = _PREFIX_RE.match(stored_hash)
    return int(m.group(2)) if m else LEGACY_VERSION


class PasswordHasher(Protocol):
    name: str

    def hash(self, password: str) -> str: ...
    def verify(self, stored_hash: str, password: str) -> bool: ...
    def needs_rehash(self, stored_hash: str) -> bool: ...
    def dummy_verify(self, password: str) -> None: ...


# UTF-8 로 바꿀 수 없는 비밀번호 대신 계산에 쓰는 값 — 시간만 맞추고 결과는 언제나 틀림으로 본다
_UNENCODABLE_STANDIN = "unencodable-password-standin"

# 동시에 도는 Argon2 수 — 로그인 요청을 한꺼번에 많이 보내 메모리 · CPU 를 채우지 못하게. 넘는 요청은 줄을 선다
_argon2_slots = threading.BoundedSemaphore(PASSWORD_HASH_PARALLEL)


class PepperedArgon2Hasher:
    name = "argon2id (argon2-cffi) + hmac-sha384 pepper"

    def __init__(self) -> None:
        self._ph = _Argon2()
        self._ring: PepperKeyring | None = None
        self._dummy: str | None = None

    def load(self, ring: PepperKeyring) -> None:
        self._ring = ring
        self._dummy = None

    @property
    def ring(self) -> PepperKeyring:
        if self._ring is None:  # 페퍼 없이 해시하는 길을 열어 두지 않는다
            raise PepperKeyError("페퍼 키를 불러오지 않았습니다 (passwords.prepare 를 먼저 부른다)")
        return self._ring

    @staticmethod
    def _pepper(key: bytes, password: str, alg: str | None = "384") -> bytes:
        return hmac.new(key, password.encode("utf-8"), _PEPPER_DIGEST[alg]).digest()

    def hash(self, password: str) -> str:
        if not utf8_encodable(password):  # 부르는 쪽이 check_password_rule 로 먼저 거른다. 여기까지 오면 코드 오류
            raise ValueError("UTF-8 로 바꿀 수 없는 비밀번호는 해시하지 않습니다")
        ring = self.ring
        v = ring.current
        with _argon2_slots:
            return f"p384v{v}:" + self._ph.hash(self._pepper(ring.keys[v], password))

    def _argon2_verify(self, encoded: str, secret: str | bytes) -> bool:
        try:
            with _argon2_slots:
                return self._ph.verify(encoded, secret)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False

    def verify(self, stored_hash: str, password: str) -> bool:
        # UTF-8 로 바꿀 수 없는 값(짝 없는 서로게이트)은 틀린 비밀번호로 본다 (보안 점검 F2).
        # 예외를 내지 않고, 대신 값으로 같은 계산을 한 번 해 응답 시간으로 구분하지 못하게 한다
        bad = not utf8_encodable(password)
        if bad:
            password = _UNENCODABLE_STANDIN
        ok = self._verify(stored_hash, password)
        return ok and not bad

    def _verify(self, stored_hash: str, password: str) -> bool:
        ring = self.ring
        m = _PREFIX_RE.match(stored_hash)
        if m is None:  # 페퍼 도입 전 해시 — 로그인 성공 뒤 needs_rehash 로 옮긴다
            return self._argon2_verify(stored_hash, password)
        key = ring.keys.get(int(m.group(2)))
        if key is None:
            log.error("페퍼 키 버전 %s 이 키 파일에 없습니다 — 이 해시는 확인할 수 없습니다", m.group(2))
            self.dummy_verify(password)
            return False
        return self._argon2_verify(m.group(3), self._pepper(key, password, m.group(1)))

    def needs_rehash(self, stored_hash: str) -> bool:
        m = _PREFIX_RE.match(stored_hash)
        if m is None or m.group(1) != "384" or int(m.group(2)) != self.ring.current:
            return True  # 페퍼 전 · 옛 페퍼 방식(HMAC-SHA256) · 옛 키 버전
        try:
            return self._ph.check_needs_rehash(m.group(3))
        except InvalidHashError:
            return True

    def dummy_verify(self, password: str) -> None:
        """없는 아이디로 로그인할 때도 같은 시간이 걸리게 한다."""
        if self._dummy is None:
            self._dummy = self.hash("timing-equalizer-not-a-password")
        self.verify(self._dummy, password)


hasher = PepperedArgon2Hasher()


def usage(conn: sqlite3.Connection) -> dict[int, int]:
    """버전 → 그 버전 해시를 가진 사용자 수 (삭제된 사용자 포함 — 되살릴 수 있다)."""
    counts: dict[int, int] = {}
    for (h,) in conn.execute("SELECT password_hash FROM users"):
        v = version_of(h)
        counts[v] = counts.get(v, 0) + 1
    return counts


def prepare(settings, conn: sqlite3.Connection) -> str:
    """기동할 때 부른다. 키 파일을 불러오고(없으면 처음 만들고) DB 와 맞는지 본다. 로그에 찍을 한 줄을 돌려준다.

    - 키 파일이 없는데 DB 에 페퍼 해시가 있으면 멈춘다 (키를 잃었거나 지워졌다)
    - DB 가 쓰는 버전이 키 파일에 없으면 멈춘다 (다른 키 파일이거나 버전을 잘못 지웠다)
    """
    path: Path = settings.pepper_key_path
    counts = usage(conn)
    created = not path.exists()
    if created:
        if any(v != LEGACY_VERSION for v in counts):
            raise PepperKeyError(f"페퍼 키 파일이 없습니다: {path}. 보관해 둔 키를 되살리세요 (docs/design/08. 실행.md §6-5)")
        ring = create_keyring(path)
    else:
        ring = read_keyring(path)
    missing = sorted(v for v in counts if v != LEGACY_VERSION and v not in ring.keys)
    if missing:
        raise PepperKeyError(f"DB 가 쓰는 페퍼 버전 {missing} 이 키 파일에 없습니다: {path}")
    hasher.load(ring)
    used = " · ".join(f"v{v} {n}명" for v, n in sorted(counts.items())) or "사용자 없음"
    return (f"argon2id + {PEPPER_ALG} pepper · 현재 v{ring.current} · key {path}"
            f"{' (새로 만듦)' if created else ''} · 해시 {used}")
