"""DB 비밀값 암호화 (FR-148-2, D-66)."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app import cli, key_backup, map_geocode, secret_store
from app.db import connect
from app.secret_store import PREFIX, SecretBox, SecretStoreError
from tests.conftest import GOOD_PW
from tests.helpers import setup_with_member

KEY = "AIzaSyTESTkey0000000000000000000000wxyz"
URL = "/api/admin/google-maps-key"
AT = datetime(2026, 11, 23, tzinfo=timezone.utc)


def _stored(settings):
    conn = connect(settings.db_path)
    row = conn.execute("SELECT value FROM system_settings WHERE key = 'google_maps_key'").fetchone()
    conn.close()
    return row[0] if row else None


def _file_bytes(settings) -> bytes:
    p = settings.db_path
    return b"".join(x.read_bytes() for x in (p, p.with_name(p.name + "-wal")) if x.exists())


def test_saved_encrypted_and_still_usable(env, monkeypatch):
    client, _, settings = setup_with_member(env)
    r = client.put(URL, json={"value": KEY})
    assert r.json()["hint"] == "…wxyz"
    stored = _stored(settings)
    assert stored.startswith(PREFIX) and KEY not in stored
    assert client.post(f"{URL}/reveal", json={"password": GOOD_PW}).json() == {"value": KEY}
    seen = []
    monkeypatch.setattr(map_geocode, "geocode", lambda q, k: seen.append(k) or "주소")
    client.put("/api/admin/settings/map_geocode", json={"value": "on"})
    assert client.get("/api/map/geocode", params={"q": "서울시청"}).status_code == 200 and seen == [KEY]
    assert (settings.secret_key_path.stat().st_mode & 0o777) == 0o600


def test_each_seal_differs_and_tamper_fails():
    box = SecretBox(b"k" * 32)
    a, b = box.protect("google_maps_key", KEY), box.protect("google_maps_key", KEY)
    assert a != b and box.open("google_maps_key", a) == KEY
    with pytest.raises(SecretStoreError):
        box.open("other_setting", a)  # 다른 칸에 옮겨 붙이면 열리지 않는다
    with pytest.raises(SecretStoreError):
        SecretBox(b"x" * 32).open("google_maps_key", a)
    with pytest.raises(SecretStoreError):
        box.open("google_maps_key", a[:-6] + "AAAA==")
    with pytest.raises(SecretStoreError):
        box.open("google_maps_key", KEY)  # 평문을 암호문처럼 받지 않는다


def test_plaintext_is_migrated_and_removed_from_file(env):
    client, _, settings = setup_with_member(env)
    conn = connect(settings.db_path)
    conn.execute("INSERT INTO system_settings (key, value, updated_at, updated_by) VALUES ('google_maps_key', ?, '2026-11-21T00:00:00Z', 1)", (KEY,))
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
    assert KEY.encode() in _file_bytes(settings)
    box, status = secret_store.prepare(settings, conn, AT)
    assert "이번에 바꿈 1건" in status
    n = conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'system.secret_encrypt'").fetchone()[0]
    detail = conn.execute("SELECT detail_json FROM audit_logs WHERE action = 'system.secret_encrypt'").fetchone()[0]
    conn.close()
    assert n == 1 and KEY not in detail
    assert box.open("google_maps_key", _stored(settings)) == KEY
    assert KEY.encode() not in _file_bytes(settings)  # DB 파일 · WAL 어디에도 평문이 없다


def test_refuses_when_key_missing_or_wrong(env):
    client, _, settings = setup_with_member(env)
    client.put(URL, json={"value": KEY})
    conn = connect(settings.db_path)
    original = settings.secret_key_path.read_bytes()
    settings.secret_key_path.unlink()
    with pytest.raises(SecretStoreError):
        secret_store.prepare(settings, conn, AT)
    assert not settings.secret_key_path.exists()  # 없다고 새 키를 만들지 않는다
    settings.secret_key_path.write_text("ab" * 32 + "\n")
    with pytest.raises(SecretStoreError):
        secret_store.prepare(settings, conn, AT)
    settings.secret_key_path.write_bytes(original)
    assert secret_store.prepare(settings, conn, AT)[0].open("google_maps_key", _stored(settings)) == KEY
    conn.close()


def test_key_backup_includes_secret_key_and_old_backup_still_opens(env, monkeypatch, tmp_path):
    client, _, _console, settings = env[0], env[1], env[2], env[3]
    from tests.conftest import do_setup
    do_setup(client, _console)
    monkeypatch.setenv("WIKI_DATA_DIR", str(settings.data_dir))
    monkeypatch.setenv("WIKI_KEY_DIR", str(settings.key_folder))
    PW = "Backup!234pw"
    answers = lambda *v: (lambda it: (lambda _p: next(it)))(iter(v))  # noqa: E731
    f = tmp_path / "k.json"
    assert cli.keys_export(f, answers(PW, PW)) == 0
    keys, _ = key_backup.open_(f.read_bytes(), PW)
    assert keys["secret-store.key"] == settings.secret_key_path.read_bytes()
    original = settings.secret_key_path.read_bytes()
    settings.secret_key_path.unlink()
    assert cli.keys_import(f, False, answers(PW)) == 0
    assert settings.secret_key_path.read_bytes() == original
    old = tmp_path / "old.json"  # 이 기능 이전의 백업 (키 두 개)
    old.write_bytes(key_backup.seal({k: v for k, v in keys.items() if k != "secret-store.key"}, PW, AT))
    assert set(key_backup.open_(old.read_bytes(), PW)[0]) == set(key_backup.REQUIRED)
    assert cli.keys_import(old, False, answers(PW)) == 0
    assert settings.secret_key_path.read_bytes() == original  # 옛 백업이 비밀값 키를 건드리지 않는다


def test_key_status_is_read_only_view(env):
    """키 보관 위치 (2026-12-04) — 화면은 보기만. 절대 경로는 내보내지 않는다."""
    from tests.helpers import add_user, login, setup_with_member
    client, _, settings = setup_with_member(env)
    r = client.get("/api/admin/keys/status").json()
    kinds = {f["kind"]: f for f in r["files"]}
    assert set(kinds) == {"audit", "pepper", "secret", "collab", "tls_key", "tls_cert", "tls_pq_key", "tls_pq_cert"}
    assert kinds["secret"]["exists"] and kinds["secret"]["name"] == "secret-store.key"
    assert r["source"] in ("keys_env", "env", "default") and r["outside_data"] in (True, False)
    assert str(settings.key_folder.resolve()) not in str(r)  # 서버의 절대 경로를 화면에 주지 않는다
    assert client.put("/api/admin/keys/status", json={}).status_code == 405  # 바꾸는 길이 없다
    login(client, "kim")
    assert client.get("/api/admin/keys/status").status_code == 403


def test_algorithm_swap_reads_old_and_moves_to_new_version(env, monkeypatch):
    """알고리즘 교체 — 2판을 더하고 지금 판을 올리면, 1판 값도 열리고 기동 때 2판으로 옮겨진다 (2026-12-09)"""
    client, _, settings = setup_with_member(env)
    client.put(URL, json={"value": KEY})
    assert secret_store.secret_version(_stored(settings)) == 1
    # 시험용 2판 — 같은 꼴의 다른 구현(따로 뽑은 키 · 다른 표시). 실제 교체 때는 새 알고리즘 구현이 이 자리에 온다
    monkeypatch.setitem(secret_store.SECRET_SUITES, 2, (secret_store._AesGcm(b"wiki-secret-test-v2"), "wiki-secret-v2"))
    monkeypatch.setattr(secret_store, "SECRET_CURRENT", 2)
    conn = connect(settings.db_path)
    box, line = secret_store.prepare(settings, conn, AT)
    conn.close()
    assert "판 옮김 1건" in line
    assert secret_store.secret_version(_stored(settings)) == 2 and box.open("google_maps_key", _stored(settings)) == KEY
    conn = connect(settings.db_path)
    moved = conn.execute("SELECT detail_json FROM audit_logs WHERE action = 'system.secret_reencrypt'").fetchall()
    conn.close()
    assert len(moved) == 1 and '"from": 1' in moved[0][0] and KEY not in moved[0][0]
    # 모르는 판은 열지 않는다 (판 표에서 지운 뒤 남은 값 · 다른 서버의 값)
    monkeypatch.delitem(secret_store.SECRET_SUITES, 2)
    with pytest.raises(SecretStoreError, match="모르는 판"):
        box.open("google_maps_key", _stored(settings))


def test_refuses_new_key_when_uploads_are_sealed(env):
    """비밀값이 없어도 암호화된 업로드 파일이 있으면 새 키를 만들지 않는다 — 만들면 옛 파일을 열 수 없다 (2026-12-28)"""
    _, _, settings = setup_with_member(env)
    conn = connect(settings.db_path)
    box = secret_store.prepare(settings, conn, AT)[0].file_box()
    f = settings.uploads_dir / "a.png"
    f.write_bytes(box.seal(b"x"))
    settings.secret_key_path.unlink()
    with pytest.raises(SecretStoreError, match="업로드 파일"):
        secret_store.prepare(settings, conn, AT)
    assert not settings.secret_key_path.exists()
    f.unlink()
    secret_store.prepare(settings, conn, AT)
    assert settings.secret_key_path.exists()
    conn.close()
