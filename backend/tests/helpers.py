from __future__ import annotations

from app.db import connect
from app.passwords import hasher
from tests.conftest import GOOD_PW, do_setup


def add_user(settings, login_id: str, role: str = "member", password: str = GOOD_PW) -> int:
    conn = connect(settings.db_path)
    cur = conn.execute(
        "INSERT INTO users (login_id, display_name, role, password_hash, created_at) VALUES (?, ?, ?, ?, ?)",
        (login_id, login_id, role, hasher.hash(password), "2026-11-12T00:00:00Z"),
    )
    conn.close()
    return cur.lastrowid


def login(client, login_id: str, password: str = GOOD_PW) -> None:
    client.cookies.clear()
    r = client.post("/api/auth/login", json={"login_id": login_id, "password": password})
    assert r.status_code == 200, r.text


def setup_with_member(env):
    """chief(primary-owner) + kim(member) 을 만들고 chief 로 로그인한 상태."""
    client, clock, console, settings = env
    do_setup(client, console)
    add_user(settings, "kim")
    return client, clock, settings


DEFAULT_PROJECT = 1  # schema_009 가 만드는 '기본' 프로젝트


def new_page(client, title: str, parent_id: int | None = None, project_id: int = DEFAULT_PROJECT) -> int:
    r = client.post("/api/pages", json={"title": title, "parent_id": parent_id, "project_id": project_id})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def doc(*paragraphs: str) -> dict:
    return {"type": "doc", "content": [
        {"type": "paragraph", "content": [{"type": "text", "text": t}]} for t in paragraphs
    ]}


# ---------- 내보내기 · 가져오기 작업 (백그라운드, data_jobs.py) ----------

def wait_job(client, job_id: str, timeout: float = 60) -> dict:
    import time
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = client.get(f"/api/data-jobs/{job_id}").json()
        if j["state"] != "running":
            return j
        time.sleep(0.05)
    raise AssertionError(f"작업이 끝나지 않았다: {job_id}")


def export_bytes(client, *pids: int) -> bytes:
    r = client.post("/api/projects/export", json={"project_ids": list(pids)})
    assert r.status_code == 200, r.text
    j = wait_job(client, r.json()["job_id"])
    assert j["state"] == "done", j
    d = client.get(f"/api/data-jobs/{j['id']}/download")
    assert d.status_code == 200, d.text
    return d.content


class JobResult:
    """가져오기 작업 결과를 예전 응답 모양으로 — 성공 200 {projects}, 거부 400 {code, message}."""

    def __init__(self, job: dict):
        self.job = job
        self.status_code = 200 if job["state"] == "done" else 400

    def json(self) -> dict:
        if self.status_code == 200:
            return {"projects": self.job["result"]["projects"]}
        return {"code": "IMPORT_REJECTED", "message": self.job["message"]}

    @property
    def text(self) -> str:
        return str(self.job)


def run_import(client, plan: list, files: dict[str, bytes] | None = None, archive: bytes | None = None):
    import json as _json
    if archive is not None:
        multipart = [("archive", ("p.zip", archive, "application/zip"))]
    else:
        multipart = [("files", (f"folder/{n}", b, "application/octet-stream")) for n, b in (files or {}).items()]
    r = client.post("/api/projects/import", files=multipart, data={"plan": _json.dumps(plan)})
    if r.status_code != 200:
        return r
    return JobResult(wait_job(client, r.json()["job_id"]))
