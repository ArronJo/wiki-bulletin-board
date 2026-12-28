"""프로젝트 내보내기 · 가져오기 (FR-120 ~ 126, D-41 ~ 45)."""

from __future__ import annotations

import hashlib
import io
import json

import pytest
from PIL import Image

from app import project_io
from app.db import connect
from tests.helpers import add_user, export_bytes, login, new_page, run_import, setup_with_member, wait_job


def png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (4, 4), (0, 120, 200)).save(buf, "PNG")
    return buf.getvalue()


def save(client, pid: int, body: dict, title: str | None = None):
    p = client.get(f"/api/pages/{pid}").json()
    r = client.put(f"/api/pages/{pid}", json={"base_version_no": p["version_no"], "title": title or p["title"], "body": body})
    assert r.status_code == 200, r.text


def project(client, name: str) -> int:
    return client.post("/api/projects", json={"name": name}).json()["id"]


def export_all(client, *pids: int) -> dict[str, bytes]:
    """zip 을 풀어 '고른 폴더(projects-…) 안의 경로 → 내용'. 프로젝트마다 '01-이름/…'."""
    import zipfile
    with zipfile.ZipFile(io.BytesIO(export_bytes(client, *pids))) as z:
        return {n.split("/", 1)[1]: z.read(n) for n in z.namelist() if not n.endswith("/")}


def export_files(client, pid: int) -> dict[str, bytes]:
    """프로젝트 하나 — 그 프로젝트 폴더를 고른 것처럼 (manifest 가 바로 아래)."""
    files = export_all(client, pid)
    return {n.split("/", 1)[1]: b for n, b in files.items()}


def do_import(client, files: dict[str, bytes], mode: str = "new", name: str | None = None,
              project_id: int | None = None, plan: list | None = None):
    plan = plan if plan is not None else [{"folder": "", "mode": mode, "name": name, "project_id": project_id}]
    return run_import(client, plan, files=files)


def reseal(files: dict[str, bytes]) -> dict[str, bytes]:
    """시험용 — 파일을 고친 뒤 manifest 의 해시를 다시 맞춘다 (서명이 없으니 누구나 할 수 있다)."""
    m = json.loads(files["manifest.json"])
    m["files"] = {n: {"sha256": hashlib.sha256(b).hexdigest(), "bytes": len(b)} for n, b in files.items() if n != "manifest.json"}
    return files | {"manifest.json": json.dumps(m).encode()}


@pytest.fixture
def w(env):
    client, clock, settings = setup_with_member(env)
    add_user(settings, "boss", role="owner")
    return client, settings


@pytest.fixture
def src(w):
    """프로젝트 '원본': 상위 · 하위 · 이미지 · 위키 링크 · 되돌린 버전 · 편집 권한."""
    client, settings = w
    pid = project(client, "원본")
    top = new_page(client, "상위", project_id=pid)
    child = new_page(client, "하위", parent_id=top)
    img = client.post(f"/api/pages/{top}/images", files={"file": ("a.png", png(), "image/png")}).json()["url"]
    link = {"type": "text", "text": "하위로", "marks": [{"type": "link", "attrs": {"href": f"/pages/{child}"}}]}
    save(client, top, {"type": "doc", "content": [{"type": "paragraph", "content": [link]}, {"type": "image", "attrs": {"src": img}}]})
    save(client, top, {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "잠깐"}]}]})
    p = client.get(f"/api/pages/{top}").json()
    client.post(f"/api/pages/{top}/versions/2/restore", json={"base_version_no": p["version_no"]})
    kim = connect(settings.db_path).execute("SELECT id FROM users WHERE login_id = 'kim'").fetchone()[0]
    client.post(f"/api/pages/{top}/editors", json={"user_id": kim})
    client.post(f"/api/projects/{pid}/editors", json={"user_id": kim})
    return pid, top, child


def test_only_admins(w, src):
    client, _ = w
    pid = src[0]
    login(client, "kim")
    assert client.post("/api/projects/export", json={"project_ids": [pid]}).status_code == 403
    assert do_import(client, {}).status_code == 403
    login(client, "boss")  # owner 도 한다 (D-41)
    r = client.post("/api/projects/export", json={"project_ids": [pid]})
    assert r.status_code == 200 and wait_job(client, r.json()["job_id"])["state"] == "done"


