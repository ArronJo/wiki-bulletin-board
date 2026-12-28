"""데이터 관리 내보내기 · 가져오기의 타임라인 (2026-12-03) — 하위 타임라인 · 일정 · 첨부 문서, 고른 내용만."""

from __future__ import annotations

import io
import json
import zipfile

import pytest

from app.db import connect
from tests.helpers import add_user, login, new_page, run_import, setup_with_member, wait_job
from tests.test_project_io import do_import, project, reseal

ITEM = {"title": "설계", "body": "화면 설계", "start_date": "2026-12-01", "end_date": "2026-12-10", "status": "in_progress"}


def export_parts(client, pid: int, parts: list[str] | None = None) -> dict[str, bytes]:
    body = {"project_ids": [pid]} | ({"parts": {str(pid): parts}} if parts is not None else {})
    r = client.post("/api/projects/export", json=body)
    assert r.status_code == 200, r.text
    j = wait_job(client, r.json()["job_id"])
    assert j["state"] == "done", j
    with zipfile.ZipFile(io.BytesIO(client.get(f"/api/data-jobs/{j['id']}/download").content)) as z:
        return {n.split("/", 2)[2]: z.read(n) for n in z.namelist() if not n.endswith("/")}


@pytest.fixture
def space(env):
    client, _, settings = setup_with_member(env)
    add_user(settings, "boss", role="owner")
    pid = project(client, "원본")
    new_page(client, "개요", project_id=pid)
    sp = f"/api/projects/{pid}/timelines"
    top = client.post(sp, json={"name": "1단계"}).json()["id"]
    sub = client.post(sp, json={"name": "1단계 상세", "parent_id": top}).json()["id"]
    iid = client.post(f"{sp}/{sub}/items", json=ITEM).json()["id"]
    r = client.post(f"{sp}/{sub}/items/{iid}/files", files={"file": ("계획.pdf", b"%PDF-1.7 hello", "application/pdf")})
    assert r.status_code == 200, r.text
    return client, settings, pid


def test_export_has_timelines(space):
    client, _, pid = space
    files = export_parts(client, pid)
    m = json.loads(files["manifest.json"])
    assert m["parts"] == ["pages", "timelines"]
    assert (m["rows"]["timelines"], m["rows"]["timeline_items"], m["rows"]["timeline_files"]) == (2, 1, 1)
    tls = [json.loads(x) for x in files["timelines.jsonl"].decode().splitlines()]
    assert [(t["name"], t["parent_id"] is not None) for t in tls] == [("1단계", False), ("1단계 상세", True)]
    assert sum(n.startswith("timeline_files/") for n in files) == 1


def test_round_trip_new_space(space):
    client, settings, pid = space
    r = do_import(client, export_parts(client, pid), mode="new", name="사본")
    assert r.status_code == 200, r.text
    got = r.json()["projects"][0]
    assert (got["pages"], got["timelines"], got["timeline_items"], got["timeline_files"]) == (1, 2, 1, 1)
    sp = f"/api/projects/{got['project_id']}/timelines"
    tls = client.get(sp).json()["timelines"]
    top = next(t for t in tls if t["parent_id"] is None)
    sub = next(t for t in tls if t["parent_id"] == top["id"])
    assert (top["name"], sub["name"], sub["items"]) == ("1단계", "1단계 상세", 1)
    item = client.get(f"{sp}/{sub['id']}").json()["items"][0]
    assert (item["title"], item["status"], item["files"][0]["name"]) == ("설계", "in_progress", "계획.pdf")
    d = client.get(f"{sp}/{sub['id']}/items/{item['id']}/files/{item['files'][0]['id']}")
    assert d.status_code == 200 and d.content == b"%PDF-1.7 hello"
    c = connect(settings.db_path)
    assert c.execute("SELECT COUNT(*) FROM timelines WHERE import_job IS NOT NULL").fetchone()[0] == 0  # 공개됐다


