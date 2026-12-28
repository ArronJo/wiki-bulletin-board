from __future__ import annotations

from datetime import timedelta

import pytest

from app import trash
from app.db import connect
from tests.helpers import add_user, login, new_page, setup_with_member
from tests.test_images import png_bytes


@pytest.fixture
def w(env):
    return setup_with_member(env)


def tree(client):
    return {r["title"]: (r["parent_id"], r["position"]) for r in client.get("/api/pages/tree").json()}


def ids(client):
    return {r["title"]: r["id"] for r in client.get("/api/pages/tree").json()}


def test_delete_leaf_goes_to_trash_and_restores(w):
    client, _, _ = w
    a = new_page(client, "A")
    assert client.delete(f"/api/pages/{a}").status_code == 200
    assert client.get(f"/api/pages/{a}").status_code == 404
    assert "A" not in tree(client)
    t = client.get("/api/admin/trash").json()
    assert t[0]["pages"] == [{"id": a, "title": "A", "excerpt": ""}] and t[0]["count"] == 1  # excerpt — 본문 앞부분 (빈 페이지)
    assert client.get(f"/api/admin/trash/pages/{a}").json()["title"] == "A"
    client.post(f"/api/admin/trash/{t[0]['batch']}/restore")
    assert tree(client)["A"] == (None, 0)


def test_children_choice_required(w):
    client, _, _ = w
    a = new_page(client, "A")
    new_page(client, "A1", a)
    r = client.delete(f"/api/pages/{a}")
    assert r.status_code == 400 and r.json()["code"] == "CHILDREN_CHOICE_REQUIRED"


def test_keep_lifts_children_into_place(w):
    client, _, _ = w
    x = new_page(client, "X")
    a = new_page(client, "A")
    new_page(client, "Z")
    new_page(client, "A1", a)
    new_page(client, "A2", a)
    client.delete(f"/api/pages/{a}?children=keep")
    t = tree(client)
    assert "A" not in t
    order = sorted((v[1], k) for k, v in t.items() if v[0] is None)
    assert [k for _, k in order] == ["X", "A1", "A2", "Z"]  # 지운 자리에 올라온다 (FR-42-2)
    assert x


def test_delete_with_children_and_restore_together(w):
    client, _, _ = w
    a = new_page(client, "A")
    a1 = new_page(client, "A1", a)
    new_page(client, "A11", a1)
    client.delete(f"/api/pages/{a}?children=delete")
    assert set(tree(client)) == set()
    batch = client.get("/api/admin/trash").json()[0]
    assert batch["count"] == 3 and [p["title"] for p in batch["pages"]] == ["A"]
    client.post(f"/api/admin/trash/{batch['batch']}/restore")
    t = tree(client)
    assert t["A"][0] is None and t["A1"][0] == a and t["A11"][0] == a1  # 함께 돌아온다 (FR-42-1)


def test_member_delete_keeps_others_pages(w):
    client, _, _ = w
    # kim 의 글 R 아래에 admin 의 글 X, 그 아래 kim 의 글 Y
    login(client, "kim")
    r = new_page(client, "R")
    login(client, "chief")
    x = new_page(client, "X", r)
    login(client, "kim")
    new_page(client, "Y", x)
    prev = client.get(f"/api/pages/{r}/delete-preview").json()["with_children"]
    assert {p["title"] for p in prev["trashed"]} == {"R", "Y"}
    assert [p["title"] for p in prev["lifted"]] == ["X"]
    client.delete(f"/api/pages/{r}?children=delete")
    login(client, "chief")
    t = tree(client)
    assert set(t) == {"X"} and t["X"][0] is None  # 남의 글은 올라간다 (FR-42-3)


def test_permissions(w):
    client, _, _ = w
    a = new_page(client, "관리자 글")
    login(client, "kim")
    assert client.delete(f"/api/pages/{a}").status_code == 403
    assert client.get("/api/admin/trash").status_code == 403
    mine = new_page(client, "김 글")
    assert client.delete(f"/api/pages/{mine}").status_code == 200
    login(client, "chief")
    b = new_page(client, "B")
    login(client, "kim")
    assert client.delete(f"/api/pages/{b}").status_code == 403


