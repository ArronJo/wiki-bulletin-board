"""키 생성 (backend/app/keygen.py) — 값의 형식과 `keys create` 의 규칙."""

import re
import sqlite3

import pytest
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import mldsa, rsa
from cryptography.hazmat.primitives.serialization import load_pem_private_key

from app import keygen, passwords


def test_value_formats():
    assert re.fullmatch(r"[0-9a-f]{64}", keygen.audit_hmac_key())
    assert re.fullmatch(r"[0-9a-f]{64}", keygen.secret_store_key())
    assert len(keygen.password_pepper()) == 32
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", keygen.collab_secret())
    assert keygen.audit_hmac_key() != keygen.audit_hmac_key()


@pytest.fixture
def where(tmp_path, monkeypatch):
    monkeypatch.delenv("WIKI_TLS_NAMES", raising=False)
    monkeypatch.setenv("WIKI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("WIKI_KEY_DIR", str(tmp_path / "vault"))
    return tmp_path


def test_default_out_is_scripts_keys():
    from app.config import SOURCE_ROOT

    assert keygen.default_out() == SOURCE_ROOT / "scripts" / "keys"


def test_create_all_then_skip(where, capsys):
    out = where / "out"
    assert keygen.create(list(keygen.KINDS), out) == 0
    assert re.fullmatch(r"[0-9a-f]{64}\n", (out / "audit-hmac.key").read_text())
    assert re.fullmatch(r"[0-9a-f]{64}\n", (out / "secret-store.key").read_text())
    assert passwords.read_keyring(out / "password-pepper.keys").current == 1
    assert len((out / "collab.key").read_text()) == 43
    cert = x509.load_pem_x509_certificate((out / "tls.crt").read_bytes())
    key = load_pem_private_key((out / "tls.key").read_bytes(), None)
    assert isinstance(key, rsa.RSAPrivateKey) and key.key_size == 2048
    assert cert.subject.rfc4514_string() == "CN=wiki"
    assert "localhost" in cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
    # 양자내성 쌍도 함께 만든다 (2026-12-07) — 이름표 · SAN 은 RSA 쌍과 같다
    pq_cert = x509.load_pem_x509_certificate((out / "tls-mldsa-87.crt").read_bytes())
    assert isinstance(load_pem_private_key((out / "tls-mldsa-87.key").read_bytes(), None), mldsa.MLDSA87PrivateKey)
    assert pq_cert.signature_algorithm_oid.dotted_string == "2.16.840.1.101.3.4.3.19"  # id-ml-dsa-87 (RFC 9881)
    assert pq_cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value == \
        cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    printed = capsys.readouterr().out
    assert f"서버가 쓰는 키 폴더: {(where / 'vault').resolve()}" in printed  # 옮길 곳과 바꾸는 법을 알려 준다
    assert "WIKI_KEY_DIR" in printed
    assert not (where / "vault").exists()  # 서버의 키 폴더에는 쓰지 않는다
    before = (out / "audit-hmac.key").read_text()
    assert keygen.create(list(keygen.KINDS), out) == 0  # 두 번째는 모두 건너뛴다
    assert capsys.readouterr().out.count("건너뜀") == 5
    assert (out / "audit-hmac.key").read_text() == before


def test_warns_when_server_already_has_db(where, capsys):
    db = where / "data" / "db" / "wiki.sqlite3"
    db.parent.mkdir(parents=True)
    sqlite3.connect(db).close()
    assert keygen.create(["audit"], where / "out") == 0
    assert "이미 DB 가 있다" in capsys.readouterr().out


def test_unknown_or_missing_kind(where, capsys):
    assert keygen.main(["keygen", "create", "nope"]) == 1
    assert "알 수 없는 종류: nope" in capsys.readouterr().err
    assert keygen.main(["keygen", "create"]) == 1
    assert "만들 종류를 정하세요" in capsys.readouterr().err


def test_tls_command_does_not_overwrite(tmp_path):
    cert, key = tmp_path / "c.crt", tmp_path / "c.key"
    assert keygen.main(["keygen", "tls", str(cert), str(key), "825", "DNS:localhost,IP:127.0.0.1"]) == 0
    first = key.read_bytes()
    assert keygen.main(["keygen", "tls", str(cert), str(key), "825", "DNS:localhost"]) == 1
    assert key.read_bytes() == first


def test_key_files_are_lf_bytes(where):
    """키 파일은 어느 OS 에서나 \\n 바이트 — Windows 에서 \\r\\n 이 섞이면 keys import 가 같은 키를 '다른 키' 로 본다 (2026-11-29)."""
    assert keygen.create(["audit", "pepper", "secret", "collab"], where / "out") == 0
    for p in (where / "out").iterdir():
        assert b"\r" not in p.read_bytes(), p


def test_write_secret_keeps_bytes(tmp_path):
    from app import key_backup

    data = b"a\nb\r\nc\n"
    key_backup.write_secret(tmp_path / "k", data)
    assert (tmp_path / "k").read_bytes() == data


def test_tls_self_signed_mldsa_key_is_private(tmp_path):
    """ML-DSA-87 인증서 — 키는 권한 600, 인증서는 자기 키로 서명돼 있다."""
    import os
    import stat

    cert, key = tmp_path / "c.crt", tmp_path / "c.key"
    keygen.tls_self_signed(cert, key, 825, ["DNS:localhost", "IP:127.0.0.1"], "mldsa87")
    c = x509.load_pem_x509_certificate(cert.read_bytes())
    c.verify_directly_issued_by(c)  # 자체 서명이 맞다 (서명이 틀리면 예외)
    if os.name == "posix":  # Windows 는 권한 비트를 쓰지 않는다
        assert stat.S_IMODE(key.stat().st_mode) == 0o600
    with pytest.raises(ValueError, match="인증서 방식"):
        keygen.tls_self_signed(tmp_path / "x.crt", tmp_path / "x.key", 825, ["DNS:localhost"], "dsa")
