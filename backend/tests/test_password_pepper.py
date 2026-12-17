"""비밀번호 페퍼 (FR-135) — HMAC-SHA256(페퍼) → Argon2id, 버전 관리 · 옛 해시 전환."""

from __future__ import annotations

import re

import stat

import pytest
from argon2 import PasswordHasher as RawArgon2

from app import cli, passwords
from app.config import ConfigError, load_settings
from app.db import connect
from app.main import create_app
from tests.conftest import GOOD_PW, do_setup
from tests.pwenv import SealingClient as TestClient

ORIGIN = "http://testserver"


def _hash_of(settings, login_id="chief") -> str:
    conn = connect(settings.db_path)
    try:
        return conn.execute("SELECT password_hash FROM users WHERE login_id = ?", (login_id,)).fetchone()[0]
    finally:
        conn.close()


def _count(settings, action) -> int:
    conn = connect(settings.db_path)
    try:
        return conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = ?", (action,)).fetchone()[0]
    finally:
        conn.close()


def _cli_env(monkeypatch, settings):
    monkeypatch.setenv("WIKI_DATA_DIR", str(settings.data_dir))
    monkeypatch.setenv("WIKI_KEY_DIR", str(settings.key_folder))


def _login(client, password=GOOD_PW):
    client.cookies.clear()
    return client.post("/api/auth/login", json={"login_id": "chief", "password": password})


def test_hash_is_peppered_and_key_lives_outside_db(env):
    client, _, console, settings = env
    do_setup(client, console)
    h = _hash_of(settings)
    assert h.startswith("p384v1:$argon2id$")
    # DB 값만으로는 비밀번호를 맞혀 볼 수 없다 — 평문을 Argon2 에 넣으면 틀린다
    with pytest.raises(Exception):
        RawArgon2().verify(h.split(":", 1)[1], GOOD_PW)
    path = settings.pepper_key_path
    assert not path.is_relative_to(settings.data_dir)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert passwords.read_keyring(path).current == 1
    assert _login(client).status_code == 200
    assert _login(client, "Wrong123!").status_code == 401


def test_legacy_hash_is_rehashed_on_login(env):
    client, _, console, settings = env
    do_setup(client, console)
    conn = connect(settings.db_path)
    conn.execute("UPDATE users SET password_hash = ? WHERE login_id = 'chief'", (RawArgon2().hash(GOOD_PW),))
    conn.close()
    assert _login(client, "Wrong123!").status_code == 401  # 틀린 비밀번호로는 바꾸지 않는다
    assert passwords.version_of(_hash_of(settings)) == 0
    assert _login(client).status_code == 200
    assert _hash_of(settings).startswith("p384v1:")
    assert _count(settings, "auth.password_rehash") == 1
    assert _login(client).status_code == 200
    assert _count(settings, "auth.password_rehash") == 1  # 이미 현재 버전이면 다시 하지 않는다


def test_rotate_then_rehash_then_retire(env, monkeypatch, capsys):
    client, clock, console, settings = env
    do_setup(client, console)
    _cli_env(monkeypatch, settings)
    assert cli.main(["rotate-pepper"]) == 0
    assert passwords.read_keyring(settings.pepper_key_path).current == 2
    assert _count(settings, "auth.pepper_rotate") == 1
    # 아직 v1 을 쓰는 사용자가 있어 지우지 않는다
    assert cli.main(["retire-pepper", "1"]) == 3
    assert cli.main(["retire-pepper", "2"]) == 2  # 현재 버전은 못 지운다

    # 재기동하면 새 버전을 읽고, 로그인할 때 v1 → v2
    with TestClient(create_app(settings, clock=clock, console=console), headers={"Origin": ORIGIN}) as c2:
        assert _login(c2).status_code == 200
    assert _hash_of(settings).startswith("p384v2:")
    assert cli.main(["retire-pepper", "1"]) == 0
    assert sorted(passwords.read_keyring(settings.pepper_key_path).keys) == [2]
    capsys.readouterr()
    assert cli.main(["pepper-status"]) == 0
    assert "현재 버전 v2" in capsys.readouterr().out
    with TestClient(create_app(settings, clock=clock, console=console), headers={"Origin": ORIGIN}) as c3:
        assert _login(c3).status_code == 200


