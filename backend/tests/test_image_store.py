"""이미지 파일을 스페이스 · 페이지 폴더로 나눠 두는지."""

from __future__ import annotations

import io
import sqlite3

import pytest
from PIL import Image

from app import file_store
from app import image_store, jobs
from app.db import connect
from tests.helpers import new_page, setup_with_member


def _png() -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(b, "PNG")
    return b.getvalue()


def _upload(client, pid) -> str:
    r = client.post(f"/api/pages/{pid}/images", files={"file": ("a.png", _png(), "image/png")})
    assert r.status_code == 200, r.text
    return r.json()["url"]


@pytest.fixture
def w(env):
    client, clock, settings = setup_with_member(env)
    a = client.post("/api/projects", json={"name": "가"}).json()["id"]
    b = client.post("/api/projects", json={"name": "나"}).json()["id"]
    return client, clock, settings, a, b


def test_upload_goes_to_space_and_page_folder(w):
    client, _, settings, a, _ = w
    pid = new_page(client, "글", project_id=a)
    url = _upload(client, pid)
    name = url.rsplit("/", 1)[-1]
    assert (settings.uploads_dir / "spaces" / str(a) / "pages" / str(pid) / name).is_file()
    assert not (settings.uploads_dir / name).exists()
    assert client.get(url).content == _png()


def test_file_follows_page_to_other_space_with_children(w):
    client, _, settings, a, b = w
    top = new_page(client, "위", project_id=a)
    child = new_page(client, "아래", parent_id=top, project_id=a)
    u1, u2 = _upload(client, top), _upload(client, child)
    assert client.post(f"/api/pages/{top}/move", json={"new_project_id": b, "new_position": 0}).status_code == 200
    for pid, url in ((top, u1), (child, u2)):
        assert image_store.path_for(settings.uploads_dir, b, pid, url.rsplit("/", 1)[-1]).is_file()
        assert client.get(url).status_code == 200
    assert not (settings.uploads_dir / "spaces" / str(a)).exists()  # 빈 폴더를 남기지 않는다


def test_startup_settle_moves_flat_files_and_is_repeatable(w):
    client, _, settings, a, _ = w
    pid = new_page(client, "옛 글", project_id=a)
    name = _upload(client, pid).rsplit("/", 1)[-1]
    want = image_store.path_for(settings.uploads_dir, a, pid, name)
    want.rename(settings.uploads_dir / name)  # 예전 방식의 자리
    conn = connect(settings.db_path)
    assert image_store.settle(conn, settings.uploads_dir) == {"moved": 1, "missing": 0}
    assert want.is_file() and not (settings.uploads_dir / name).exists()
    assert image_store.settle(conn, settings.uploads_dir) == {"moved": 0, "missing": 0}
    conn.close()


def test_read_finds_file_left_in_old_place(w):
    client, _, settings, a, _ = w
    pid = new_page(client, "남은 파일", project_id=a)
    url = _upload(client, pid)
    name = url.rsplit("/", 1)[-1]
    want = image_store.path_for(settings.uploads_dir, a, pid, name)
    want.rename(settings.uploads_dir / name)
    assert client.get(url).content == _png()
    assert want.is_file()


def test_missing_file_is_reported_not_invented(w):
    client, _, settings, a, _ = w
    pid = new_page(client, "없는 파일", project_id=a)
    url = _upload(client, pid)
    image_store.path_for(settings.uploads_dir, a, pid, url.rsplit("/", 1)[-1]).unlink()
    conn = connect(settings.db_path)
    assert image_store.settle(conn, settings.uploads_dir) == {"moved": 0, "missing": 1}
    conn.close()
    assert client.get(url).status_code == 404


def test_backup_keeps_folder_layout(w):
    client, clock, settings, a, _ = w
    pid = new_page(client, "백업", project_id=a)
    name = _upload(client, pid).rsplit("/", 1)[-1]
    path = jobs.run_backup(settings, clock())
    assert file_store.read(path / "uploads" / "spaces" / str(a) / "pages" / str(pid) / name) == _png()
    b = sqlite3.connect(path / "wiki.sqlite3")
    assert b.execute("SELECT COUNT(*) FROM images WHERE stored_name = ?", (name,)).fetchone()[0] == 1
    b.close()
