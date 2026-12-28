"""파일 관리 (FR-167) · 보관 기간 설정 (FR-168)."""

from __future__ import annotations

import hashlib
from app import jobs
from app.db import connect
from tests.helpers import GOOD_PW, add_user, login, new_page, setup_with_member
from tests.pwenv import seal
from tests.test_images import png_bytes, upload


def _audit(settings, action):
    c = connect(settings.db_path)
    rows = c.execute("SELECT detail_json FROM audit_logs WHERE action = ? ORDER BY id", (action,)).fetchall()
    c.close()
    return rows


def _setup(env):
    client, clock, settings = setup_with_member(env)
    pid = new_page(client, "파일 페이지")
    data = png_bytes()
    r = upload(client, pid, data)
    assert r.status_code == 200, r.text
    return client, clock, settings, pid, r.json()["image_id"], r.json()["url"], data


def _delete(client, fid, reason="정리", password=GOOD_PW):
    return client.post(f"/api/files/{fid}/delete",
                       json={"reason": reason, "password_envelope": seal(client, "reauth", {"password": password})})


def _download(client, fid, reason="검토용"):
    return client.post(f"/api/files/{fid}/download", json={"reason": reason})


def test_page_files_list_and_permissions(env):
    client, _, settings, pid, fid, _, data = _setup(env)
    r = client.get(f"/api/pages/{pid}/files").json()
    assert [f["id"] for f in r["files"]] == [fid] and r["can_delete"] is True
    assert r["files"][0]["sha256"] == hashlib.sha256(data).hexdigest()
    login(client, "kim")  # 일반 사용자 — 볼 수는 있고 지울 수는 없다 (편집 가능자가 아니다)
    r = client.get(f"/api/pages/{pid}/files").json()
    assert r["files"] and r["can_delete"] is False
    assert _delete(client, fid).status_code == 403
    assert client.get("/api/admin/files").status_code == 403


def test_download_needs_reason_then_chunks_with_range_and_is_audited(env):
    client, _, settings, pid, fid, _, data = _setup(env)
    assert _download(client, fid, reason=" ").status_code == 400
    assert _download(client, fid, reason="x" * 201).status_code == 400
    r = _download(client, fid)
    assert r.status_code == 200, r.text
    t = r.json()
    assert t["size"] == len(data) and t["sha256"] == hashlib.sha256(data).hexdigest() and t["chunk_size"] > 0
    first = client.get(f"/api/files/download/{t['ticket']}", headers={"Range": "bytes=0-9"})
    assert first.status_code == 206 and first.content == data[:10]
    rest = client.get(f"/api/files/download/{t['ticket']}", headers={"Range": f"bytes=10-{len(data) - 1}"})
    assert rest.status_code == 206 and first.content + rest.content == data
    assert rest.headers["cache-control"] == "no-store"
    rows = _audit(settings, "file.download")
    assert len(rows) == 1 and '"reason": "검토용"' in rows[0][0]
    # 다른 사람(다른 세션)은 그 표로 받을 수 없다
    login(client, "kim")
    assert client.get(f"/api/files/download/{t['ticket']}").status_code == 404


def test_ticket_expires(env):
    client, clock, _, _, fid, _, _ = _setup(env)
    t = _download(client, fid).json()["ticket"]
    clock.advance(minutes=11)
    client.get("/api/auth/me")  # 세션 유지 (미사용 로그아웃은 30분)
    assert client.get(f"/api/files/download/{t}").status_code == 404


def test_tampered_file_is_refused_and_audited(env):
    client, _, settings, pid, fid, url, _ = _setup(env)
    path = next(settings.uploads_dir.rglob(url.rsplit("/", 1)[-1]))
    path.write_bytes(png_bytes((5, 5)))
    r = _download(client, fid)
    assert r.status_code == 409 and r.json()["code"] == "FILE_INTEGRITY"
    assert len(_audit(settings, "file.integrity_fail")) == 1 and not _audit(settings, "file.download")