def test_trashed_page_image_hidden_from_members(w):
    client, _, _ = w
    pid = new_page(client, "문서")
    url = client.post(f"/api/pages/{pid}/images", files={"file": ("a.png", png_bytes(), "image/png")}).json()["url"]
    client.delete(f"/api/pages/{pid}")
    assert client.get(url).status_code == 200  # 관리자는 볼 수 있다
    login(client, "kim")
    assert client.get(url).status_code == 404


def test_purge_after_retention(w):
    client, clock, settings = w
    pid = new_page(client, "지울 글")
    client.post(f"/api/pages/{pid}/images", files={"file": ("a.png", png_bytes(), "image/png")})
    keep = new_page(client, "남길 글")
    client.delete(f"/api/pages/{pid}")
    conn = connect(settings.db_path)
    now = clock()
    assert trash.purge_expired(conn, settings.uploads_dir, now - timedelta(days=30), now) == []
    later = now + timedelta(days=30)
    purged = trash.purge_expired(conn, settings.uploads_dir, later - timedelta(days=30), later)
    assert [p["page_id"] for p in purged] == [pid]
    assert conn.execute("SELECT COUNT(*) FROM pages WHERE id = ?", (pid,)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM page_versions WHERE page_id = ?", (pid,)).fetchone()[0] == 0
    assert list(settings.uploads_dir.iterdir()) == []
    # 두 번 돌려도 같다 (FR-46)
    assert trash.purge_expired(conn, settings.uploads_dir, later, later) == []
    log = [r[0] for r in conn.execute("SELECT action FROM audit_logs WHERE target_id = ?", (str(pid),))]
    assert "page.delete" in log and "trash.purge" in log
    conn.close()
    assert client.get(f"/api/pages/{keep}").status_code == 200


def test_orphan_files_respect_age(w):
    client, clock, settings = w
    (settings.uploads_dir / "stray.png").write_bytes(b"x")
    conn = connect(settings.db_path)
    from datetime import datetime, timezone
    assert trash.orphan_files(conn, settings.uploads_dir, datetime(2000, 1, 1, tzinfo=timezone.utc)) == []
    assert trash.orphan_files(conn, settings.uploads_dir, datetime(2999, 1, 1, tzinfo=timezone.utc)) == ["stray.png"]
    conn.close()


def test_my_trash_lists_and_restores_only_my_deletions(env):
    """내 휴지통 (2026-11-30) — 내가 지운 묶음만 보이고 되살린다. 관리자 휴지통은 전체"""
    from tests.helpers import login
    client, _, settings = setup_with_member(env)
    login(client, "kim")
    mine = new_page(client, "김의 글")
    assert client.request("DELETE", f"/api/pages/{mine}").status_code == 200
    login(client, "chief")
    theirs = new_page(client, "관리자의 글")
    assert client.request("DELETE", f"/api/pages/{theirs}").status_code == 200
    admin_batch = next(b["batch"] for b in client.get("/api/admin/trash").json() if b["pages"][0]["id"] == theirs)
    login(client, "kim")
    r = client.get("/api/trash/mine").json()
    assert [b["pages"][0]["id"] for b in r["batches"]] == [mine] and r["retention_days"] == 30
    assert client.post(f"/api/trash/mine/{admin_batch}/restore").status_code == 404  # 남이 지운 묶음
    batch = r["batches"][0]["batch"]
    assert client.post(f"/api/trash/mine/{batch}/restore").json()["restored"] == [mine]
    assert client.get(f"/api/pages/{mine}").status_code == 200
    assert client.get("/api/admin/trash").status_code == 403
    login(client, "chief")  # 관리자는 전체를 되살린다
    assert client.post(f"/api/admin/trash/{admin_batch}/restore").status_code == 200


def test_each_top_page_is_its_own_trash_row(w):
    """휴지통 한 줄 = 맨 위 페이지 하나 (2026-12-04). 남의 글이 올라가 끊긴 아래 페이지는 따로 한 줄."""
    client, _, _ = w
    login(client, "kim")
    r = new_page(client, "R")
    login(client, "chief")
    x = new_page(client, "X", r)
    login(client, "kim")
    new_page(client, "Y", x)
    client.delete(f"/api/pages/{r}?children=delete")
    login(client, "chief")
    rows = client.get("/api/admin/trash").json()
    assert sorted(p["title"] for b in rows for p in b["pages"]) == ["R", "Y"]
    assert all(len(b["pages"]) == 1 for b in rows) and len(rows) == 2


def test_purge_one_row_now(w):
    client, _, settings = w
    a = new_page(client, "지울 A")
    new_page(client, "A 아래", a)
    b = new_page(client, "남길 B")
    url = client.post(f"/api/pages/{a}/images", files={"file": ("a.png", png_bytes(), "image/png")}).json()["url"]
    client.delete(f"/api/pages/{a}?children=delete")
    client.delete(f"/api/pages/{b}")
    rows = {b_["pages"][0]["title"]: b_ for b_ in client.get("/api/admin/trash").json()}
    assert rows["지울 A"]["count"] == 2
    r = client.delete(f"/api/admin/trash/{rows['지울 A']['batch']}")
    assert r.status_code == 200 and r.json() == {"purged": 2}
    assert [b_["pages"][0]["title"] for b_ in client.get("/api/admin/trash").json()] == ["남길 B"]
    assert not list(settings.uploads_dir.rglob(url.rsplit("/", 1)[1]))  # 이미지 파일도 지운다
    assert client.delete(f"/api/admin/trash/{rows['지울 A']['batch']}").status_code == 404
    conn = connect(settings.db_path)
    assert conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'trash.purge_manual'").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'trash.purge'").fetchone()[0] == 2
    conn.close()
    login(client, "kim")
    assert client.delete(f"/api/admin/trash/{rows['남길 B']['batch']}").status_code == 403  # 관리자만


