"""키 백업 파일 (key_backup.py · cli keys-export / keys-import)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app import cli, key_backup
from app.db import connect
from tests.conftest import do_setup

PW = "Backup!234pw"


def _answers(*values):
    it = iter(values)
    return lambda _p: next(it)


@pytest.fixture
def keys_env(env, monkeypatch, tmp_path):
    client, _, console, settings = env
    do_setup(client, console)  # 페퍼 키 · 감사 키가 생기고 DB 에 감사 로그가 쌓인다
    monkeypatch.setenv("WIKI_DATA_DIR", str(settings.data_dir))
    monkeypatch.setenv("WIKI_KEY_DIR", str(settings.key_folder))
    return settings, tmp_path / "usb"


def test_roundtrip_and_audit(keys_env):
    settings, usb = keys_env
    usb.mkdir()
    f = usb / "wiki-keys.json"
    assert cli.keys_export(f, _answers(PW, PW)) == 0
    assert (f.stat().st_mode & 0o777) == 0o600
    raw = f.read_bytes()
    for p in (settings.audit_key_path, settings.pepper_key_path):
        assert p.read_bytes().strip()[:16] not in raw  # 키가 평문으로 들어 있지 않다
    keys, _ = key_backup.open_(raw, PW)
    assert keys["audit-hmac.key"] == settings.audit_key_path.read_bytes()
    conn = connect(settings.db_path)
    assert conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action='keys.export'").fetchone()[0] == 1
    conn.close()

    # 새 PC — 키가 없는 상태에서 들여온다
    saved = {p: p.read_bytes() for p in (settings.audit_key_path, settings.pepper_key_path)}
    for p in saved:
        p.unlink()
    assert cli.keys_import(f, False, _answers(PW)) == 0
    for p, b in saved.items():
        assert p.read_bytes() == b and (p.stat().st_mode & 0o777) == 0o600


def test_wrong_passphrase_tamper_and_rules(keys_env):
    settings, usb = keys_env
    usb.mkdir()
    f = usb / "k.json"
    assert cli.keys_export(f, _answers("weak", "weak")) == 4  # 비밀번호 규칙
    assert cli.keys_export(f, _answers(PW, PW + "x")) == 3
    repo = Path(cli.__file__).resolve().parents[2]  # cli 가 보는 소스 폴더
    assert cli.keys_export(repo / "k.json", _answers(PW, PW)) == 2  # 소스 폴더 안 금지
    assert not (repo / "k.json").exists()
    assert cli.keys_export(settings.data_dir / "k.json", _answers(PW, PW)) == 2
    assert cli.keys_export(f, _answers(PW, PW)) == 0
    assert cli.keys_export(f, _answers(PW, PW)) == 2  # 덮어쓰지 않는다
    assert cli.keys_import(f, False, _answers("Wrong!234pw")) == 3
    doc = json.loads(f.read_text())
    doc["scrypt"]["r"] = 9  # 머리말을 고치면 열리지 않는다
    bad = usb / "bad.json"
    bad.write_text(json.dumps(doc))
    assert cli.keys_import(bad, False, _answers(PW)) == 3


def test_import_does_not_overwrite_different_keys(keys_env):
    settings, usb = keys_env
    usb.mkdir()
    f = usb / "k.json"
    assert cli.keys_export(f, _answers(PW, PW)) == 0
    original = settings.pepper_key_path.read_bytes()
    settings.pepper_key_path.write_text("1 " + "ab" * 32 + "\n")  # 다른 키가 이미 있다
    assert cli.keys_import(f, False, _answers(PW)) == 4
    assert cli.keys_import(f, True, _answers(PW)) == 0
    assert settings.pepper_key_path.read_bytes() == original
    assert list(Path(settings.pepper_key_path.parent).glob("password-pepper.keys.bak-*"))  # 옛 키를 남긴다


def test_format_swap_keeps_old_key_backup_readable(monkeypatch):
    """알고리즘 교체 — 새 판을 더하고 FORMAT 을 올려도 옛 키 백업 파일이 열린다 (2026-12-09)"""
    from datetime import datetime, timezone

    class TestSuite(key_backup.ScryptAesGcm):  # 시험용 2판
        alg = "test-scrypt+AES-256-GCM"
        params = {"n": 2 ** 14, "r": 8, "p": 1}

    keys = {"audit-hmac.key": b"a" * 64, "password-pepper.keys": b"p" * 64}
    at = datetime(2026, 12, 9, tzinfo=timezone.utc)
    old = key_backup.seal(keys, PW, at)
    monkeypatch.setitem(key_backup.FORMATS, "wiki-keys/2", TestSuite())
    monkeypatch.setattr(key_backup, "FORMAT", "wiki-keys/2")
    new = key_backup.seal(keys, PW, at)
    assert json.loads(new)["format"] == "wiki-keys/2" and json.loads(new)["alg"] == "test-scrypt+AES-256-GCM"
    assert key_backup.open_(old, PW)[0] == keys and key_backup.open_(new, PW)[0] == keys
    monkeypatch.delitem(key_backup.FORMATS, "wiki-keys/1")
    with pytest.raises(key_backup.KeyBackupError, match="형식"):
        key_backup.open_(old, PW)