def test_startup_stops_without_key_or_version(env):
    client, clock, console, settings = env
    do_setup(client, console)
    path = settings.pepper_key_path
    saved = path.read_text()
    path.unlink()
    with pytest.raises(passwords.PepperKeyError, match="페퍼 키 파일이 없습니다"):
        with TestClient(create_app(settings, clock=clock, console=console)):
            pass
    assert not path.exists()  # 새 키를 만들어 덮지 않는다
    path.write_text(saved.replace("1 ", "7 ", 1))
    with pytest.raises(passwords.PepperKeyError, match=r"\[1\]"):
        with TestClient(create_app(settings, clock=clock, console=console)):
            pass


def test_cli_reset_uses_pepper(env, monkeypatch, capsys):
    client, _, console, settings = env
    do_setup(client, console)
    _cli_env(monkeypatch, settings)
    capsys.readouterr()
    assert cli.reset_password("chief") == 0
    temp = re.search(r"임시 비밀번호: (\S+)", capsys.readouterr().out).group(1)
    assert _hash_of(settings).startswith("p384v1:")
    assert _login(client, temp).status_code == 200


def test_pepper_key_lives_in_key_dir(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    s = load_settings(env={"WIKI_DATA_DIR": str(tmp_path / "data"), "WIKI_KEY_DIR": str(tmp_path / "k")}, source_root=src)
    assert s.pepper_key_path == (tmp_path / "k" / "password-pepper.keys").resolve()
    assert s.pepper_key_path != s.audit_key_path


def test_unknown_user_still_takes_a_hash(env):
    client, _, console, settings = env
    do_setup(client, console)
    client.cookies.clear()
    r = client.post("/api/auth/login", json={"login_id": "nobody", "password": GOOD_PW})
    assert r.status_code == 401


def test_keyring_rejects_bad_lines(tmp_path):
    p = tmp_path / "k"
    for bad in ("", "1 abcd\n", "0 " + "00" * 32 + "\n", ("1 " + "00" * 32 + "\n") * 2):
        p.write_text(bad)
        with pytest.raises(passwords.PepperKeyError):
            passwords.read_keyring(p)




def test_cli_runs_as_module(env):
    """`python -m app.cli pepper-status` 를 실제로 실행한다 (함수 직접 호출로는 안 잡히는 실행 순서 문제)."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    client, _, console, settings = env
    do_setup(client, console)
    r = subprocess.run(
        [sys.executable, "-m", "app.cli", "pepper-status"],
        cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True,
        env={**os.environ, "WIKI_DATA_DIR": str(settings.data_dir),
             "WIKI_KEY_DIR": str(settings.key_folder)},
    )
    assert r.returncode == 0, r.stderr
    assert "현재 버전 v1" in r.stdout


def test_old_sha256_pepper_hash_verifies_and_needs_rehash(tmp_path):
    """CNSA 2.0 (2026-12-17) — 옛 형식 pv<n>:(HMAC-SHA256 페퍼)는 확인되고, 다시 만들 대상이다. 새 해시는 p384v<n>:"""
    import hashlib
    import hmac

    ring = passwords.create_keyring(tmp_path / "pepper.keys")
    h = passwords.PepperedArgon2Hasher()
    h.load(ring)
    v = ring.current
    old = f"pv{v}:" + RawArgon2().hash(hmac.new(ring.keys[v], GOOD_PW.encode(), hashlib.sha256).digest())
    assert h.verify(old, GOOD_PW) and not h.verify(old, GOOD_PW + "x")
    assert h.needs_rehash(old) and passwords.version_of(old) == v
    new = h.hash(GOOD_PW)
    assert new.startswith(f"p384v{v}:") and h.verify(new, GOOD_PW) and not h.needs_rehash(new)
