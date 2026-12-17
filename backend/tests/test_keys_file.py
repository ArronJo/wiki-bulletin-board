"""키 폴더 하나 (WIKI_KEY_DIR · conf/keys.env) — backend/app/config.py."""

from pathlib import Path

import pytest

from app import keygen
from app.config import ConfigError, load_settings


def _src(tmp_path: Path, text: str | None) -> Path:
    src = tmp_path / "src"
    (src / "conf").mkdir(parents=True)
    if text is not None:
        (src / "conf" / "keys.env").write_text(text, encoding="utf-8")
    return src


def test_default_is_home_config_and_all_keys_share_it(tmp_path):
    s = load_settings({"HOME": str(tmp_path / "home")}, source_root=_src(tmp_path, None))
    k = (tmp_path / "home" / ".config" / "wiki-bulletin-board").resolve()
    assert s.key_folder == k
    assert [p.name for p in (s.audit_key_path, s.pepper_key_path, s.secret_key_path, s.collab_key_path,
                             s.tls_cert_path, s.tls_key_path)] == \
        ["audit-hmac.key", "password-pepper.keys", "secret-store.key", "collab.key", "tls.crt", "tls.key"]
    assert all(p.parent == k for p in (s.audit_key_path, s.collab_key_path, s.tls_cert_path))
    assert s.keys_file is None


def test_keys_env_sets_folder(tmp_path):
    src = _src(tmp_path, f'# 주석\nWIKI_KEY_DIR="{tmp_path / "vault"}"\n')
    s = load_settings({"HOME": str(tmp_path)}, source_root=src)
    assert s.key_folder == (tmp_path / "vault").resolve()
    assert s.keys_file == src / "conf" / "keys.env"


def test_env_wins_over_file(tmp_path):
    src = _src(tmp_path, f"WIKI_KEY_DIR={tmp_path / 'file'}\n")
    s = load_settings({"HOME": str(tmp_path), "WIKI_KEY_DIR": str(tmp_path / "env")}, source_root=src)
    assert s.key_folder == (tmp_path / "env").resolve()


def test_empty_value_means_default(tmp_path):
    s = load_settings({"HOME": str(tmp_path)}, source_root=_src(tmp_path, "WIKI_KEY_DIR=\n"))
    assert s.key_folder == (tmp_path / ".config" / "wiki-bulletin-board").resolve()
    assert s.keys_file is None


@pytest.mark.parametrize("text, word", [
    ("WIKI_KEY_DIR=keys\n", "절대 경로"),
    ("WIKI_DATA_DIR=/tmp/x\n", "WIKI_KEY_DIR 하나"),
    ("WIKI_KEY_DIR=$HOME/k\n", "펼치기"),
    ('WIKI_KEY_DIR="/tmp/k\n', "따옴표"),
    ("WIKI_AUDIT_KEY_FILE=/tmp/a.key\n", "없어졌습니다"),
])
def test_bad_file_stops(tmp_path, text, word):
    with pytest.raises(ConfigError, match=word):
        load_settings({"HOME": str(tmp_path)}, source_root=_src(tmp_path, text))


@pytest.mark.parametrize("name", ["WIKI_AUDIT_KEY_FILE", "WIKI_PEPPER_KEY_FILE", "WIKI_SECRET_KEY_FILE",
                                  "WIKI_KEYS_FILE", "WIKI_TLS_CERT", "WIKI_TLS_KEY"])
def test_old_env_vars_stop_instead_of_being_ignored(tmp_path, name):
    with pytest.raises(ConfigError, match=f"{name} 는 없어졌습니다"):
        load_settings({"HOME": str(tmp_path), name: str(tmp_path / "x")}, source_root=_src(tmp_path, None))


