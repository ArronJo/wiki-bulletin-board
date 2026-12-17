"""업로드 파일 암호화 (2026-12-04 요청자 지시, file_store.py · secret_store.FileBox)."""

from __future__ import annotations

import pytest

from app import file_store, jobs
from app.db import connect
from app.secret_store import FileSealError
from tests.helpers import new_page, setup_with_member
from tests.test_images import png_bytes, upload


def _stored(settings, name):
    return next(settings.uploads_dir.rglob(name))


def test_image_is_encrypted_on_disk_and_shown_as_original(env):
    client, clock, settings = setup_with_member(env)
    pid = new_page(client, "암호화")
    data = png_bytes()
    url = upload(client, pid, data).json()["url"]
    raw = _stored(settings, url.rsplit("/", 1)[1]).read_bytes()
    assert raw.startswith(b"WKF2") and b"\x89PNG" not in raw and len(raw) == len(data) + 4 + 12 + 16
    r = client.get(url)
    assert r.status_code == 200 and r.content == data
    # 정기 백업에도 암호문 그대로 들어간다
    path = jobs.run_backup(settings, clock())
    assert next((path / "uploads").rglob(url.rsplit("/", 1)[1])).read_bytes().startswith(b"WKF2")


def test_tampered_or_plain_file_is_not_served(env):
    client, _, settings = setup_with_member(env)
    pid = new_page(client, "위변조")
    url = upload(client, pid, png_bytes()).json()["url"]
    f = _stored(settings, url.rsplit("/", 1)[1])
    raw = bytearray(f.read_bytes())
    raw[-1] ^= 1  # 인증 태그 한 비트
    f.write_bytes(bytes(raw))
    r = client.get(url)
    assert r.status_code == 409 and r.json()["code"] == "FILE_INTEGRITY"
    with pytest.raises(FileSealError):
        file_store.read(f)


def test_existing_plain_files_are_sealed_once(env):
    client, _, settings = setup_with_member(env)
    pid = new_page(client, "예전 파일")
    data = png_bytes()
    url = upload(client, pid, data).json()["url"]
    f = _stored(settings, url.rsplit("/", 1)[1])
    f.write_bytes(data)  # 암호화 전 저장본처럼 평문으로 되돌린다
    assert file_store.seal_existing(settings.uploads_dir) == 1
    assert f.read_bytes().startswith(b"WKF2") and client.get(url).content == data
    assert file_store.seal_existing(settings.uploads_dir) == 0  # 두 번 돌려도 같다


def test_range_download_of_encrypted_file(env):
    client, _, settings = setup_with_member(env)
    pid = new_page(client, "조각")
    data = png_bytes((40, 40))
    fid = upload(client, pid, data).json()["image_id"]
    t = client.post(f"/api/files/{fid}/download", json={"reason": "확인"}).json()
    a = client.get(f"/api/files/download/{t['ticket']}", headers={"Range": "bytes=0-99"})
    b = client.get(f"/api/files/download/{t['ticket']}", headers={"Range": "bytes=100-"})
    whole = client.get(f"/api/files/download/{t['ticket']}")
    assert a.status_code == 206 and b.status_code == 206 and a.content + b.content == data == whole.content
    assert a.headers["content-range"] == f"bytes 0-99/{len(data)}"
    assert client.get(f"/api/files/download/{t['ticket']}", headers={"Range": f"bytes={len(data)}-"}).status_code == 416
    conn = connect(settings.db_path)
    assert conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'file.integrity_fail'").fetchone()[0] == 0
    conn.close()