def test_choose_parts(space):
    client, _, pid = space
    only_tl = export_parts(client, pid, ["timelines"])
    m = json.loads(only_tl["manifest.json"])
    assert m["parts"] == ["timelines"] and m["rows"]["pages"] == 0
    r = do_import(client, only_tl, mode="new", name="타임라인만")
    assert r.status_code == 200, r.text
    got = r.json()["projects"][0]
    assert (got["pages"], got["timelines"]) == (0, 2)
    only_pages = export_parts(client, pid, ["pages"])
    assert "timelines.jsonl" not in only_pages
    # 페이지만 든 파일에서 타임라인만 고르면 넣을 것이 없다
    r = run_import(client, [{"folder": "", "mode": "new", "name": "빈", "parts": ["timelines"]}], files=only_pages)
    assert r.status_code == 400 and "고른 내용" in r.json()["message"]
    # 둘 다 든 파일에서 페이지만 가져오기
    r = run_import(client, [{"folder": "", "mode": "new", "name": "페이지만", "parts": ["pages"]}], files=export_parts(client, pid))
    got = r.json()["projects"][0]
    assert (got["pages"], got["timelines"]) == (1, 0)
    assert client.post("/api/projects/export", json={"project_ids": [pid], "parts": {str(pid): []}}).status_code == 400
    assert client.post("/api/projects/export", json={"project_ids": [pid], "parts": {str(pid): ["x"]}}).status_code == 400


def test_existing_space_name_clash_and_add(space):
    client, settings, pid = space
    files = export_parts(client, pid, ["timelines"])
    r = do_import(client, files, mode="existing", project_id=pid)
    assert r.status_code == 400 and "같은 이름의 타임라인" in r.json()["message"]
    other = project(client, "다른")
    r = do_import(client, files, mode="existing", project_id=other)
    assert r.status_code == 200, r.text
    assert len(client.get(f"/api/projects/{other}/timelines").json()["timelines"]) == 2


@pytest.mark.parametrize("breaker, reason", [
    (lambda f: f | {"timeline_files/" + next(n for n in f if n.startswith("timeline_files/")).split("/")[1]: b"MZ not a pdf"}, "타임라인 문서"),
    (lambda f: f | {"timeline_items.jsonl": f["timeline_items.jsonl"].replace(b"2026-12-10", b"2026-11-10")}, "일정"),
    (lambda f: f | {"timelines.jsonl": f["timelines.jsonl"].replace("1단계 상세".encode(), "1단계".encode())}, "같은 이름"),
])
def test_bad_timeline_files_rejected_and_nothing_left(space, breaker, reason):
    client, settings, pid = space
    files = reseal(breaker(export_parts(client, pid)))
    before = connect(settings.db_path).execute("SELECT COUNT(*) FROM timelines").fetchone()[0]
    r = do_import(client, files, mode="new", name="깨진 것")
    assert r.status_code == 400 and reason in r.json()["message"], r.json()
    c = connect(settings.db_path)
    assert c.execute("SELECT COUNT(*) FROM timelines").fetchone()[0] == before
    assert c.execute("SELECT COUNT(*) FROM projects WHERE name = '깨진 것'").fetchone()[0] == 0


def test_failure_after_timeline_files_written_cleans_up(space, monkeypatch):
    """문서 파일을 쓴 뒤 실패해도 이 작업이 넣은 타임라인 · 파일이 남지 않는다"""
    from app import project_io
    client, settings, pid = space
    files = export_parts(client, pid)
    real = project_io._insert_timelines

    def boom(*a, **k):
        real(*a, **k)
        raise project_io.ImportRejected("시험용 실패")
    monkeypatch.setattr(project_io, "_insert_timelines", boom)
    before = sorted(p.name for p in (settings.uploads_dir / "spaces").rglob("*") if p.is_file())
    r = do_import(client, files, mode="new", name="실패")
    assert r.status_code == 400
    c = connect(settings.db_path)
    assert c.execute("SELECT COUNT(*) FROM timelines").fetchone()[0] == 2
    assert c.execute("SELECT COUNT(*) FROM timeline_files").fetchone()[0] == 1
    assert sorted(p.name for p in (settings.uploads_dir / "spaces").rglob("*") if p.is_file()) == before


