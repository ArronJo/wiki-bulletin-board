"""요청 값을 믿지 않고 서버가 세션 · DB 로 다시 확인하는지 (FR-145)."""

from __future__ import annotations

import io

import pytest
from PIL import Image

from app.db import connect
from tests.helpers import add_user, doc, login, new_page, setup_with_member, wait_job


def _png() -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(b, "PNG")
    return b.getvalue()


def _upload(client, pid) -> str:
    r = client.post(f"/api/pages/{pid}/images", files={"file": ("a.png", _png(), "image/png")})
    assert r.status_code == 200, r.text
    return r.json()["url"]


def _save_image(client, pid, title, src):
    v = client.get(f"/api/pages/{pid}").json()["version_no"]
    body = {"type": "doc", "content": [{"type": "image", "attrs": {"src": src}}]}
    return client.put(f"/api/pages/{pid}", json={"base_version_no": v, "title": title, "body": body})


@pytest.fixture
def w(env):
    """chief(primary-owner) · boss, boss2(owner) · kim, lee(member) + 공개 스페이스 하나."""
    client, _, settings = setup_with_member(env)
    add_user(settings, "lee")
    add_user(settings, "boss", role="owner")
    add_user(settings, "boss2", role="owner")
    public = client.post("/api/projects", json={"name": "공개"}).json()["id"]
    return client, settings, public


def test_private_export_job_is_only_for_its_creator(w):
    client, _, public = w
    login(client, "boss")
    space = client.post("/api/projects/personal", json={}).json()["id"]
    new_page(client, "비밀", project_id=space)
    job = client.post("/api/projects/export", json={"project_ids": [space]}).json()["job_id"]
    assert wait_job(client, job)["state"] == "done"
    assert client.get(f"/api/data-jobs/{job}/download").status_code == 200
    for who in ("boss2", "chief"):
        login(client, who)
        assert client.get(f"/api/data-jobs/{job}").status_code == 404, who
        assert client.get(f"/api/data-jobs/{job}/download").status_code == 404, who
        assert all(j["id"] != job for j in client.get("/api/data-jobs").json()["recent"]), who
    new_page(client, "공개 글", project_id=public)
    shared = client.post("/api/projects/export", json={"project_ids": [public]}).json()["job_id"]
    assert wait_job(client, shared)["state"] == "done"
    login(client, "boss2")
    assert client.get(f"/api/data-jobs/{shared}/download").status_code == 200  # 공개 스페이스는 관리자끼리 본다


def test_private_export_stays_private_after_its_id_is_reused(w):
    """개인 스페이스를 내보낸 뒤 지우고, 그 번호를 새 공개 스페이스가 다시 써도 내보내기 파일은 만든 사람만 받는다 (보안 점검 2차 F8)"""
    from app.db import connect
    client, settings, public = w
    login(client, "boss")
    space = client.post("/api/projects/personal", json={}).json()["id"]
    new_page(client, "비밀", project_id=space)
    job = client.post("/api/projects/export", json={"project_ids": [space]}).json()["job_id"]
    assert wait_job(client, job)["state"] == "done"
    # 개인 스페이스가 지워지고 같은 번호가 공개 스페이스가 된 상태 (번호 재사용)
    conn = connect(settings.db_path)
    conn.execute("UPDATE projects SET personal_of = NULL, name = '번호 재사용' WHERE id = ?", (space,))
    conn.close()
    login(client, "boss2")
    assert client.get(f"/api/data-jobs/{job}").status_code == 404
    assert client.get(f"/api/data-jobs/{job}/download").status_code == 404

def test_primary_owner_cannot_restore_others_personal_trash(w):
    client, _, _ = w
    login(client, "kim")
    space = client.post("/api/projects/personal", json={}).json()["id"]
    pid = new_page(client, "지운 메모", project_id=space)
    assert client.delete(f"/api/pages/{pid}").status_code == 200
    login(client, "chief")
    batch = next(b["batch"] for b in client.get("/api/admin/trash").json() if any(p["id"] == pid for p in b["pages"]))
    assert client.post(f"/api/admin/trash/{batch}/restore").status_code == 403
    assert client.get(f"/api/pages/{pid}").status_code == 404  # 그대로 휴지통에


def test_body_image_is_checked_against_db(w):
    client, _, public = w
    login(client, "kim")
    space = client.post("/api/projects/personal", json={}).json()["id"]
    secret = _upload(client, new_page(client, "비밀 그림", project_id=space))
    login(client, "lee")
    mine = new_page(client, "내 글", project_id=public)
    assert _save_image(client, mine, "내 글", secret).json()["code"] == "INVALID_IMAGE"  # 남의 개인 스페이스 이미지
    assert _save_image(client, mine, "내 글", "/api/images/" + "a" * 32 + ".png").json()["code"] == "INVALID_IMAGE"  # 없는 이미지
    url = _upload(client, mine)
    assert _save_image(client, mine, "내 글", url).status_code == 200
    other = new_page(client, "다른 글", project_id=public)
    assert _save_image(client, other, "다른 글", url).status_code == 200  # 공개 글의 이미지를 붙여 넣는 것은 된다


def test_existing_image_does_not_block_save(w):
    client, settings, public = w
    login(client, "lee")
    pid = new_page(client, "이미지 글", project_id=public)
    url = _upload(client, pid)
    assert _save_image(client, pid, "이미지 글", url).status_code == 200
    conn = connect(settings.db_path)
    conn.execute("DELETE FROM images WHERE stored_name = ?", (url.rsplit("/", 1)[-1],))
    conn.close()
    assert _save_image(client, pid, "제목 변경", url).status_code == 200  # 이미 본문에 있던 것은 막지 않는다


def test_duplicate_does_not_copy_image_now_in_personal_space(w):
    client, settings, public = w
    login(client, "kim")
    space = client.post("/api/projects/personal", json={}).json()["id"]
    source = new_page(client, "원본", project_id=public)
    url = _upload(client, source)
    assert _save_image(client, source, "원본", url).status_code == 200
    ref = new_page(client, "참조", project_id=public)
    assert _save_image(client, ref, "참조", url).status_code == 200
    moved = client.post(f"/api/pages/{source}/move", json={"new_project_id": space, "new_position": 0})
    assert moved.status_code == 200, moved.text
    login(client, "chief")
    new_id = client.post(f"/api/pages/{ref}/duplicate").json()["id"]
    conn = connect(settings.db_path)
    n = conn.execute("SELECT COUNT(*) FROM images WHERE page_id = ?", (new_id,)).fetchone()[0]
    conn.close()
    assert n == 0