def test_export_contents(w, src):
    client, _ = w
    files = export_files(client, src[0])
    m = json.loads(files["manifest.json"])
    assert m["format"] == "wiki-project" and m["project"]["name"] == "원본" and "signature" not in m
    assert m["rows"]["pages"] == 2 and m["rows"]["page_versions"] == 5 and m["rows"]["images"] == 1
    assert sum(n.startswith("images/") for n in files) == 1
    pages = [json.loads(line) for line in files["pages.jsonl"].decode().splitlines()]
    assert {p["author"] for p in pages} == {"chief"}  # 번호가 아니라 아이디


def test_round_trip_into_new_project(w, src):
    client, settings = w
    pid, top, child = src
    files = export_files(client, pid)
    r = do_import(client, files, mode="new", name="사본")
    assert r.status_code == 200, r.text
    got = r.json()["projects"][0]
    assert (got["pages"], got["versions"], got["images"], got["unmapped_logins"]) == (2, 5, 1, [])
    new_pid = got["project_id"]
    tree = [t for t in client.get("/api/pages/tree").json() if t["project_id"] == new_pid]
    new_top = next(t for t in tree if t["parent_id"] is None)
    new_child = next(t for t in tree if t["parent_id"] == new_top["id"])
    assert (new_top["title"], new_child["title"]) == ("상위", "하위")  # 다른 프로젝트라 같은 제목도 된다
    page = client.get(f"/api/pages/{new_top['id']}").json()
    para, image = page["body"]["content"]
    assert para["content"][0]["marks"][0]["attrs"]["href"] == f"/pages/{new_child['id']}"  # 링크가 새 번호로
    assert image["attrs"]["src"] != client.get(f"/api/pages/{top}").json()["body"]["content"][1]["attrs"]["src"]
    assert client.get(image["attrs"]["src"]).status_code == 200  # 새 이미지 파일
    vs = client.get(f"/api/pages/{new_top['id']}/versions").json()["versions"]
    assert len(vs) == 4 and vs[0]["restored_from"] == 2  # 이력 · 되돌린 원본까지
    assert client.get(f"/api/projects/{new_pid}").json()["editors"][0]["login_id"] == "kim"
    login(client, "kim")
    assert client.get(f"/api/pages/{new_child['id']}").json()["can_edit"] is True  # 권한도 들어왔다
    login(client, "chief")
    hits = client.get("/api/search", params={"q": "하위로"}).json()["results"]
    assert {h["project"]["id"] for h in hits} == {pid, new_pid}  # 검색 색인도 만들었다
    c = connect(settings.db_path)
    row = c.execute("SELECT detail_json FROM audit_logs WHERE action = 'project.import'").fetchone()
    assert json.loads(row[0])["source"]["project"] == "원본"


def test_add_to_existing_project_and_title_clash(w, src):
    client, settings = w
    files = export_files(client, src[0])
    target = project(client, "대상")
    keep = new_page(client, "있던 글", project_id=target)
    r = do_import(client, files, mode="existing", project_id=target)
    assert r.status_code == 200, r.text
    roots = sorted((t for t in client.get("/api/pages/tree").json() if t["project_id"] == target and t["parent_id"] is None),
                   key=lambda t: t["position"])
    assert [t["title"] for t in roots] == ["있던 글", "상위"]  # 맨 아래에 붙었다
    assert keep in [t["id"] for t in roots]
    again = do_import(client, files, mode="existing", project_id=target)  # 같은 제목이 이미 있다
    assert again.status_code == 400 and "같은 제목" in again.json()["message"]
    assert len([t for t in client.get("/api/pages/tree").json() if t["project_id"] == target]) == 3
    c = connect(settings.db_path)
    row = c.execute("SELECT action, detail_json FROM audit_logs ORDER BY id DESC LIMIT 1").fetchone()
    assert row[0] == "project.import_rejected"
    import json as _json
    for x in _json.loads(row[1])["plan"]:  # 계획은 정해진 칸만 남긴다 (6차 F23)
        assert set(x) == {"folder", "mode", "project_id"}