def test_algorithm_swap_moves_old_files_to_new_version(env, monkeypatch):
    """알고리즘 교체 — 3판을 더하고 지금 판을 올리면 2판 파일도 열리고, 기동 때 3판으로 다시 쓴다 (2026-12-09)"""
    from app import secret_store
    client, _, settings = setup_with_member(env)
    pid = new_page(client, "판 교체")
    data = png_bytes()
    url = upload(client, pid, data).json()["url"]
    f = _stored(settings, url.rsplit("/", 1)[1])
    assert f.read_bytes().startswith(b"WKF2")
    monkeypatch.setitem(secret_store.FILE_SUITES, 3, secret_store._AesGcm(b"wiki-file-store-test-v3"))
    monkeypatch.setattr(secret_store, "FILE_CURRENT", 3)
    file_store.install(client.app.state.secret_box.file_box())  # 기동 때처럼 판마다 키를 다시 뽑는다
    assert client.get(url).content == data  # 옮기기 전에도 2판으로 열린다
    assert file_store.seal_existing(settings.uploads_dir) == 1
    assert f.read_bytes().startswith(b"WKF3") and client.get(url).content == data
    assert file_store.seal_existing(settings.uploads_dir) == 0  # 두 번 돌려도 같다


def test_secret_key_rotation_moves_files_and_values_then_old_key_can_go(env):
    """비밀값 키 교체 — 새 버전을 더하고 다시 시작하면 비밀값 · 업로드 파일이 새 키로 옮겨지고, 그 뒤 옛 키를 지운다 (2026-12-09)"""
    from app import keyring_file, secret_store
    from app.db import connect as _connect
    client, clock, settings = setup_with_member(env)
    client.put("/api/admin/google-maps-key", json={"value": "AIzaSyTESTkey0000000000000000000000wxyz"})
    pid = new_page(client, "키 교체")
    data = png_bytes()
    url = upload(client, pid, data).json()["url"]
    f = _stored(settings, url.rsplit("/", 1)[1])
    lookup_before = client.app.state.secret_box.lookup_key()
    assert secret_store.rotate_key(settings) == (1, 2)
    conn = _connect(settings.db_path)
    with pytest.raises(secret_store.SecretStoreError, match="아직 씁니다"):
        secret_store.retire_key(settings, conn, 1)  # 옮기기 전
    # 다시 시작 — 기동 때 하는 일
    box, line = secret_store.prepare(settings, conn, clock())
    assert "key v2" in line and "판 옮김 1건" in line
    file_store.install(box.file_box())
    assert file_store.seal_existing(settings.uploads_dir) == 1
    stored = conn.execute("SELECT value FROM system_settings WHERE key = 'google_maps_key'").fetchone()[0]
    assert stored.startswith("enc:v1k2:") and f.read_bytes()[:5] == b"WKK2\x02"
    client.app.state.secret_box = box
    assert client.get(url).content == data
    assert box.lookup_key() == lookup_before  # 유출 안내 조회 키는 가장 낮은 버전에서 — 바뀌지 않는다
    assert secret_store.key_usage(settings, conn)[1] == {"secrets": 0, "files": 0, "lookup": 0}
    secret_store.retire_key(settings, conn, 1)
    assert set(keyring_file.read(settings.secret_key_path, 32)) == {2}
    with pytest.raises(secret_store.SecretStoreError, match="지금 키"):
        secret_store.retire_key(settings, conn, 2)
    conn.close()


def test_sha256_files_move_to_hkdf_sha384(env, monkeypatch):
    """CNSA 2.0 (2026-12-17) — 1판(HKDF-SHA256 키) 파일은 열리고, 기동 때 2판(HKDF-SHA384 키)으로 다시 쓴다"""
    from app import secret_store
    client, _, settings = setup_with_member(env)
    pid = new_page(client, "1판에서 2판")
    data = png_bytes()
    monkeypatch.setattr(secret_store, "FILE_CURRENT", 1)
    file_store.install(client.app.state.secret_box.file_box())
    url = upload(client, pid, data).json()["url"]
    f = _stored(settings, url.rsplit("/", 1)[1])
    assert f.read_bytes().startswith(b"WKF1")
    monkeypatch.setattr(secret_store, "FILE_CURRENT", 2)
    file_store.install(client.app.state.secret_box.file_box())
    assert client.get(url).content == data
    assert file_store.seal_existing(settings.uploads_dir) == 1
    assert f.read_bytes().startswith(b"WKF2") and client.get(url).content == data
