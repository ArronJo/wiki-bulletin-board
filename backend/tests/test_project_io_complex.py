"""복잡한 프로젝트를 내보냈다 가져와도 똑같은가 (FR-120 ~ 126). 샘플은 complex_sample.py.

가져오기 코드와 따로 비교한다 — 두 본문을 나란히 걸으며 모든 요소 · 속성 · 글자가 같아야 하고, 다른 것은 둘뿐이다.
① 같은 프로젝트 페이지 링크는 대응하는 새 페이지를 가리킨다 ② 이미지 주소는 달라도 파일 바이트가 같다.
"""

from __future__ import annotations

import hashlib

from app import file_store
import io
import json
import re
import zipfile

import pytest

from app.db import connect
from tests import complex_sample
from tests.helpers import export_bytes, run_import, setup_with_member

LINK = re.compile(r"^/pages/(\d+)(/.*)?$")


@pytest.fixture
def world(env):
    client, clock, settings = setup_with_member(env)
    other = client.post("/api/projects", json={"name": "다른 곳"}).json()["id"]
    outside = client.post("/api/pages", json={"title": "밖의 페이지", "project_id": other}).json()["id"]
    sample = complex_sample.build(client, "복잡", n_pages=30, depth=5, versions=3, other_project_page=outside, with_nul=True)
    return client, settings, sample, outside


def project_state(conn, project_id: int) -> dict:
    """제목 → {페이지, 버전들, 부모 제목, 순서}."""
    pages = {r["id"]: r for r in conn.execute("SELECT * FROM pages WHERE project_id = ? AND deleted_at IS NULL", (project_id,))}
    out = {}
    for pid, p in pages.items():
        vs = conn.execute(
            """SELECT v.version_no, v.title, v.body_json, v.body_text, r.version_no AS restored_from
               FROM page_versions v LEFT JOIN page_versions r ON r.id = v.restored_from_version_id
               WHERE v.page_id = ? ORDER BY v.version_no""", (pid,)).fetchall()
        out[p["title"]] = {"id": pid, "parent": pages[p["parent_id"]]["title"] if p["parent_id"] else None,
                           "position": p["position"], "versions": [dict(v) for v in vs]}
    return out


def same_body(a, b, page_map: dict[int, int], image_bytes) -> None:
    """a(원본) 와 b(가져온 것)를 나란히 걷는다. 다르면 AssertionError."""
    if isinstance(a, list):
        assert isinstance(b, list) and len(a) == len(b)
        for x, y in zip(a, b):
            same_body(x, y, page_map, image_bytes)
        return
    if not isinstance(a, dict):
        assert a == b, (a, b)
        return
    assert isinstance(b, dict) and set(a) == set(b), (a.keys(), b.keys())
    for k in a:
        if k == "attrs" and a.get("type") == "image":
            assert {x: v for x, v in a[k].items() if x != "src"} == {x: v for x, v in b[k].items() if x != "src"}
            assert image_bytes(a[k]["src"]) == image_bytes(b[k]["src"]), "이미지 바이트가 다르다"
        elif k == "attrs" and a.get("type") == "link":
            ha, hb = a[k]["href"], b[k]["href"]
            m = LINK.fullmatch(ha)
            if m and int(m.group(1)) in page_map:
                assert hb == f"/pages/{page_map[int(m.group(1))]}{m.group(2) or ''}", (ha, hb)
            else:
                assert ha == hb, (ha, hb)  # 외부 · 파일 · 다른 프로젝트 링크는 그대로
            assert {x: v for x, v in a[k].items() if x != "href"} == {x: v for x, v in b[k].items() if x != "href"}
        else:
            same_body(a[k], b[k], page_map, image_bytes)


def export_zip(client, pid: int) -> bytes:
    return export_bytes(client, pid)