def test_key_dir_inside_source_refused(tmp_path):
    src = _src(tmp_path, None)
    (src / "conf" / "keys.env").write_text(f"WIKI_KEY_DIR={src / 'k'}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="소스 폴더"):
        load_settings({"HOME": str(tmp_path)}, source_root=src)


def test_ensure_tls_moves_old_cert_from_data_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("WIKI_TLS_CERT_MODE", "both")  # 두 쌍을 함께 보는 시험
    monkeypatch.setenv("WIKI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("WIKI_KEY_DIR", str(tmp_path / "vault"))
    old = tmp_path / "data" / "tls"
    keygen.tls_self_signed(old / "wiki.crt", old / "wiki.key", 825, ["DNS:localhost"])
    before = (old / "wiki.crt").read_bytes()
    assert keygen.ensure_tls(825, ["DNS:localhost"]) == 0
    assert (tmp_path / "vault" / "tls.crt").read_bytes() == before  # 새로 만들지 않고 옮겼다
    assert not (old / "wiki.crt").exists()
    assert keygen.ensure_tls(825, ["DNS:localhost"]) == 0  # 이미 있으면 그대로
    assert (tmp_path / "vault" / "tls.crt").read_bytes() == before


def test_ensure_tls_creates_when_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("WIKI_TLS_CERT_MODE", "both")  # 두 쌍을 함께 보는 시험
    monkeypatch.setenv("WIKI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("WIKI_KEY_DIR", str(tmp_path / "vault"))
    assert keygen.ensure_tls(825, ["DNS:localhost", "IP:127.0.0.1"]) == 0
    assert (tmp_path / "vault" / "tls.crt").is_file() and (tmp_path / "vault" / "tls.key").is_file()
    assert (tmp_path / "vault" / "tls-mldsa-87.crt").is_file() and (tmp_path / "vault" / "tls-mldsa-87.key").is_file()


def test_ensure_tls_adds_mldsa_pair_to_existing_rsa(tmp_path, monkeypatch):
    """RSA 쌍만 있던 서버 (2026-12-07 이전) — RSA 는 그대로 두고 ML-DSA 쌍만 새로 만든다."""
    monkeypatch.setenv("WIKI_TLS_CERT_MODE", "both")  # 두 쌍을 함께 보는 시험
    monkeypatch.setenv("WIKI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("WIKI_KEY_DIR", str(tmp_path / "vault"))
    v = tmp_path / "vault"
    keygen.tls_self_signed(v / "tls.crt", v / "tls.key", 825, ["DNS:localhost"])
    before = (v / "tls.crt").read_bytes()
    assert keygen.ensure_tls(825, ["DNS:localhost"]) == 0
    assert (v / "tls.crt").read_bytes() == before
    assert (v / "tls-mldsa-87.crt").is_file() and (v / "tls-mldsa-87.key").is_file()


def test_ensure_tls_refuses_half_mldsa_pair(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("WIKI_TLS_CERT_MODE", "both")  # 두 쌍을 함께 보는 시험
    monkeypatch.setenv("WIKI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("WIKI_KEY_DIR", str(tmp_path / "vault"))
    v = tmp_path / "vault"
    v.mkdir()
    (v / "tls-mldsa-87.crt").write_text("x")
    assert keygen.ensure_tls(825, ["DNS:localhost"]) == 1
    assert "하나만 있습니다" in capsys.readouterr().err
    assert not (v / "tls.crt").exists()  # 멈출 때는 아무것도 만들지 않는다



@pytest.mark.parametrize("mode,rsa,pq", [("rsa", True, False), ("mldsa", False, True), ("both", True, True)])
def test_ensure_tls_follows_cert_mode(tmp_path, monkeypatch, mode, rsa, pq):
    """WIKI_TLS_CERT_MODE — 모드가 쓰는 쌍만 만든다."""
    monkeypatch.setenv("WIKI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("WIKI_KEY_DIR", str(tmp_path / "vault"))
    monkeypatch.setenv("WIKI_TLS_CERT_MODE", mode)
    assert keygen.ensure_tls(825, ["DNS:localhost"]) == 0
    assert (tmp_path / "vault" / "tls.crt").exists() is rsa
    assert (tmp_path / "vault" / "tls-mldsa-87.crt").exists() is pq


def test_tls_cert_mode_value_and_old_var(tmp_path):
    env = {"HOME": str(tmp_path), "WIKI_DATA_DIR": str(tmp_path / "d")}
    assert load_settings(env).tls_cert_mode == "both"  # 기본 (2026-12-16)
    for v in ("mldsa", "MLDSA", "ML-DSA", "ml_dsa"):  # 명시해도 같다
        assert load_settings({**env, "WIKI_TLS_CERT_MODE": v}).tls_cert_mode == "mldsa"
    with pytest.raises(ConfigError, match="mldsa · both · rsa"):
        load_settings({**env, "WIKI_TLS_CERT_MODE": "ecdsa"})
    with pytest.raises(ConfigError, match="WIKI_TLS_CERT_MODE=rsa"):  # 없앤 변수는 조용히 무시하지 않는다
        load_settings({**env, "WIKI_TLS_PQ": "0"})


def test_ensure_tls_makes_mldsa87_and_leaves_old_pairs(tmp_path, monkeypatch):
    """보안 수준 5 로 올림 (2026-12-17) — 옛 ML-DSA-65 쌍(tls-mldsa.* · tls-mldsa-65.*)은 쓰지도 지우지도 않고, ML-DSA-87 쌍을 새로 만든다"""
    from cryptography.hazmat.primitives.asymmetric import mldsa
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    monkeypatch.setenv("WIKI_TLS_CERT_MODE", "mldsa")
    monkeypatch.setenv("WIKI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("WIKI_KEY_DIR", str(tmp_path / "vault"))
    v = tmp_path / "vault"
    v.mkdir()
    for name in ("tls-mldsa.crt", "tls-mldsa.key", "tls-mldsa-65.crt", "tls-mldsa-65.key"):
        (v / name).write_text("old")
    assert keygen.ensure_tls(825, ["DNS:localhost"]) == 0
    assert isinstance(load_pem_private_key((v / "tls-mldsa-87.key").read_bytes(), None), mldsa.MLDSA87PrivateKey)
    assert all((v / n).read_text() == "old" for n in ("tls-mldsa.crt", "tls-mldsa.key", "tls-mldsa-65.crt", "tls-mldsa-65.key"))