def test_delete_needs_reason_and_password_hides_then_restore(env):
    client, _, settings, pid, fid, url, _ = _setup(env)
    assert _delete(client, fid, reason="").status_code == 400
    r = _delete(client, fid, password="Wrong!pass9")
    assert r.status_code == 400 and r.json()["code"] == "CURRENT_PASSWORD_WRONG"
    assert len(_audit(settings, "file.delete_fail")) == 1
    r = _delete(client, fid, reason="잘못 올림")
    assert r.status_code == 200, r.text
    assert '"reason": "잘못 올림"' in _audit(settings, "file.delete")[0][0]
    assert client.get(url).status_code == 410  # 본문의 이미지는 '볼 수 없음'
    page = client.get(f"/api/pages/{pid}/files").json()
    assert page["files"] == [] and page["deleted_count"] == 1
    deleted = client.get("/api/admin/files", params={"status": "deleted"}).json()
    assert [f["id"] for f in deleted["files"]] == [fid] and deleted["files"][0]["delete_reason"] == "잘못 올림"
    assert "purge_at" in deleted["files"][0]
    assert client.post(f"/api/admin/files/{fid}/restore").status_code == 200
    assert len(_audit(settings, "file.restore")) == 1
    assert client.get(url).status_code == 200


def test_editor_can_delete_and_member_cannot_download_deleted(env):
    client, _, settings, pid, fid, _, _ = _setup(env)
    add_user(settings, "lee")
    login(client, "lee")
    pid2 = new_page(client, "lee 의 페이지")
    from tests.test_images import upload as up
    fid2 = up(client, pid2, png_bytes()).json()["image_id"]
    assert _delete(client, fid2).status_code == 200  # 자기 페이지(등록자 = 편집 가능자)
    assert _download(client, fid2).status_code == 410  # 지운 파일은 owner 이상만 받는다
    login(client, "chief")
    assert _download(client, fid2).status_code == 200


def test_purge_after_retention_and_setting_bounds(env):
    client, clock, settings, pid, fid, url, _ = _setup(env)
    name = url.rsplit("/", 1)[-1]
    assert _delete(client, fid).status_code == 200
    # 보관 기간 — primary-owner 만, 7~365
    assert client.put("/api/admin/settings/trash_retention_days", json={"value": "6"}).status_code == 400
    assert client.put("/api/admin/settings/trash_retention_days", json={"value": "366"}).status_code == 400
    imp = client.get("/api/admin/settings/trash_retention_days/impact", params={"days": 7}).json()
    assert imp == {"days": 7, "pages": 0, "files": 0}
    assert client.put("/api/admin/settings/trash_retention_days", json={"value": "7"}).status_code == 200
    clock.advance(days=8)
    login(client, "chief")  # 8일이 지나 세션이 끝났다
    assert client.get("/api/admin/settings/trash_retention_days/impact", params={"days": 7}).json()["files"] == 1
    out = jobs.run_cleanup(settings, clock())
    assert out["files_purged"] == 1
    assert not list(settings.uploads_dir.rglob(name))
    assert len(_audit(settings, "file.purge")) == 1
    assert client.get("/api/admin/files", params={"status": "all"}).json()["files"] == []


def test_retention_setting_is_primary_owner_only(env):
    client, _, settings = setup_with_member(env)
    add_user(settings, "boss", role="owner")
    login(client, "boss")
    r = client.put("/api/admin/settings/trash_retention_days", json={"value": "60"})
    assert r.status_code == 403 and r.json()["code"] == "PRIMARY_OWNER_ONLY"


def test_deleted_files_are_not_duplicated_or_exported(env):
    client, _, settings, pid, fid, url, _ = _setup(env)
    body = {"type": "doc", "content": [{"type": "image", "attrs": {"src": url}}]}
    page = client.get(f"/api/pages/{pid}").json()
    r = client.put(f"/api/pages/{pid}", json={"title": page["title"], "body": body, "base_version_no": page["version_no"]})
    assert r.status_code == 200, r.text
    assert _delete(client, fid).status_code == 200
    dup = client.post(f"/api/pages/{pid}/duplicate").json()["id"]
    assert client.get(f"/api/pages/{dup}/files").json()["files"] == []


def test_image_is_revalidated_so_deleted_file_stops_showing(env):
    client, _, _, _, fid, url, _ = _setup(env)
    r = client.get(url)
    assert r.headers["cache-control"] == "private, no-cache" and r.headers.get("etag")
    assert client.get(url, headers={"If-None-Match": r.headers["etag"]}).status_code == 304
    assert _delete(client, fid).status_code == 200
    assert client.get(url, headers={"If-None-Match": r.headers["etag"]}).status_code == 410


