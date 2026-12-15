"""키 백업 파일 — 감사 로그 키 · 비밀번호 페퍼 키 · DB 비밀값 키를 암호를 걸어 파일 하나로 내보내고 들여온다.

    scripts/keys.sh export <백업파일>
    scripts/keys.sh import <백업파일> [--overwrite]

키는 데이터 · 소스 폴더 밖에 둔다 (config.py). 다른 PC 로 옮기거나 보관할 때 이 파일을 쓴다.

| 단계 | 방식 |
|---|---|
| 암호 → 키 | scrypt (n=2^17, r=8, p=1, 솔트 16바이트) — 암호를 맞혀 보는 데 시간 · 메모리가 들게 |
| 암호화 | AES-256-GCM (논스 12바이트). 머리말(형식 · scrypt 값)을 함께 묶어 고치면 열리지 않는다 |
| 구현 | cryptography (password_transport.py 와 같은 패키지). 암호 계산은 이 파일에만 있다 |

- 백업 암호는 비밀번호 규칙(passwords.check_password_rule)을 따른다. 화면 · 로그 어디에도 찍지 않는다.
- 파일은 소스 폴더 안에 만들지 않는다 — 소스를 통째로 복사 · 업로드할 때 함께 나가지 않게.
- 들여올 때 이미 다른 키가 있으면 덮어쓰지 않는다. 감사 로그 키가 바뀌면 그 DB 의 감사 로그 사슬을 확인할 수 없다.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
from datetime import datetime
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

_SCRYPT = {"n": 2 ** 17, "r": 8, "p": 1}
REQUIRED = ("audit-hmac.key", "password-pepper.keys")
OPTIONAL = ("secret-store.key",)  # 2026-11-23 이전 백업 파일에는 없다 (D-66)
NAMES = REQUIRED + OPTIONAL  # 파일 안에서 키를 부르는 이름


class KeyBackupError(Exception):
    """화면에 그대로 보여 줄 수 있는 한 줄 사유."""


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def _derive(passphrase: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return Scrypt(salt=salt, length=32, n=n, r=r, p=p).derive(passphrase.encode("utf-8"))


class ScryptAesGcm:
    """판 하나의 구현 — 암호 → scrypt → AES-256-GCM. 키 백업 · DB 백업(db_backup.py)이 같이 쓴다.
    새 알고리즘도 이 꼴(alg · params · key · seal · open · stream)을 맞추면 판 표에 더할 수 있다"""

    alg = "scrypt+AES-256-GCM"
    params = _SCRYPT  # 새로 만들 때 쓰는 값. 읽을 때는 파일 머리의 값을 쓴다 (check_params 로 범위 확인)

    @staticmethod
    def check_params(sc) -> bool:
        return (isinstance(sc, dict) and set(sc) == {"n", "r", "p"} and all(isinstance(v, int) for v in sc.values())
                and 2 ** 14 <= sc["n"] <= 2 ** 20 and 1 <= sc["r"] <= 32 and 1 <= sc["p"] <= 16)

    @staticmethod
    def key(passphrase: str, salt: bytes, sc: dict) -> bytes:
        return _derive(passphrase, salt, sc["n"], sc["r"], sc["p"])

    @staticmethod
    def seal(key: bytes, nonce: bytes, data: bytes, aad: bytes) -> bytes:
        return AESGCM(key).encrypt(nonce, data, aad)

    @staticmethod
    def open(key: bytes, nonce: bytes, ct: bytes, aad: bytes) -> bytes:
        return AESGCM(key).decrypt(nonce, ct, aad)

    @staticmethod
    def stream(key: bytes, nonce: bytes, decrypt: bool):
        """큰 파일을 조각으로 (DB 백업). 복호화는 끝에서 finalize_with_tag 로 인증 태그를 확인한다"""
        c = Cipher(algorithms.AES(key), modes.GCM(nonce))
        return c.decryptor() if decrypt else c.encryptor()


# 판(format) → 구현. 알고리즘을 바꿀 때 새 판을 더하고 FORMAT 을 올린다 (2026-12-09 요청자 지시).
# 쓰기는 언제나 FORMAT, 읽기는 표에 있는 모든 판 — 옛 백업 파일은 그대로 두고 계속 연다
FORMATS: dict[str, ScryptAesGcm] = {"wiki-keys/1": ScryptAesGcm()}
FORMAT = "wiki-keys/1"


def seal(keys: dict[str, bytes], passphrase: str, at: datetime) -> bytes:
    suite = FORMATS[FORMAT]
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    header = {"format": FORMAT, "alg": suite.alg, "scrypt": suite.params, "salt": _b64(salt), "nonce": _b64(nonce)}
    aad = json.dumps(header, sort_keys=True, separators=(",", ":")).encode()
    body = json.dumps({"exported_at": at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                       "keys": {k: _b64(v) for k, v in keys.items()}}).encode()
    ct = suite.seal(suite.key(passphrase, salt, suite.params), nonce, body, aad)
    return json.dumps({**header, "ciphertext": _b64(ct)}, indent=1).encode()


def open_(data: bytes, passphrase: str) -> tuple[dict[str, bytes], str]:
    """(키 이름 → 내용, 내보낸 시각). 암호가 틀리거나 파일이 고쳐졌으면 KeyBackupError."""
    try:
        doc = json.loads(data)
        suite = FORMATS.get(doc.get("format")) if isinstance(doc.get("format"), str) else None
        if suite is None or doc.get("alg") != suite.alg:
            raise KeyBackupError("키 백업 파일 형식이 아닙니다.")
        header = {k: doc[k] for k in ("format", "alg", "scrypt", "salt", "nonce")}
        sc = header["scrypt"]
        if not suite.check_params(sc):
            raise KeyBackupError("키 백업 파일 형식이 아닙니다.")
        aad = json.dumps(header, sort_keys=True, separators=(",", ":")).encode()
        key = suite.key(passphrase, base64.b64decode(header["salt"]), sc)
        body = json.loads(suite.open(key, base64.b64decode(header["nonce"]), base64.b64decode(doc["ciphertext"]), aad))
    except InvalidTag:
        raise KeyBackupError("암호가 틀렸거나 파일이 손상되었습니다.") from None
    except (ValueError, KeyError, TypeError) as exc:  # JSON · base64 · 키 누락
        if isinstance(exc, KeyBackupError):
            raise
        raise KeyBackupError("키 백업 파일 형식이 아닙니다.") from None
    keys = {k: base64.b64decode(v) for k, v in body["keys"].items() if k in NAMES}
    if not set(REQUIRED) <= set(keys):
        raise KeyBackupError("키 백업 파일에 키가 빠져 있습니다.")
    return keys, body.get("exported_at", "")


def write_secret(path: Path, data: bytes) -> None:
    """권한 0600 임시 파일에 쓰고 바꿔 넣는다 (중간에 끊겨도 반쯤 쓴 키가 남지 않게)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)  # O_BINARY: Windows 는 os.open 이 텍스트 모드라 \n 을 \r\n 으로 바꿔 쓴다 (2026-11-29 실측 — 들여올 때마다 \r 이 붙었다)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)
