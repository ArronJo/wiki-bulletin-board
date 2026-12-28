"""내보내기 · 가져오기 중 프로젝트 잠금 · 작업 하나만 · 재시작 복구 (FR-127 ~ 131, D-47 · 48)."""

from __future__ import annotations

import io

import pytest
from PIL import Image

from app import data_jobs
from app.db import connect, tx
from tests.helpers import doc, login, new_page, setup_with_member


@pytest.fixture
def w(env):
    client, clock, settings = setup_with_member(env)
    pid = client.post("/api/projects", json={"name": "잠글 곳"}).json()["id"]
    page = new_page(client, "잠길 글", project_id=pid)
    buf = io.BytesIO()
    Image.new("RGB", (4, 4)).save(buf, "PNG")
    img = client.post(f"/api/pages/{page}/images", files={"file": ("a.png", buf.getvalue(), "image/png")}).json()["url"]
    p = client.get(f"/api/pages/{page}").json()
    client.put(f"/api/pages/{page}", json={"base_version_no": p["version_no"], "title": "잠길 글", "body": doc("찾을낱말 잠김")})
    return client, settings, pid, page, img


def set_lock(settings, pid: int, kind: str | None, hidden: bool = False) -> None:
    c = connect(settings.db_path)
    with tx(c):
        c.execute("UPDATE projects SET lock_job = ?, lock_kind = ?, import_job = ? WHERE id = ?",
                  ("job1" if kind else None, kind, "job1" if hidden else None, pid))
    c.close()


def test_locked_project_is_closed_everywhere(w):
    client, settings, pid, page, img = w
    set_lock(settings, pid, "export")
    for r in (client.get(f"/api/pages/{page}"), client.get(img), client.get(f"/api/pages/{page}/versions"),
              client.post("/api/pages", json={"title": "새 글", "project_id": pid}),
              client.post(f"/api/pages/{page}/move", json={"new_position": 0}),
              client.delete(f"/api/pages/{page}", params={"mode": "delete"}),
              client.get(f"/api/projects/{pid}"), client.patch(f"/api/projects/{pid}", json={"name": "바꿈"})):
        assert r.status_code == 423 and r.json()["code"] == "PROJECT_LOCKED", (r.request.url, r.text)
    assert page not in [t["id"] for t in client.get("/api/pages/tree").json()]
    assert client.get("/api/search", params={"q": "찾을낱말"}).json()["results"] == []
    card = next(p for p in client.get("/api/projects").json()["projects"] if p["id"] == pid)
    assert card["locked"] == "export"  # 목록에는 보이되 잠긴 것으로
    login(client, "kim")
    assert client.get(f"/api/pages/{page}").status_code == 423  # 누구에게나
    login(client, "chief")
    set_lock(settings, pid, None)
    assert client.get(f"/api/pages/{page}").status_code == 200
    assert client.get("/api/search", params={"q": "찾을낱말"}).json()["results"]


def test_project_being_imported_as_new_does_not_exist(w):
    client, settings, pid, page, _ = w
    set_lock(settings, pid, "import", hidden=True)
    assert pid not in [p["id"] for p in client.get("/api/projects").json()["projects"]]
    assert client.get(f"/api/pages/{page}").status_code == 404
    assert client.get(f"/api/projects/{pid}").status_code == 404


def test_trash_restore_into_locked_project_is_refused(w):
    client, settings, pid, page, _ = w
    child = new_page(client, "자식", parent_id=page)
    batch = client.delete(f"/api/pages/{child}", params={"mode": "delete"}).json()["batch"]
    set_lock(settings, pid, "import")
    r = client.post(f"/api/admin/trash/{batch}/restore")
    assert r.status_code == 423


