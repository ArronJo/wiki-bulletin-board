"""가져온 글의 작성자 (FR-125 · FR-125-1, D-67)."""

from __future__ import annotations

import json

from app.db import connect
from tests.helpers import add_user, login, new_page, setup_with_member
from tests.test_project_io import do_import, export_files, project, reseal, save


def _doc(t="본문"):
    return {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": t}]}]}


def _uid(settings, login_id):
    c = connect(settings.db_path)
    r = c.execute("SELECT id FROM users WHERE login_id = ?", (login_id,)).fetchone()[0]
    c.close()
    return r


def _source(client):
    """chief 가 만든 글 + kim 의 댓글이 든 스페이스의 내보내기."""
    pid = project(client, "원본")
    page = new_page(client, "글", project_id=pid)
    save(client, page, _doc("고침"))
    login(client, "kim")
    assert client.post(f"/api/pages/{page}/comments", json={"body": "kim 의 댓글"}).status_code == 200
    login(client, "chief")
    return export_files(client, pid)


def _imported(client, r):
    target = r.json()["projects"][0]["project_id"]
    return next(t for t in client.get("/api/pages/tree").json() if t["project_id"] == target)["id"]


def test_everything_belongs_to_importer_and_source_is_label(env):
    client, _, settings = setup_with_member(env)
    add_user(settings, "boss", role="owner")
    files = _source(client)
    login(client, "boss")
    r = do_import(client, files, name="사본")
    assert r.status_code == 200, r.text
    assert r.json()["projects"][0]["source_authors"] == ["chief", "kim"]
    pid = _imported(client, r)
    boss = _uid(settings, "boss")
    p = client.get(f"/api/pages/{pid}").json()
    assert p["author"]["id"] == boss and p["updated_by"]["id"] == boss and p["source_author"] == "chief"
    c = connect(settings.db_path)
    assert {x[0] for x in c.execute("SELECT created_by FROM page_versions WHERE page_id = ?", (pid,))} == {boss}
    assert {x[0] for x in c.execute("SELECT source_author FROM page_versions WHERE page_id = ?", (pid,))} == {"chief"}
    assert c.execute("SELECT author_id, source_author FROM page_comments WHERE page_id = ?", (pid,)).fetchone()[:2] == (boss, "kim")
    c.close()
    assert client.get(f"/api/pages/{pid}/comments").json()["items"][0]["source_author"] == "kim"


def test_forged_file_gives_named_person_no_rights(env):
    client, _, settings = setup_with_member(env)
    add_user(settings, "boss", role="owner")
    files = _source(client)
    forged = reseal(files | {n: files[n].replace(b'"chief"', b'"kim"') for n in ("pages.jsonl", "page_versions.jsonl")})
    login(client, "boss")
    pid = _imported(client, do_import(client, forged, name="위조"))
    login(client, "kim")  # 파일에 kim 이 쓴 것으로 적혀 있어도
    p = client.get(f"/api/pages/{pid}").json()
    assert p["source_author"] == "kim" and p["author"]["id"] == _uid(settings, "boss")
    assert p["can_edit"] is False and p["can_delete"] is False and p["can_grant"] is False


def test_bad_source_value_is_dropped_and_own_login_is_not_shown(env):
    client, _, settings = setup_with_member(env)
    files = _source(client)
    rows = [json.loads(x) for x in files["pages.jsonl"].decode().splitlines()]
    for row in rows:
        row["source_author"] = "x\n<script>" + "y" * 100
    bad = reseal(files | {"pages.jsonl": "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows).encode()})
    p = client.get(f"/api/pages/{_imported(client, do_import(client, bad, name='나쁜값'))}").json()
    assert p["source_author"] is None
    p = client.get(f"/api/pages/{_imported(client, do_import(client, files, name='내것'))}").json()
    assert p["source_author"] is None  # 가져오는 사람 자신의 글


def test_source_survives_re_export(env):
    client, _, settings = setup_with_member(env)
    add_user(settings, "boss", role="owner")
    files = _source(client)
    login(client, "boss")
    first = do_import(client, files, name="1차").json()["projects"][0]["project_id"]
    again = export_files(client, first)
    login(client, "chief")
    p = client.get(f"/api/pages/{_imported(client, do_import(client, again, name='2차'))}").json()
    assert p["author"]["id"] == _uid(settings, "chief")
    login(client, "boss")
    third = do_import(client, again, name="3차")
    assert client.get(f"/api/pages/{_imported(client, third)}").json()["source_author"] == "chief"


def test_crafted_logins_are_bounded(env):
    """파일에 적힌 없는 아이디는 아이디 형식인 것만 상한까지 남기고, 긴 값 · 객체는 들고 있지 않는다 (F33 · F34)"""
    from app.project_io import UNMAPPED_LOGINS_MAX
    client, _, settings = setup_with_member(env)
    files = _source(client)
    page = json.loads(files["pages.jsonl"].decode().splitlines()[0])["id"]
    editors = "".join(json.dumps({"page_id": page, "user": f"ghost{i:04d}"}) + "\n" for i in range(UNMAPPED_LOGINS_MAX + 50))
    editors += json.dumps({"page_id": page, "user": "z" * 5000}) + "\n"  # 아이디 형식이 아닌 긴 글자
    rows = [json.loads(x) for x in files["pages.jsonl"].decode().splitlines()]
    for row in rows:
        row["updated_by"] = {"big": ["x"] * 1000}  # 글자가 아닌 값
    bad = reseal(files | {"page_editors.jsonl": editors.encode(),
                          "pages.jsonl": "".join(json.dumps(x) + "\n" for x in rows).encode()})
    r = do_import(client, bad, name="많은 아이디")
    assert r.status_code == 200, r.text
    got = r.json()["projects"][0]
    # 긴 글자는 검사 단계에서 버려 세지도 않는다 (F33). 형식이 맞는 것 중 상한 밖 50개만 수로 남는다 (F34)
    assert len(got["unmapped_logins"]) == UNMAPPED_LOGINS_MAX and got["unmapped_more"] == 50
    assert all(len(x) <= 32 for x in got["unmapped_logins"])
