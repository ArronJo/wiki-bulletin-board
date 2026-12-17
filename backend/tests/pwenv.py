"""시험용 비밀번호 봉투 — 브라우저(frontend/src/lib/passwordEnvelope.ts)가 하는 일을 파이썬으로 (FR-134).

SealingClient 는 기존 시험이 평문으로 적은 비밀번호 요청을 봉투로 바꿔 보낸다.
평문이 거절되는지는 raw=True 로 보내 test_password_transport.py 에서 본다.
"""

from __future__ import annotations

import base64
import json as _json
import os

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import mlkem
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi.testclient import TestClient

PATHS = {"/api/auth/login": "login", "/api/setup": "setup", "/api/auth/password": "change",
         "/api/admin/google-maps-key/reveal": "reauth", "/api/signup": "signup"}
# 봉투에 넣는 필드 — 서버 password_transport.FIELDS 와 같다. 시험은 예전처럼 평문 필드로 적고, 이 클라이언트가 봉투로 옮긴다
FIELDS = {"login": ("login_id", "password"), "setup": ("token", "login_id", "display_name", "password"),
          "change": ("current_password", "new_password"), "reauth": ("password",),
          "signup": ("login_id", "display_name", "department", "email", "reason")}


def seal(client, purpose: str, fields: dict, *, key: dict | None = None, aad_purpose: str | None = None) -> dict:
    k = key or client.get("/api/auth/password-key").json()
    public = mlkem.MLKEM1024PublicKey.from_public_bytes(base64.b64decode(k["public_key"]))
    shared, kem_ct = public.encapsulate()
    salt = base64.b64decode(k["challenge"])
    aes = HKDF(algorithm=hashes.SHA384(), length=32, salt=salt, info=f"wiki-pwenv-v3|{purpose}".encode()).derive(shared)
    iv = os.urandom(12)
    aad = f"wiki-pwenv-v3|{k['key_id']}|{aad_purpose or purpose}".encode()
    ct = AESGCM(aes).encrypt(iv, _json.dumps(fields).encode(), aad)
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return {"v": 3, "key_id": k["key_id"], "challenge": k["challenge"], "kem_ct": b64(kem_ct), "iv": b64(iv), "ct": b64(ct)}


class SealingClient(TestClient):
    def post(self, url, *args, json=None, raw: bool = False, **kw):
        purpose = PATHS.get(str(url))
        if not raw and purpose and isinstance(json, dict) and "password_envelope" not in json:
            names = FIELDS[purpose]
            if all(n in json for n in names):
                rest = {k: v for k, v in json.items() if k not in names}
                json = rest | {"password_envelope": seal(self, purpose, {n: json[n] for n in names})}
        return super().post(url, *args, json=json, **kw)