def test_unknown_people_become_importer(w, src):
    client, settings = w
    files = export_files(client, src[0])
    swap = lambda name: files[name].replace(b'"chief"', b'"ghost"').replace(b'"kim"', b'"nobody"')  # noqa: E731
    files = reseal(files | {n: swap(n) for n in project_io.TABLES and [f"{t}.jsonl" for t in project_io.TABLES]})
    login(client, "boss")
    r = do_import(client, files, mode="new", name="낯선")
    assert r.status_code == 200, r.text
    got = r.json()["projects"][0]
    assert got["unmapped_logins"] == ["ghost", "nobody"]
    pid = got["project_id"]
    top = next(t for t in client.get("/api/pages/tree").json() if t["project_id"] == pid and t["parent_id"] is None)
    page = client.get(f"/api/pages/{top['id']}").json()
    assert page["author"]["name"] == connect(settings.db_path).execute(
        "SELECT display_name FROM users WHERE login_id = 'boss'").fetchone()[0]
    assert client.get(f"/api/projects/{pid}").json()["editors"] == []  # 없는 사람의 권한은 넣지 않는다


@pytest.mark.parametrize("breaker, reason", [
    (lambda f: f | {"pages.jsonl": f["pages.jsonl"] + b" "}, "깨진 파일"),
    (lambda f: {k: v for k, v in f.items() if k != "images.jsonl"}, "manifest 와 다릅니다"),
    (lambda f: f | {"extra.txt": b"x"}, "manifest 와 다릅니다"),
    (lambda f: reseal(f | {n: b"not an image" for n in f if n.startswith("images/")}), "이미지"),
    (lambda f: reseal(f | {"pages.jsonl": b"{broken\n"}), "읽을 수 없습니다"),
])
def test_rejects_bad_folders_without_changes(w, src, breaker, reason):
    client, settings = w
    files = breaker(export_files(client, src[0]))
    before = sorted(p.name for p in settings.uploads_dir.rglob("*") if p.is_file())
    n_projects = len(client.get("/api/projects").json()["projects"])
    r = do_import(client, files, mode="new", name="안 됨")
    assert r.status_code == 400 and reason in r.json()["message"], r.json()
    assert len(client.get("/api/projects").json()["projects"]) == n_projects
    assert sorted(p.name for p in settings.uploads_dir.rglob("*") if p.is_file()) == before


def test_bad_body_after_images_written_leaves_nothing(w, src):
    client, settings = w
    files = export_files(client, src[0])
    lines = [json.loads(line) for line in files["page_versions.jsonl"].decode().splitlines()]
    lines[-1]["body"] = {"type": "doc", "content": [{"type": "script"}]}  # 모르는 노드
    files = reseal(files | {"page_versions.jsonl": "".join(json.dumps(x) + "\n" for x in lines).encode()})
    before = sorted(p.name for p in settings.uploads_dir.rglob("*") if p.is_file())
    r = do_import(client, files, mode="new", name="안 됨")
    assert r.status_code == 400
    assert sorted(p.name for p in settings.uploads_dir.rglob("*") if p.is_file()) == before  # 먼저 쓴 이미지도 지웠다
    assert "안 됨" not in [p["name"] for p in client.get("/api/projects").json()["projects"]]


def test_new_project_name_must_be_free(w, src):
    client, _ = w
    files = export_files(client, src[0])
    r = do_import(client, files, mode="new")  # 이름을 안 주면 파일의 이름 '원본' — 이미 있다
    assert r.status_code == 400 and "이미 있습니다" in r.json()["message"]


def test_import_name_check_ignores_others_personal_spaces(w, src):
    """가져오기 이름 검사는 공개 스페이스끼리만 본다 — 남의 개인 스페이스 이름이 있는지 알려 주지 않는다 (보안 점검 2차 F9)"""
    client, settings = w
    files = export_files(client, src[0])
    add_user(settings, "kim2")
    conn = connect(settings.db_path)
    kim = conn.execute("SELECT id FROM users WHERE login_id = 'kim2'").fetchone()[0]
    conn.execute("""INSERT INTO projects (name, personal_of, created_at, updated_at)
                    VALUES ('이직 준비', ?, '2026-11-12T00:00:00Z', '2026-11-12T00:00:00Z')""", (kim,))
    conn.close()
    r = do_import(client, files, mode="new", name="이직 준비")
    assert r.status_code == 200, getattr(r, "text", r)