def test_migration_splits_old_multi_root_batch(w):
    from pathlib import Path
    client, _, settings = w
    a, b = new_page(client, "옛 A"), new_page(client, "옛 B")
    new_page(client, "옛 A 아래", a)
    client.delete(f"/api/pages/{a}?children=delete")
    client.delete(f"/api/pages/{b}")
    conn = connect(settings.db_path)
    conn.execute("UPDATE pages SET delete_batch_id = 'old' WHERE deleted_at IS NOT NULL")  # 예전처럼 한 묶음으로
    sql = (Path(trash.__file__).parent / "schema_046.sql").read_text()
    conn.executescript(sql)
    got = dict(conn.execute("SELECT title, delete_batch_id FROM pages WHERE deleted_at IS NOT NULL").fetchall())
    conn.close()
    assert got["옛 A"] == got["옛 A 아래"] == f"old-{a}" and got["옛 B"] == f"old-{b}"


def test_empty_trash_needs_password_and_purges_all(w):
    from tests.pwenv import seal
    from tests.helpers import GOOD_PW
    client, _, settings = w
    a = new_page(client, "비울 A")
    new_page(client, "A 아래", a)
    b = new_page(client, "비울 B")
    keep = new_page(client, "남는 C")
    client.delete(f"/api/pages/{a}?children=delete")
    client.delete(f"/api/pages/{b}")

    def empty(pw):
        return client.post("/api/admin/trash/empty", json={"password_envelope": seal(client, "reauth", {"password": pw})})

    assert empty("Wrong-pass1!").status_code == 400  # 비밀번호가 틀리면 지우지 않는다
    assert len(client.get("/api/admin/trash").json()) == 2
    r = empty(GOOD_PW)
    assert r.status_code == 200 and r.json() == {"purged": 3, "skipped": 0}
    assert client.get("/api/admin/trash").json() == []
    assert client.get(f"/api/pages/{keep}").status_code == 200  # 휴지통 밖 페이지는 그대로
    conn = connect(settings.db_path)
    assert conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'trash.empty'").fetchone()[0] == 1
    conn.close()
    login(client, "kim")
    assert empty(GOOD_PW).status_code == 403  # 관리자만


def _img(url):
    return {"type": "doc", "content": [{"type": "image", "attrs": {"src": url}}]}


def _shared_image(client, src: int, *others: int) -> str:
    """src 에 올린 이미지를 others 의 본문에도 붙여 넣는다"""
    url = client.post(f"/api/pages/{src}/images", files={"file": ("a.png", png_bytes(), "image/png")}).json()["url"]
    for pid in others:
        p = client.get(f"/api/pages/{pid}").json()
        r = client.put(f"/api/pages/{pid}", json={"base_version_no": p["version_no"], "title": p["title"], "body": _img(url)})
        assert r.status_code == 200, r.text
    return url