def test_complex_project_round_trip_is_exact(world):
    client, settings, sample, outside = world
    data = export_zip(client, sample["project_id"])
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        jsonl = z.read(next(n for n in names if n.endswith("page_versions.jsonl")))
    # JSONL 은 '한 줄에 한 행' — 글자 속 U+2028 · U+2029 · U+0085 때문에 줄이 늘어나면 안 된다
    assert jsonl.count(b"\n") == 30 * 4 + 1  # 페이지 30 × (빈 v1 + 저장 3) + 되돌리기 1
    assert " ".encode() not in jsonl.replace(b"\\u2028", b"")  # 글자 그대로가 아니라   로 적혀 있다

    r = run_import(client, [{"folder": n.split("/")[1], "mode": "new", "name": "복잡 사본"}
                            for n in names if n.count("/") == 2 and n.endswith("/manifest.json")], archive=data)
    assert r.status_code == 200, r.text
    got = r.json()["projects"][0]
    assert (got["pages"], got["versions"], got["images"]) == (30, 121, 5)

    conn = connect(settings.db_path)
    old, new = project_state(conn, sample["project_id"]), project_state(conn, got["project_id"])
    assert set(old) == set(new)  # 제목이 모두 같다 (프로젝트가 달라 같은 제목이 된다)
    page_map = {old[t]["id"]: new[t]["id"] for t in old}

    def image_bytes(src: str) -> bytes:
        return file_store.read(next(settings.uploads_dir.rglob(src.rsplit("/", 1)[-1])))  # 디스크에는 암호문 — 풀어서 비교

    for title in old:
        a, b = old[title], new[title]
        assert (a["parent"], a["position"]) == (b["parent"], b["position"]), title  # 트리 · 순서
        assert len(a["versions"]) == len(b["versions"])
        for va, vb in zip(a["versions"], b["versions"]):
            assert (va["version_no"], va["title"], va["restored_from"]) == (vb["version_no"], vb["title"], vb["restored_from"])
            same_body(json.loads(va["body_json"]), json.loads(vb["body_json"]), page_map, image_bytes)
            assert va["body_text"] == vb["body_text"]  # 검색용 평문까지

    # 까다로운 글자가 실제로 들어가 있고 검색된다
    sample_body = json.dumps(json.loads(old[next(iter(old))]["versions"][-1]["body_json"]), ensure_ascii=False)
    for ch in (" ", " ", "\u0085", "👨‍👩‍👧", "é", "<script>"):
        assert ch in sample_body
    assert any("\u0000" in v["body_json"] or "\\u0000" in v["body_json"] for t in new for v in new[t]["versions"])
    hits = client.get("/api/search", params={"q": "히브리어 עברית"}).json()["results"]
    assert {h["project"]["id"] for h in hits} >= {sample["project_id"], got["project_id"]}

    # 다른 프로젝트 페이지 링크는 원래 페이지를 그대로 가리킨다
    some = json.loads(new[next(iter(new))]["versions"][-1]["body_json"])
    assert f"/pages/{outside}" in json.dumps(some)


def test_import_into_existing_project_keeps_everything(world):
    client, settings, sample, _ = world
    target = client.post("/api/projects", json={"name": "빈 곳"}).json()["id"]
    data = export_zip(client, sample["project_id"])
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        folder = next(n.split("/")[1] for n in z.namelist() if n.endswith("/manifest.json"))
    r = run_import(client, [{"folder": folder, "mode": "existing", "project_id": target}], archive=data)
    assert r.status_code == 200, r.text
    conn = connect(settings.db_path)
    assert len(project_state(conn, target)) == 30
    # 이미지 파일은 원본과 같은 바이트 · 새 이름
    olds = {r[0]: r[1] for r in conn.execute(
        "SELECT i.sha256, i.stored_name FROM images i JOIN pages p ON p.id = i.page_id WHERE p.project_id = ?", (sample["project_id"],))}
    news = {r[0]: r[1] for r in conn.execute(
        "SELECT i.sha256, i.stored_name FROM images i JOIN pages p ON p.id = i.page_id WHERE p.project_id = ?", (target,))}
    assert set(olds) == set(news) and not set(olds.values()) & set(news.values())
    for sha, name in news.items():
        assert hashlib.sha256(file_store.read(next(settings.uploads_dir.rglob(name)))).hexdigest() == sha