def test_space_export_downloads_in_chunks_with_hash_and_one_audit(env):
    from tests.helpers import wait_job
    client, _, settings, pid, _, _, _ = _setup(env)
    space = client.get(f"/api/pages/{pid}").json()["project"]["id"]
    j = wait_job(client, client.post("/api/projects/export", json={"project_ids": [space]}).json()["job_id"])
    assert j["state"] == "done" and j["download_chunk"] > 0
    name, size, digest = j["result"]["download_name"], j["result"]["bytes"], j["result"]["sha256"]
    space_name = client.get("/api/projects").json()["projects"][0]["name"]
    assert name.startswith(space_name)  # 파일 이름이 스페이스 이름으로 시작한다
    url = f"/api/data-jobs/{j['id']}/download"
    half = size // 2
    a = client.get(url, headers={"Range": f"bytes=0-{half - 1}"})
    b = client.get(url, headers={"Range": f"bytes={half}-{size - 1}"})
    assert (a.status_code, b.status_code) == (206, 206)
    assert hashlib.sha256(a.content + b.content).hexdigest() == digest
    assert len(_audit(settings, "project.export_download")) == 1  # 첫 조각에서만
    # 'bytes=0-' 글자가 아니어도 파일 처음부터(전체를) 주는 모양은 모두 기록한다 (F22)
    for i, rng in enumerate(["bytes=00-", "BYTES=0-", f"bytes=-{size * 10}", "bytes=0-1,5-9"], start=2):
        client.get(url, headers={"Range": rng})
        assert len(_audit(settings, "project.export_download")) == i, rng
    client.get(url, headers={"Range": f"bytes={half}-", "If-Range": '"nope"'})  # If-Range 가 안 맞으면 전체를 준다
    assert len(_audit(settings, "project.export_download")) == 6
    # 받은 기록이 없는 사람의 'bytes=1-' 는 이어 받기가 아니다 — 기록한다 (6차 F22)
    j2 = wait_job(client, client.post("/api/projects/export", json={"project_ids": [space]}).json()["job_id"])
    assert client.get(f"/api/data-jobs/{j2['id']}/download", headers={"Range": "bytes=1-"}).status_code == 206
    assert len(_audit(settings, "project.export_download")) == 7


def test_junk_reauth_envelopes_are_capped_per_user(env):
    """로그인한 사용자 한 명이 쓰레기 봉투로 쓴 challenge 표를 채우지 못한다 — 사용자별 상한을 봉투보다 먼저 본다 (보안 점검 F1).
    비밀번호 변경(change)도 같은 함수(auth_api.open_for_user)로 연다"""
    from app.policy import ENVELOPE_USER_REQUESTS
    client, _, _, _, fid, _, _ = _setup(env)
    used = client.app.state.password_transport._used
    before = len(used)
    codes = [_delete(client, fid, password="틀린 비밀번호").status_code for _ in range(ENVELOPE_USER_REQUESTS + 10)]
    assert 429 not in codes[:ENVELOPE_USER_REQUESTS] and set(codes[ENVELOPE_USER_REQUESTS:]) == {429}
    assert len(used) - before == ENVELOPE_USER_REQUESTS
    junk = seal(client, "change", {"current_password": "x", "new_password": "y"})
    assert client.post("/api/auth/password", json={"password_envelope": junk}).status_code == 429  # 같은 사용자 — 같이 센다


def test_image_upload_after_page_deleted_is_404(env, monkeypatch):
    """올리는 사이 페이지가 지워지면 404 — 파일도 남기지 않는다 (2026-12-28)"""
    from app import images_api
    from tests.helpers import new_page, setup_with_member
    from tests.test_images import png_bytes
    client, _, settings = setup_with_member(env)
    pid = new_page(client, "글")

    def detect(*a):
        assert client.delete(f"/api/pages/{pid}").status_code == 200
        return "image/png", "png"
    monkeypatch.setattr(images_api, "detect_upload", detect)
    assert client.post(f"/api/pages/{pid}/images", files={"file": ("a.png", png_bytes(), "image/png")}).status_code == 404
    assert not [f for f in settings.uploads_dir.rglob("*") if f.is_file()]
