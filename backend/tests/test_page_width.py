"""페이지 가로 폭 (FR-153)."""

from __future__ import annotations

from app.db import connect
from tests.helpers import add_user, login, new_page, setup_with_member
from tests.test_project_io import do_import, export_files, project


def _audit(settings):
    conn = connect(settings.db_path)
    rows = [r[0] for r in conn.execute("SELECT detail_json FROM audit_logs WHERE action = 'page.width' ORDER BY id")]
    conn.close()
    return rows


def test_default_is_narrow_and_change_keeps_version(env):
    client, _, settings = setup_with_member(env)
    pid = new_page(client, "폭")
    before = client.get(f"/api/pages/{pid}").json()
    assert before["width_mode"] == "narrow"
    r = client.put(f"/api/pages/{pid}/width", json={"width_mode": "wide"})
    assert r.status_code == 200 and r.json() == {"width_mode": "wide"}
    after = client.get(f"/api/pages/{pid}").json()
    assert after["width_mode"] == "wide" and after["version_no"] == before["version_no"]
    assert len(_audit(settings)) == 1
    assert client.put(f"/api/pages/{pid}/width", json={"width_mode": "wide"}).status_code in (200, 409)
    assert len(_audit(settings)) == 1  # 같은 값은 기록하지 않는다


def test_rejects_unknown_value(env):
    client, _, _ = setup_with_member(env)
    pid = new_page(client, "폭")
    for bad in ("full", "", "WIDE", "wide;x"):
        assert client.put(f"/api/pages/{pid}/width", json={"width_mode": bad}).status_code == 400
    assert client.put(f"/api/pages/{pid}/width", json={"width_mode": 1}).status_code in (400, 422)
    assert client.get(f"/api/pages/{pid}").json()["width_mode"] == "narrow"


def test_only_editors_can_change(env):
    client, _, settings = setup_with_member(env)
    pid = new_page(client, "폭")
    add_user(settings, "boss", role="owner")
    for who in ("kim", "boss"):  # owner 도 권한을 받지 않으면 남의 글을 편집하지 못한다 (FR-51)
        login(client, who)
        assert client.put(f"/api/pages/{pid}/width", json={"width_mode": "wide"}).status_code == 403
    assert client.get(f"/api/pages/{pid}").json()["width_mode"] == "narrow"


def test_personal_title_not_in_audit(env):
    client, _, settings = setup_with_member(env)
    login(client, "kim")
    space = client.post("/api/projects/personal", json={}).json()["id"]
    pid = new_page(client, "비밀제목", project_id=space)
    assert client.put(f"/api/pages/{pid}/width", json={"width_mode": "wide"}).status_code == 200
    assert "비밀제목" not in _audit(settings)[0]


def test_duplicate_and_export_import_keep_width(env):
    client, _, _ = setup_with_member(env)
    src = project(client, "원본")
    pid = new_page(client, "넓은글", project_id=src)
    client.put(f"/api/pages/{pid}/width", json={"width_mode": "wide"})
    dup = client.post(f"/api/pages/{pid}/duplicate").json()["id"]
    assert client.get(f"/api/pages/{dup}").json()["width_mode"] == "wide"
    files = export_files(client, src)
    target = do_import(client, files, name="사본").json()["projects"][0]["project_id"]
    rows = [x for x in client.get("/api/pages/tree").json() if x["project_id"] == target]
    assert rows and all(client.get(f"/api/pages/{x['id']}").json()["width_mode"] == "wide" for x in rows)