def test_export_several_and_import_all_at_once(w, src):
    client, settings = w
    other = project(client, "둘째")
    new_page(client, "상위", project_id=other)  # 원본과 같은 제목 — 프로젝트가 다르니 된다
    files = export_all(client, src[0], other)
    folders = sorted({n.split("/", 1)[0] for n in files})
    assert folders == ["01-원본", "02-둘째"]
    assert all(f"{f}/manifest.json" in files for f in folders)
    r = do_import(client, files, plan=[{"folder": "01-원본", "mode": "new", "name": "원본2"},
                                      {"folder": "02-둘째", "mode": "new", "name": "둘째2"}])
    assert r.status_code == 200, r.text
    got = r.json()["projects"]
    assert [g["pages"] for g in got] == [2, 1]
    names = [p["name"] for p in client.get("/api/projects").json()["projects"]]
    assert {"원본2", "둘째2"} <= set(names)


def test_one_bad_project_means_nothing_goes_in(w, src):
    client, settings = w
    other = project(client, "둘째")
    new_page(client, "글", project_id=other)
    files = export_all(client, src[0], other)
    n_projects = len(client.get("/api/projects").json()["projects"])
    before = sorted(p.name for p in settings.uploads_dir.rglob("*") if p.is_file())
    # 둘째를 '원본' 에 추가하려는데 첫째가 새 프로젝트 이름으로 겹친다 → 첫째에서 거부, 이미 쓴 것 없음
    r = do_import(client, files, plan=[{"folder": "01-원본", "mode": "new", "name": "새것"},
                                      {"folder": "02-둘째", "mode": "new", "name": "새것"}])
    assert r.status_code == 400 and "[둘째]" in r.json()["message"] and "이미 있습니다" in r.json()["message"]
    assert len(client.get("/api/projects").json()["projects"]) == n_projects  # 첫째도 들어가지 않았다
    assert sorted(p.name for p in settings.uploads_dir.rglob("*") if p.is_file()) == before


def test_plan_must_cover_every_folder(w, src):
    client, _ = w
    files = export_all(client, src[0])
    r = do_import(client, files, plan=[])
    assert r.status_code == 400 and "폴더마다" in r.json()["message"]


def raw_zip(client, *pids: int) -> bytes:
    return export_bytes(client, *pids)


def import_zip(client, data: bytes, plan: list):
    return run_import(client, plan, archive=data)


def test_import_zip_as_is(w, src):
    client, _ = w
    other = project(client, "둘째")
    new_page(client, "글", project_id=other)
    r = import_zip(client, raw_zip(client, src[0], other),
                   [{"folder": "01-원본", "mode": "new", "name": "원본z"}, {"folder": "02-둘째", "mode": "new", "name": "둘째z"}])
    assert r.status_code == 200, r.text
    assert [g["pages"] for g in r.json()["projects"]] == [2, 1]


def test_os_junk_is_ignored_in_zip_and_folder(w, src):
    client, _ = w
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw_zip(client, src[0]))) as z, zipfile.ZipFile(buf, "w") as out:
        for n in z.namelist():
            out.writestr(n, z.read(n))
        top = z.namelist()[0].split("/", 1)[0]
        out.writestr(f"{top}/.DS_Store", b"junk")
        out.writestr(f"{top}/01-원본/.DS_Store", b"junk")
        out.writestr(f"__MACOSX/{top}/._manifest.json", b"junk")
    r = import_zip(client, buf.getvalue(), [{"folder": "01-원본", "mode": "new", "name": "정크z"}])
    assert r.status_code == 200, r.text
    files = export_files(client, src[0]) | {".DS_Store": b"junk", "images/._x.png": b"junk"}
    assert do_import(client, files, name="정크f").status_code == 200  # 폴더도 같은 규칙


