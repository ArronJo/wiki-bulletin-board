"""프로젝트 아바타 — 색 · 아이콘 고르기 (FR-132, D-51)."""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

from app import project_avatar
from app.db import connect
from tests.helpers import export_bytes, login, new_page, run_import, setup_with_member

FRONT = Path(__file__).resolve().parents[2] / "frontend/src/lib/projectAvatar.ts"


def _keys(block: str) -> list[str]:
    src = FRONT.read_text(encoding="utf-8")
    body = re.search(rf"export const {block}[^=]*= \{{(.*?)\n\}};", src, re.S)
    assert body, block
    return re.findall(r'^\s*"?([a-z-]+)"?:', body.group(1), re.M)


def test_frontend_lists_match_server():
    # 화면과 서버가 같은 키를 쓴다 — 한쪽만 늘리면 여기서 걸린다
    assert _keys("AVATAR_COLORS") == list(project_avatar.COLORS)
    assert _keys("AVATAR_ICONS") == list(project_avatar.ICONS)


def test_admin_sets_avatar_and_everyone_sees_it(env):
    client, _, settings = setup_with_member(env)
    pid = client.post("/api/projects", json={"name": "금융", "avatar": {"color": "teal", "icon": "landmark"}}).json()["id"]
    p = next(x for x in client.get("/api/projects").json()["projects"] if x["id"] == pid)
    assert p["avatar"] == {"color": "teal", "icon": "landmark"}

    r = client.put(f"/api/projects/{pid}/avatar", json={"color": "rose", "icon": None})
    assert r.status_code == 200 and r.json()["avatar"] == {"color": "rose", "icon": None}
    assert client.get(f"/api/projects/{pid}").json()["avatar"] == {"color": "rose", "icon": None}

    # 목록 밖 값은 거부
    for bad in ({"color": "red; x"}, {"icon": "../x"}, {"color": "BLUE"}):
        r = client.put(f"/api/projects/{pid}/avatar", json=bad)
        assert r.status_code == 400 and r.json()["code"] == "INVALID_AVATAR"
    assert client.post("/api/projects", json={"name": "x", "avatar": {"icon": "nope"}}).status_code == 400

    conn = connect(settings.db_path)
    rows = conn.execute("SELECT action, detail_json FROM audit_logs WHERE action = 'project.avatar'").fetchall()
    assert len(rows) == 1 and '"rose"' in rows[0][1]

    login(client, "kim")  # 일반 사용자 — 보기만
    assert next(x for x in client.get("/api/projects").json()["projects"] if x["id"] == pid)["avatar"]["color"] == "rose"
    assert client.put(f"/api/projects/{pid}/avatar", json={"color": "blue"}).status_code == 403


def test_avatar_travels_with_export(env):
    client, _, _ = setup_with_member(env)
    pid = client.post("/api/projects", json={"name": "원본", "avatar": {"color": "amber", "icon": "rocket"}}).json()["id"]
    new_page(client, "가", project_id=pid)
    data = export_bytes(client, pid)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        folder = next(n.split("/")[1] for n in z.namelist() if n.endswith("/manifest.json"))
    r = run_import(client, [{"folder": folder, "mode": "new", "name": "사본"}], archive=data)
    assert r.status_code == 200, r.text
    got = r.json()["projects"][0]["project_id"]
    assert client.get(f"/api/projects/{got}").json()["avatar"] == {"color": "amber", "icon": "rocket"}


def test_unknown_avatar_in_file_falls_back():
    assert project_avatar.lenient({"color": "neon", "icon": "rocket"}) == (None, "rocket")
    assert project_avatar.lenient(None) == (None, None)