def test_image_used_by_other_page_survives_original(w):
    """다른 페이지에 붙여 넣은 이미지는 원본 페이지를 지우고 비워도 남는다. 쓰는 페이지가 모두 없어지면 지워진다 (2026-12-28)"""
    client, clock, settings = w
    a, b, c = (new_page(client, t) for t in "ABC")
    url = _shared_image(client, a, b, c)
    client.delete(f"/api/pages/{a}")
    login(client, "kim")
    assert client.get(url).status_code == 200  # 원본은 휴지통에 있지만 B 가 살아 있다
    conn = connect(settings.db_path)

    def purge():
        clock.advance(days=31)
        trash.purge_expired(conn, settings.uploads_dir, clock() - timedelta(days=30), clock())
    purge()
    login(client, "kim")
    assert client.get(url).content == png_bytes()
    login(client, "chief")
    client.delete(f"/api/pages/{b}")
    purge()
    login(client, "chief")
    assert client.get(url).content == png_bytes()  # C 가 이어받았다
    client.delete(f"/api/pages/{c}")
    purge()
    login(client, "chief")
    assert client.get(url).status_code == 404
    assert conn.execute("SELECT (SELECT COUNT(*) FROM images) + (SELECT COUNT(*) FROM image_refs)").fetchone()[0] == 0
    assert not [f for f in settings.uploads_dir.rglob("*") if f.is_file()]
    conn.close()


def test_pages_purged_together_drop_shared_image(w):
    client, clock, settings = w
    a, b = new_page(client, "A"), new_page(client, "B")
    _shared_image(client, a, b)
    client.delete(f"/api/pages/{a}")
    client.delete(f"/api/pages/{b}")
    conn = connect(settings.db_path)
    clock.advance(days=31)
    assert len(trash.purge_expired(conn, settings.uploads_dir, clock() - timedelta(days=30), clock())) == 2
    assert conn.execute("SELECT COUNT(*) FROM images").fetchone()[0] == 0
    conn.close()


def test_private_image_is_not_handed_to_public_page(w):
    """개인 스페이스에 올린 이미지는 공개 페이지에 붙여도 남에게 보이지 않고, 비울 때 공개 페이지로 넘어가지 않는다 (FR-145)"""
    client, clock, settings = w
    login(client, "kim")
    mine = client.post("/api/projects/personal", json={}).json()["id"]
    a, b = new_page(client, "비밀", project_id=mine), new_page(client, "공개")
    url = _shared_image(client, a, b)
    client.delete(f"/api/pages/{a}")
    add_user(settings, "lee")
    login(client, "lee")
    assert client.get(url).status_code == 404
    conn = connect(settings.db_path)
    clock.advance(days=31)
    trash.purge_expired(conn, settings.uploads_dir, clock() - timedelta(days=30), clock())
    assert conn.execute("SELECT COUNT(*) FROM images").fetchone()[0] == 0
    conn.close()


def test_migration_finds_images_already_shared(w):
    """schema_058 — 이미 저장된 본문에서 다른 페이지의 이미지를 찾아 채운다"""
    from pathlib import Path

    import app
    client, _, settings = w
    a, b = new_page(client, "A"), new_page(client, "B")
    _shared_image(client, a, b)
    conn = connect(settings.db_path)
    before = [tuple(r) for r in conn.execute("SELECT image_id, page_id FROM image_refs")]
    assert [p for _, p in before] == [b]
    conn.execute("DROP TABLE image_refs")
    conn.executescript((Path(app.__file__).parent / "schema_058.sql").read_text(encoding="utf-8"))
    assert [tuple(r) for r in conn.execute("SELECT image_id, page_id FROM image_refs")] == before
    conn.close()


def test_restore_too_deep_goes_to_top(w, monkeypatch):
    """지운 사이 부모가 깊이 옮겨져 단계 상한을 넘으면 맨 위로 되살린다"""
    from app import pages_api
    client, _, _ = w
    monkeypatch.setattr(pages_api, "PAGE_DEPTH_MAX", 3)
    monkeypatch.setattr(trash, "PAGE_DEPTH_MAX", 3)
    p1 = new_page(client, "p1")
    p2 = new_page(client, "p2", p1)
    q = new_page(client, "q", p2)
    client.delete(f"/api/pages/{q}")
    r1 = new_page(client, "r1")
    assert client.post(f"/api/pages/{p1}/move", json={"new_parent_id": r1, "new_position": 0}).status_code == 200
    batch = client.get("/api/admin/trash").json()[0]["batch"]
    assert client.post(f"/api/admin/trash/{batch}/restore").status_code == 200
    assert client.get(f"/api/pages/{q}").json()["ancestors"] == []