def test_zip_problems_are_rejected(w):
    client, settings = w
    assert import_zip(client, b"not a zip", []).json()["message"] == "zip 파일을 열 수 없습니다."
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("big.bin", b"\0" * 5000)  # 압축하면 작지만 풀면 커진다
    path = settings.data_dir / "bomb.zip"
    path.write_bytes(buf.getvalue())
    src = project_io.zip_source(path)
    src._left = 1000  # 한도를 작게 — 실제로 읽은 양으로 센다
    with pytest.raises(project_io.ImportRejected, match="상한"):
        with src.open("big.bin") as fh:
            fh.read()
    # 끝머리가 적은 항목 수가 상한을 넘으면 목록을 만들기 전에 거절한다 (6차 F38)
    many = settings.data_dir / "many.zip"
    with zipfile.ZipFile(many, "w") as z:
        for i in range(4):
            z.writestr(f"f{i}.txt", b"x")
    monkey = pytest.MonkeyPatch()
    monkey.setattr(project_io, "_ZIP_ENTRIES_MAX", 3)
    monkey.setattr(project_io.zipfile, "ZipFile", lambda *a, **k: (_ for _ in ()).throw(AssertionError("목록을 만들었다")))
    try:
        with pytest.raises(project_io.ImportRejected, match="너무 많습니다"):
            project_io.zip_source(many)
    finally:
        monkey.undo()


def test_jsonl_line_breaking_characters(w, src):
    """U+2028 · U+2029 · U+0085 는 내보낼 때 \\uXXXX 로 적고, 글자 그대로 적힌 옛 파일도 읽는다."""
    client, _ = w
    files = export_files(client, src[0])
    rows = [json.loads(x) for x in files["page_versions.jsonl"].decode().split("\n") if x]
    rows[-1]["body"]["content"].append({"type": "paragraph", "content": [{"type": "text", "text": "가 나 다\u0085라"}]})
    raw = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode()  # 글자 그대로 (다른 도구가 만든 파일)
    r = do_import(client, reseal(files | {"page_versions.jsonl": raw}), name="줄구분")
    assert r.status_code == 200, r.text
    again = export_files(client, r.json()["projects"][0]["project_id"])["page_versions.jsonl"]
    assert b"\\u2028" in again and " ".encode() not in again


def test_non_utf8_file_is_rejected_not_crashed(w, src):
    client, _ = w
    files = reseal(export_files(client, src[0]) | {"pages.jsonl": "가".encode("cp949")})
    r = do_import(client, files, name="인코딩")
    assert r.status_code == 400 and "UTF-8" in r.json()["message"]


def test_export_name_has_space_name():
    from datetime import datetime, timezone

    at = datetime(2026, 11, 29, 1, 2, 3, tzinfo=timezone.utc)
    assert project_io.export_name(["운영 위키"], at) == "운영 위키-20261129T010203Z"
    assert project_io.export_name(["a/b:c", "x", "y"], at) == "a_b_c-외2개-20261129T010203Z"  # 파일 이름에 못 쓰는 글자


def test_download_and_top_folder_use_space_name(w, src):
    client, _ = w
    pid = src[0]
    name = client.get(f"/api/projects/{pid}").json()["name"]
    r = client.post("/api/projects/export", json={"project_ids": [pid]})
    job = wait_job(client, r.json()["job_id"])
    assert job["result"]["download_name"].startswith(f"{name}-") and job["result"]["download_name"].endswith(".zip")
    d = client.get(f"/api/data-jobs/{job['id']}/download")
    assert "filename*=utf-8''" in d.headers["content-disposition"].lower()  # 한글 이름도 그대로 내려간다
    import zipfile
    with zipfile.ZipFile(io.BytesIO(d.content)) as z:
        assert all(n.startswith(f"{name}-") for n in z.namelist())



def test_import_audit_keeps_only_checked_manifest_values(w, src):
    """manifest 의 출처 값은 검사한 것만 감사 로그에 남는다 — 큰 값 · 객체를 지울 수 없는 기록에 박지 못한다 (보안 점검 2차 F15)"""
    client, settings = w
    files = export_files(client, src[0])
    m = json.loads(files["manifest.json"])
    m["created_by"] = "x" * 100_000
    m["created_at"] = {"a": 1}
    files["manifest.json"] = json.dumps(m).encode()
    r = do_import(client, files, mode="new", name="출처 검사")
    assert r.status_code == 200, getattr(r, "text", r)
    conn = connect(settings.db_path)
    detail = json.loads(conn.execute("SELECT detail_json FROM audit_logs WHERE action = 'project.import' ORDER BY id DESC").fetchone()[0])
    conn.close()
    assert detail["source"]["created_by"] is None and detail["source"]["created_at"] is None
    assert len(json.dumps(detail)) < 5000