def test_only_one_job_at_a_time(w):
    client, settings, pid, page, _ = w
    c = connect(settings.db_path)
    with tx(c):
        c.execute("""INSERT INTO data_jobs (id, kind, state, active, created_by, created_at, updated_at)
                     VALUES ('busy', 'export', 'running', 1, 1, 'x', 'x')""")
    c.close()
    r = client.post("/api/projects/export", json={"project_ids": [pid]})
    assert r.status_code == 409 and r.json()["code"] == "JOB_RUNNING"
    assert client.get(f"/api/pages/{page}").status_code == 200  # 시작하지 못했으니 잠그지도 않았다


def test_recover_after_restart_removes_half_import(w):
    client, settings, pid, page, _ = w
    c = connect(settings.db_path)
    with tx(c):  # 가져오다 꺼진 모습: 숨긴 새 프로젝트 + 넣다 만 페이지 · 있는 프로젝트 잠금
        c.execute("""INSERT INTO data_jobs (id, kind, state, active, created_by, created_at, updated_at)
                     VALUES ('j9', 'import', 'running', 1, 1, 'x', 'x')""")
        new = c.execute("""INSERT INTO projects (name, created_at, updated_at, lock_job, lock_kind, import_job)
                           VALUES ('반쯤', 'x', 'x', 'j9', 'import', 'j9')""").lastrowid
        half = c.execute("""INSERT INTO pages (project_id, position, title, author_id, created_at, updated_at, updated_by, import_job)
                            VALUES (?, 0, '반쪽', 1, 'x', 'x', 1, 'j9')""", (new,)).lastrowid
        c.execute("""INSERT INTO page_versions (page_id, version_no, title, body_json, body_text, created_at, created_by)
                     VALUES (?, 1, '반쪽', '{"type":"doc"}', '', 'x', 1)""", (half,))
        c.execute("UPDATE projects SET lock_job = 'j9', lock_kind = 'import' WHERE id = ?", (pid,))
    from datetime import datetime, timezone
    assert data_jobs.recover(settings, c, datetime.now(timezone.utc)) == 1
    assert c.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'project.import_rejected'").fetchone()[0] == 1
    assert c.execute("SELECT COUNT(*) FROM pages WHERE import_job = 'j9'").fetchone()[0] == 0
    assert c.execute("SELECT COUNT(*) FROM projects WHERE id = ?", (new,)).fetchone()[0] == 0
    job = c.execute("SELECT state, active, message FROM data_jobs WHERE id = 'j9'").fetchone()
    assert (job["state"], job["active"]) == ("failed", None) and "다시 시작" in job["message"]
    c.close()
    assert client.get(f"/api/pages/{page}").status_code == 200  # 잠금이 풀렸다


def test_existing_target_is_locked_from_the_start_of_import(w, monkeypatch):
    """검사 단계부터 잠긴다 (2026-11-19 브라우저 시험에서 검사하는 몇 초 동안 열려 있던 것을 고쳤다)."""
    import threading
    import time
    from app import project_io
    from tests.helpers import export_bytes, run_import, wait_job
    client, settings, pid, page, _ = w
    other = client.post("/api/projects", json={"name": "보낼 곳"}).json()["id"]
    new_page(client, "옮길 글", project_id=other)
    data = export_bytes(client, other)
    gate = threading.Event()
    real = project_io.check_group

    def slow(*a, **k):
        gate.wait(5)  # 검사를 붙잡아 둔다
        return real(*a, **k)

    monkeypatch.setattr(project_io, "check_group", slow)
    import json as _json
    import zipfile
    folder = next(n.split("/")[1] for n in zipfile.ZipFile(io.BytesIO(data)).namelist() if n.endswith("/manifest.json"))
    r = client.post("/api/projects/import", files=[("archive", ("p.zip", data, "application/zip"))],
                    data={"plan": _json.dumps([{"folder": folder, "mode": "existing", "project_id": pid}])})
    assert r.status_code == 200, r.text
    assert client.get(f"/api/pages/{page}").status_code == 423  # 검사 중에도 잠겨 있다
    gate.set()
    assert wait_job(client, r.json()["job_id"])["state"] == "done"
    assert client.get(f"/api/pages/{page}").status_code == 200