def test_old_export_without_timelines_still_imports(space):
    client, _, pid = space
    files = export_parts(client, pid, ["pages"])
    m = json.loads(files["manifest.json"])
    m.pop("parts")
    files = reseal(files | {"manifest.json": json.dumps(m).encode()})
    r = do_import(client, files, mode="new", name="예전")
    assert r.status_code == 200 and r.json()["projects"][0]["timelines"] == 0
    login(client, "chief")


@pytest.mark.parametrize("old_file", [False, True])
def test_item_order_round_trip(space, old_file):
    """일정 순서(2026-12-21)를 내보내고 그대로 가져온다. 순서 칸이 없던 파일은 시작일 순으로 매긴다."""
    client, _, pid = space
    sp = f"/api/projects/{pid}/timelines"
    tl = client.post(sp, json={"name": "순서"}).json()["id"]
    ids = [client.post(f"{sp}/{tl}/items", json=ITEM | {"title": t, "start_date": d, "end_date": d}).json()["id"]
           for t, d in (("다", "2026-12-03"), ("가", "2026-12-01"), ("나", "2026-12-02"))]
    assert client.put(f"{sp}/{tl}/order", json={"ids": [ids[2], ids[0], ids[1]]}).status_code == 200  # 나 · 다 · 가
    files = export_parts(client, pid, ["timelines"])
    if old_file:
        rows = [json.loads(x) for x in files["timeline_items.jsonl"].decode().splitlines()]
        files = reseal(files | {"timeline_items.jsonl": "".join(
            json.dumps({k: v for k, v in r.items() if k != "position"}, ensure_ascii=False) + "\n" for r in rows).encode()})
    r = do_import(client, files, mode="new", name="사본")
    assert r.status_code == 200, r.text
    nsp = f"/api/projects/{r.json()['projects'][0]['project_id']}/timelines"
    nid = next(t["id"] for t in client.get(nsp).json()["timelines"] if t["name"] == "순서")
    titles = [i["title"] for i in client.get(f"{nsp}/{nid}").json()["items"]]
    assert titles == (["가", "나", "다"] if old_file else ["나", "다", "가"])


def test_finish_failure_does_not_lose_published_files(space, monkeypatch):
    """마지막 단계가 실패하면 공개도 되돌리고, 공개한 뒤의 실패는 넣은 파일을 지우지 않는다 (2026-12-28)"""
    from app import data_jobs, db
    client, settings, pid = space
    files = export_parts(client, pid)
    real = data_jobs._finish_row

    def broken(conn, job, state, *a, **k):
        if state == "done" and conn.execute("SELECT kind FROM data_jobs WHERE id = ?", (job,)).fetchone()[0] == "import":
            raise RuntimeError("시험용 실패")
        return real(conn, job, state, *a, **k)
    monkeypatch.setattr(data_jobs, "_finish_row", broken)
    assert do_import(client, files, mode="new", name="되돌림").status_code == 400
    c = connect(settings.db_path)
    assert c.execute("SELECT COUNT(*) FROM projects WHERE name = '되돌림'").fetchone()[0] == 0
    monkeypatch.setattr(data_jobs, "_finish_row", real)

    def after(conn, committed):  # 커밋한 뒤 실패
        if committed and conn.execute("SELECT 1 FROM projects WHERE name = '공개됨' AND import_job IS NULL").fetchone():
            db.AFTER_TX.remove(after)
            raise RuntimeError("시험용 실패")
    monkeypatch.setattr(db, "AFTER_TX", [*db.AFTER_TX, after])
    assert do_import(client, files, mode="new", name="공개됨").status_code == 200
    on_disk = {f.name for f in settings.uploads_dir.rglob("*") if f.is_file()}
    assert {r[0] for r in c.execute("SELECT stored_name FROM timeline_files")} <= on_disk
    c.close()