def test_import_row_count_is_capped(w, src, monkeypatch):
    """가져오기 파일의 줄 수 합에 상한이 있다 — 짧은 줄 수백만 개로 메모리를 채우지 못한다 (보안 점검 2차 F23)"""
    client, _ = w
    files = export_files(client, src[0])
    monkeypatch.setattr(project_io, "IMPORT_ROWS_MAX", 3)
    r = do_import(client, files, mode="new", name="줄 많음")
    assert r.status_code == 400 and "줄이 너무 많습니다" in r.json()["message"]


def test_attachment_round_trip_and_executable_rejected_on_import(w):
    """첨부 파일(2026-12-17)도 내보내고 들여온다. 들여올 때도 실행 파일 검사를 한다 — 파일 안을 바꿔 끼워도 막는다"""
    client, _ = w
    pid = project(client, "첨부")
    top = client.post("/api/pages", json={"title": "문서", "project_id": pid}).json()["id"]
    up = client.post(f"/api/pages/{top}/images", files={"file": ("a.txt", b"hi", "text/plain")}).json()
    save(client, top, {"type": "doc", "content": [
        {"type": "fileAttachment", "attrs": {"src": up["url"], "name": "a.txt", "size": up["size"]}}]})
    files = export_files(client, pid)
    r = do_import(client, files, mode="new", name="첨부 사본")
    assert r.status_code == 200, r.text
    new_pid = r.json()["projects"][0]["project_id"]
    new_top = next(t for t in client.get("/api/pages/tree").json() if t["project_id"] == new_pid)
    node = client.get(f"/api/pages/{new_top['id']}").json()["body"]["content"][0]
    assert node["type"] == "fileAttachment" and node["attrs"]["src"].endswith(".bin") and node["attrs"]["src"] != up["url"]
    listed = client.get(f"/api/pages/{new_top['id']}/files").json()["files"]
    assert [f["url"] for f in listed] == [node["attrs"]["src"]]  # 새 파일로 들어왔다
    bad = reseal({n: (b"MZ\x90\x00" + b"\0" * 60 if n.startswith("images/") else b) for n, b in files.items()})
    r = do_import(client, bad, mode="new", name="첨부 사본 2")
    assert r.status_code == 400 and "실행 파일" in r.text


def test_links_and_images_across_spaces_get_new_numbers(w):
    """함께 내보낸 스페이스끼리의 링크 · 이미지도 새 번호로 (FR-126, 2026-12-28)"""
    client, settings = w
    a, b = project(client, "가"), project(client, "나")
    pa, pb = new_page(client, "가 글", project_id=a), new_page(client, "나 글", project_id=b)
    url = client.post(f"/api/pages/{pb}/images", files={"file": ("a.png", png(), "image/png")}).json()["url"]

    def link(pid):
        return {"type": "paragraph", "content": [{"type": "text", "text": "링크", "marks": [{"type": "link", "attrs": {"href": f"/pages/{pid}"}}]}]}
    save(client, pa, {"type": "doc", "content": [link(pb), {"type": "image", "attrs": {"src": url}}]})
    save(client, pb, {"type": "doc", "content": [link(pa)]})
    r = do_import(client, export_all(client, a, b), plan=[{"folder": "01-가", "mode": "new", "name": "가2"},
                                                           {"folder": "02-나", "mode": "new", "name": "나2"}])
    assert r.status_code == 200, r.text
    c = connect(settings.db_path)
    new = {r["title"]: r["id"] for r in c.execute("SELECT id, title FROM pages WHERE id NOT IN (?, ?)", (pa, pb))}
    copied = c.execute("SELECT stored_name FROM images WHERE page_id = ?", (new["나 글"],)).fetchone()[0]
    body_a, body_b = (json.dumps(client.get(f"/api/pages/{new[t]}").json()["body"]) for t in ("가 글", "나 글"))
    assert f"/pages/{new['나 글']}\"" in body_a and copied in body_a and url not in body_a
    assert f"/pages/{new['가 글']}\"" in body_b
    assert c.execute("SELECT COUNT(*) FROM image_refs WHERE page_id = ?", (new["가 글"],)).fetchone()[0] == 1
    c.close()


def test_titles_differing_only_in_non_ascii_case_round_trip(w):
    client, _ = w
    pid = project(client, "대소문자")
    new_page(client, "Über", project_id=pid), new_page(client, "über", project_id=pid)
    r = do_import(client, export_files(client, pid), mode="new", name="대소문자2")
    assert r.status_code == 200, r.text
