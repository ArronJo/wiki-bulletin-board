"""스페이스 타임라인 (WBS, timeline_api.py)."""

from __future__ import annotations

import pytest

from app.db import connect
from tests.helpers import DEFAULT_PROJECT, add_user, login, setup_with_member

SPACE = f"/api/projects/{DEFAULT_PROJECT}/timelines"
URL = f"{SPACE}/1"  # 픽스처가 만드는 첫 타임라인


def item(**kw):
    return {"title": "설계", "body": "화면 설계", "start_date": "2026-12-01", "end_date": "2026-12-10", "status": "in_progress"} | kw


def new_timeline(client, space_url: str, name: str = "일정") -> str:
    r = client.post(space_url, json={"name": name})
    assert r.status_code == 200, r.text
    return f"{space_url}/{r.json()['id']}"


@pytest.fixture
def w(env):
    out = setup_with_member(env)
    assert new_timeline(out[0], SPACE) == URL
    return out


def test_create_list_update_delete(w):
    client, _, settings = w
    r = client.post(f"{URL}/items", json=item())
    assert r.status_code == 200, r.text
    iid = r.json()["id"]
    client.post(f"{URL}/items", json=item(title="착수", start_date="2026-11-20", end_date="2026-11-20", status="done"))
    data = client.get(URL).json()
    assert [i["title"] for i in data["items"]] == ["설계", "착수"]  # 넣은 순 — 새 일정은 맨 아래 (2026-12-21)
    assert data["can_create"] is True and len(data["today"]) == 10
    assert data["items"][0] | {"updated_at": None} == {
        "id": iid, "title": "설계", "body": "화면 설계", "start_date": "2026-12-01", "end_date": "2026-12-10",
        "status": "in_progress", "author": "관리자", "updated_at": None, "can_edit": True, "files": []}
    assert client.put(f"{URL}/items/{iid}", json=item(status="delayed", end_date="2026-12-15")).status_code == 200
    got = next(i for i in client.get(URL).json()["items"] if i["id"] == iid)
    assert (got["status"], got["end_date"]) == ("delayed", "2026-12-15")
    assert client.delete(f"{URL}/items/{iid}").status_code == 200
    assert [i["title"] for i in client.get(URL).json()["items"]] == ["착수"]
    conn = connect(settings.db_path)
    log = [r[0] for r in conn.execute("SELECT detail_json FROM audit_logs WHERE action LIKE 'timeline.%' ORDER BY id")]
    conn.close()
    assert len(log) == 5 and all("설계" not in d and "화면" not in d for d in log)  # 제목 · 내용은 남기지 않는다


@pytest.mark.parametrize("bad", [
    {"title": "  "},
    {"start_date": "2026-13-01"},
    {"start_date": "2026-12-10", "end_date": "2026-12-01"},
    {"status": "unknown"},
    {"body": "가" * 2001},
    {"start_date": "2026-01-01", "end_date": "2036-12-31"},
])
def test_rejects_bad_input(w, bad):
    client, _, _ = w
    assert client.post(f"{URL}/items", json=item(**bad)).status_code == 400


def test_member_edits_only_own_items(w):
    client, _, _ = w
    chief_item = client.post(f"{URL}/items", json=item()).json()["id"]
    login(client, "kim")
    mine = client.post(f"{URL}/items", json=item(title="김의 일정")).json()["id"]
    rows = {i["id"]: i["can_edit"] for i in client.get(URL).json()["items"]}
    assert rows == {chief_item: False, mine: True}
    assert client.put(f"{URL}/items/{chief_item}", json=item(title="바꿈")).status_code == 403
    assert client.delete(f"{URL}/items/{chief_item}").status_code == 403
    assert client.put(f"{URL}/items/{mine}", json=item(title="바꿈")).status_code == 200
    login(client, "chief")  # 관리자는 남의 일정도 고친다
    assert client.delete(f"{URL}/items/{mine}").status_code == 200


def test_reorder(w):
    client, _, settings = w
    a, b, c = (client.post(f"{URL}/items", json=item(title=t)).json()["id"] for t in ("가", "나", "다"))
    assert client.put(f"{URL}/order", json={"ids": [c, a, b]}).status_code == 200
    assert [i["id"] for i in client.get(URL).json()["items"]] == [c, a, b]
    d = client.post(f"{URL}/items", json=item(title="라", start_date="2026-01-01", end_date="2026-01-01")).json()["id"]
    assert [i["id"] for i in client.get(URL).json()["items"]] == [c, a, b, d]  # 시작일이 빨라도 맨 아래
    # 목록이 화면과 다르면(빠짐 · 겹침 · 남의 것) 거절하고 순서는 그대로
    for bad in ([c, a, b], [c, a, b, d, d], [c, a, b, d, 999], [c, c, a, b]):
        r = client.put(f"{URL}/order", json={"ids": bad})
        assert r.status_code == 409 and r.json()["code"] == "STALE_ORDER", bad
    assert [i["id"] for i in client.get(URL).json()["items"]] == [c, a, b, d]
    other = new_timeline(client, SPACE, "다른")
    assert client.put(f"{other}/order", json={"ids": [a]}).status_code == 409  # 다른 타임라인의 일정
    login(client, "kim")  # 일정을 넣을 수 있는 사람이면 남이 넣은 일정의 순서도 바꾼다
    assert client.put(f"{URL}/order", json={"ids": [d, c, b, a]}).status_code == 200
    conn = connect(settings.db_path)
    log = conn.execute("SELECT detail_json FROM audit_logs WHERE action = 'timeline.reorder' ORDER BY id").fetchall()
    conn.close()
    assert len(log) == 2 and '"items": 4' in log[-1][0]


def test_reorder_migration_keeps_date_order(w):
    """schema_057 — 이미 있던 일정은 그때 보이던 순서(시작일 → 종료일 → 번호)로 번호를 받는다."""
    client, _, settings = w
    ids = [client.post(f"{URL}/items", json=item(title=t, start_date=s, end_date=e)).json()["id"]
           for t, s, e in (("늦음", "2026-12-05", "2026-12-06"), ("빠름", "2026-12-01", "2026-12-09"), ("빠름짧음", "2026-12-01", "2026-12-02"))]
    from pathlib import Path
    import app
    sql = (Path(app.__file__).parent / "schema_057.sql").read_text()
    update = next(x for x in sql.split(";") if "UPDATE timeline_items" in x)
    conn = connect(settings.db_path)
    conn.execute("UPDATE timeline_items SET position = 0")
    conn.execute(update)
    conn.commit()
    conn.close()
    assert [i["id"] for i in client.get(URL).json()["items"]] == [ids[2], ids[1], ids[0]]


def test_personal_space_is_private(w):
    client, _, settings = w
    login(client, "kim")
    pid = client.post("/api/projects/personal", json={}).json()["id"]
    url = new_timeline(client, f"/api/projects/{pid}/timelines")
    iid = client.post(f"{url}/items", json=item()).json()["id"]
    add_user(settings, "lee")
    login(client, "lee")
    assert client.get(url).status_code == 404
    login(client, "chief")  # primary-owner 는 읽기만
    data = client.get(url).json()
    assert data["can_create"] is False and data["items"][0]["can_edit"] is False
    assert client.post(f"{url}/items", json=item()).status_code == 403
    assert client.put(f"{url}/items/{iid}", json=item()).status_code == 403
    assert client.put(f"{url}/order", json={"ids": [iid]}).status_code == 403


def test_item_belongs_to_its_space(w):
    client, _, _ = w
    iid = client.post(f"{URL}/items", json=item()).json()["id"]
    other = client.post("/api/projects", json={"name": "다른 스페이스"}).json()["id"]
    assert client.put(f"/api/projects/{other}/timelines/1/items/{iid}", json=item()).status_code == 404
    other_tl = new_timeline(client, f"/api/projects/{other}/timelines")
    assert client.put(f"{other_tl}/items/{iid}", json=item()).status_code == 404  # 다른 타임라인


def test_space_delete_removes_items(w):
    client, _, settings = w
    pid = client.post("/api/projects", json={"name": "지울 스페이스"}).json()["id"]
    tl = new_timeline(client, f"/api/projects/{pid}/timelines")
    client.post(f"{tl}/items", json=item())
    r = client.request("DELETE", f"/api/projects/{pid}", json={"confirm_name": "지울 스페이스"})
    assert r.status_code == 200, r.text
    conn = connect(settings.db_path)
    assert conn.execute("SELECT COUNT(*) FROM timeline_items WHERE project_id = ?", (pid,)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM timelines WHERE project_id = ?", (pid,)).fetchone()[0] == 0
    conn.close()


# ---------- 문서 ----------

def _zip(entries: dict[str, bytes]) -> bytes:
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for k, v in entries.items():
            z.writestr(k, v)
    return buf.getvalue()


DOCX = _zip({"[Content_Types].xml": b"<Types/>", "word/document.xml": b"<w:document/>"})
DOCM = _zip({"[Content_Types].xml": b"<Types><Override ContentType='application/vnd.ms-word.document.macroEnabled.main+xml'/></Types>",
             "word/document.xml": b"<w:document/>"})
HWPX = _zip({"mimetype": b"application/hwp+zip", "Contents/section0.xml": b"<x/>"})


def up(client, iid, name, data, url=URL):
    return client.post(f"{url}/items/{iid}/files", files={"file": (name, data, "application/octet-stream")})


def test_files_upload_list_download_delete(w):
    from tests.test_images import png_bytes
    client, _, settings = w
    iid = client.post(f"{URL}/items", json=item()).json()["id"]
    ok = {"계획서.pdf": b"%PDF-1.7\n...", "설계.docx": DOCX, "보고.hwpx": HWPX, "메모.txt": "가나다".encode(), "그림.png": png_bytes()}
    ids = {}
    for name, data in ok.items():
        r = up(client, iid, name, data)
        assert r.status_code == 200, (name, r.text)
        ids[name] = r.json()["id"]
    files = client.get(URL).json()["items"][0]["files"]
    assert [f["name"] for f in files] == list(ok)
    r = client.get(f"{URL}/items/{iid}/files/{ids['설계.docx']}")
    assert r.status_code == 200 and r.content == DOCX
    assert r.headers["content-disposition"].startswith("attachment")
    assert client.delete(f"{URL}/items/{iid}/files/{ids['메모.txt']}").status_code == 200
    assert len(client.get(URL).json()["items"][0]["files"]) == 4
    stored = list((settings.uploads_dir / "spaces" / "1" / "timeline").iterdir())
    assert len(stored) == 4
    assert all(f.read_bytes().startswith(b"WKF2") for f in stored)  # 디스크에는 암호문 (file_store)
    # 일정을 지우면 문서도 지운다
    assert client.delete(f"{URL}/items/{iid}").status_code == 200
    assert not (settings.uploads_dir / "spaces" / "1" / "timeline").exists()


@pytest.mark.parametrize("name,data", [
    ("macro.docx", DOCM),                 # 매크로
    ("a.docm", DOCX),                     # 받지 않는 확장자
    ("가짜.pdf", DOCX),                   # 확장자와 내용이 다름
    ("가짜.docx", b"%PDF-1.7"),
    ("가짜.hwp", b"HWP Document File"),    # OLE 가 아님
    ("run.exe", b"MZ\x90\x00"),
    ("바이너리.txt", b"abc\x00def"),
    ("noext", b"hello"),
    ("가짜.zip", b"not a zip"),                        # zip 이 아님
    ("묶음.zip", _zip({"bin/setup.exe": b"x"})),        # 안에 실행 파일 이름 (2026-12-17)
    ("묶음2.zip", _zip({"tool.dat": b"MZ\x90\x00x"})),  # 안에 실행 파일 내용
    ("메모.txt", b"#!/bin/sh\nrm -rf ~\n"),              # 확장자를 바꾼 스크립트 — 글자로 읽혀도 머리로 막는다
    ("readme.md", b"#!/usr/bin/env python3\nprint(1)\n"),
    ("보고.docx", _zip({"[Content_Types].xml": b"<Types/>", "word/document.xml": b"<w:document/>", "word/embeddings/x.exe": b"MZ\x90\x00"})),
])
def test_files_reject_bad_types(w, name, data):
    client, _, _ = w
    iid = client.post(f"{URL}/items", json=item()).json()["id"]
    assert up(client, iid, name, data).status_code == 415


@pytest.mark.parametrize("name", ["report.pdf", "notes.txt", "photo.png", "a.docx", "a.zip"])
def test_files_reject_renamed_executable(w, name):
    """실행 파일의 확장자를 바꿔 올려도 내용 머리(MZ)로 막는다 — 종류 판정보다 먼저 실행 파일 판정"""
    client, _, _ = w
    iid = client.post(f"{URL}/items", json=item()).json()["id"]
    r = up(client, iid, name, b"MZ\x90\x00" + b"\x00" * 200)
    assert r.status_code == 415 and r.json()["code"] == "EXECUTABLE_NOT_ALLOWED"


def test_files_permissions_and_tamper(w):
    client, _, settings = w
    iid = client.post(f"{URL}/items", json=item()).json()["id"]
    fid = up(client, iid, "a.pdf", b"%PDF-1.7").json()["id"]
    login(client, "kim")
    assert up(client, iid, "b.pdf", b"%PDF-1.7").status_code == 403  # 남의 일정
    assert client.delete(f"{URL}/items/{iid}/files/{fid}").status_code == 403
    assert client.get(f"{URL}/items/{iid}/files/{fid}").status_code == 200  # 볼 수 있으면 내려받는다
    (f,) = (settings.uploads_dir / "spaces" / "1" / "timeline").iterdir()
    f.write_bytes(b"%PDF-changed")
    assert client.get(f"{URL}/items/{iid}/files/{fid}").status_code == 409


def test_orphan_cleanup_keeps_timeline_files(w):
    from datetime import datetime, timezone
    from app import trash
    client, _, settings = w
    iid = client.post(f"{URL}/items", json=item()).json()["id"]
    up(client, iid, "a.pdf", b"%PDF-1.7")
    conn = connect(settings.db_path)
    assert trash.orphan_files(conn, settings.uploads_dir, datetime(2999, 1, 1, tzinfo=timezone.utc)) == []
    conn.close()


# ---------- 타임라인 여러 개 ----------

def test_many_timelines_names_and_delete(w):
    client, _, settings = w
    second = new_timeline(client, SPACE, "2단계")
    assert client.post(SPACE, json={"name": "일정"}).status_code == 409  # 같은 이름
    assert client.post(SPACE, json={"name": "  "}).status_code == 400
    client.post(f"{URL}/items", json=item(title="1단계 일"))
    iid = client.post(f"{second}/items", json=item(title="2단계 일")).json()["id"]
    up(client, iid, "a.pdf", b"%PDF-1.7", url=second)
    assert [i["title"] for i in client.get(second).json()["items"]] == ["2단계 일"]  # 타임라인마다 따로
    listed = client.get(SPACE).json()
    assert [(t["name"], t["items"]) for t in listed["timelines"]] == [("일정", 1), ("2단계", 1)] and listed["can_create"]
    assert client.patch(second, json={"name": "일정"}).status_code == 409
    assert client.patch(second, json={"name": "개발 단계"}).status_code == 200
    assert client.get(second).json()["name"] == "개발 단계"
    r = client.delete(second)
    assert r.status_code == 200 and r.json()["items"] == 1
    assert client.get(second).status_code == 404
    assert not (settings.uploads_dir / "spaces" / "1" / "timeline").exists()  # 문서도 지운다
    assert [t["name"] for t in client.get(SPACE).json()["timelines"]] == ["일정"]


def test_timeline_edit_permission(w):
    client, _, _ = w
    login(client, "kim")
    mine = new_timeline(client, SPACE, "김의 타임라인")
    assert client.patch(URL, json={"name": "바꿈"}).status_code == 403  # 관리자가 만든 것
    assert client.delete(URL).status_code == 403
    rows = {t["name"]: t["can_edit"] for t in client.get(SPACE).json()["timelines"]}
    assert rows == {"일정": False, "김의 타임라인": True}
    assert client.patch(mine, json={"name": "김 2"}).status_code == 200
    login(client, "chief")
    assert client.delete(mine).status_code == 200


def test_sub_timelines(w):
    """하위 타임라인 (2026-12-03) — 부모는 같은 스페이스, 단계 상한, 하위가 있으면 못 지운다"""
    from app.policy import TIMELINE_DEPTH_MAX
    client, _, _ = w
    r = client.post(SPACE, json={"name": "하위 1", "parent_id": 1})
    assert r.status_code == 200
    child = f"{SPACE}/{r.json()['id']}"
    rows = {t["name"]: t["parent_id"] for t in client.get(SPACE).json()["timelines"]}
    assert rows == {"일정": None, "하위 1": 1}
    got = client.get(child).json()
    assert got["parents"] == [{"id": 1, "name": "일정"}] and got["children"] == 0
    assert client.get(URL).json()["children"] == 1
    assert client.post(SPACE, json={"name": "없는 부모", "parent_id": 999}).status_code == 404
    assert client.post(SPACE, json={"name": "하위 1"}).status_code == 409  # 이름은 스페이스 안에서 겹치지 않는다
    # 단계 상한 — 맨 위가 1단계
    parent = int(child.rsplit("/", 1)[1])
    for n in range(3, TIMELINE_DEPTH_MAX + 1):
        parent = client.post(SPACE, json={"name": f"{n}단계", "parent_id": parent}).json()["id"]
    r = client.post(SPACE, json={"name": "너무 깊음", "parent_id": parent})
    assert r.status_code == 409 and r.json()["code"] == "TOO_DEEP"
    # 하위가 있으면 못 지운다 — 맨 아래부터 지우면 된다
    r = client.delete(URL)
    assert r.status_code == 409 and r.json()["code"] == "HAS_CHILDREN"
    ids = [t["id"] for t in client.get(SPACE).json()["timelines"] if t["parent_id"] is not None]
    for tid in reversed(ids):
        assert client.delete(f"{SPACE}/{tid}").status_code == 200
    assert client.delete(URL).status_code == 200


def test_sub_timeline_parent_must_be_same_space(w):
    client, _, _ = w
    other = client.post("/api/projects", json={"name": "다른 스페이스"}).json()["id"]
    r = client.post(f"/api/projects/{other}/timelines", json={"name": "남의 하위", "parent_id": 1})
    assert r.status_code == 404


def test_space_delete_removes_sub_timelines(w):
    client, _, settings = w
    client.post(SPACE, json={"name": "하위", "parent_id": 1})
    other = client.post("/api/projects", json={"name": "지울 스페이스"}).json()["id"]
    sp = f"/api/projects/{other}/timelines"
    top = client.post(sp, json={"name": "위"}).json()["id"]
    client.post(sp, json={"name": "아래", "parent_id": top})
    r = client.request("DELETE", f"/api/projects/{other}", json={"confirm_name": "지울 스페이스"})
    assert r.status_code == 200, r.text
    conn = connect(settings.db_path)
    assert conn.execute("SELECT COUNT(*) FROM timelines WHERE project_id = ?", (other,)).fetchone()[0] == 0
    conn.close()


def test_export_log(w):
    """전달용 내보내기 기록 (2026-12-03) — 이 스페이스의 타임라인만, 이름 없이 번호 · 형식 · 문서 수"""
    client, _, settings = w
    ok = client.post(f"{SPACE}/export-log", json={"timeline_ids": [1], "format": "html", "layout": "per-page", "files": 3})
    assert ok.status_code == 200
    assert client.post(f"{SPACE}/export-log", json={"timeline_ids": [999], "format": "html", "layout": "single"}).status_code == 404
    assert client.post(f"{SPACE}/export-log", json={"timeline_ids": [], "format": "html", "layout": "single"}).status_code == 400
    assert client.post(f"{SPACE}/export-log", json={"timeline_ids": [1], "format": "exe", "layout": "single"}).status_code == 400
    conn = connect(settings.db_path)
    rows = conn.execute("SELECT detail_json FROM audit_logs WHERE action = 'timeline.export'").fetchall()
    conn.close()
    assert len(rows) == 1 and '"files": 3' in rows[0][0] and '"timeline_ids": [1]' in rows[0][0] and "일정" not in rows[0][0]


def test_list_upcoming(w):
    """왼쪽 메뉴의 곧 시작 수 (2026-12-03) — 오늘(한국 날짜)부터 N일 뒤까지 시작하는, 끝나지 않은 일정"""
    from datetime import date, timedelta

    from app.policy import TIMELINE_UPCOMING_DAYS
    client, _, _ = w
    today = date.fromisoformat(client.get(URL).json()["today"])

    def add(days: int, status: str = "planned"):
        d = (today + timedelta(days=days)).isoformat()
        assert client.post(f"{URL}/items", json=item(start_date=d, end_date=d, status=status)).status_code == 200

    add(0)                                  # 오늘 — 센다
    add(TIMELINE_UPCOMING_DAYS)             # 마지막 날 — 센다
    add(3, "done")                          # 끝남 — 뺀다
    add(-1, "in_progress")                  # 이미 시작 — 뺀다
    add(TIMELINE_UPCOMING_DAYS + 1)         # 기간 밖 — 뺀다
    data = client.get(SPACE).json()
    assert data["upcoming_days"] == TIMELINE_UPCOMING_DAYS
    assert [(t["items"], t["upcoming"]) for t in data["timelines"]] == [(5, 2)]


# ---- 한글 매크로 거부 (2026-12-08 보안 점검 F6 · F17) ----

class _FakeOle:
    """olefile 은 쓰기를 못 해 진짜 .hwp 를 만들 수 없다 — 판정에 쓰는 세 메서드만 흉내 낸다"""

    def __init__(self, entries, props=0):
        self.entries, self.props = entries, props

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def exists(self, name):
        return name == "FileHeader"

    def openstream(self, name):
        import io
        return io.BytesIO(b"HWP Document File".ljust(32, b"\0") + (5).to_bytes(4, "little") + self.props.to_bytes(4, "little"))

    def listdir(self, streams=True, storages=False):
        return self.entries


@pytest.mark.parametrize("entries,props,ok", [
    ([["FileHeader"], ["BodyText", "Section0"]], 0, True),
    ([["FileHeader"], ["Scripts", "DefaultJScript"], ["Scripts", "JScriptVersion"]], 0, False),   # 매크로 저장소
    ([["FileHeader"], ["scripts"]], 0, False),                                                     # 대소문자 무시
    ([["FileHeader"], ["BodyText", "Section0"]], 0x08, False),                                     # '스크립트 저장' 비트
    ([["FileHeader"], ["BodyText", "Section0"]], 0x01, True),                                      # 압축 비트만은 괜찮다
])
def test_hwp_with_script_macro_rejected(monkeypatch, entries, props, ok):
    from app import doc_types
    monkeypatch.setattr(doc_types.olefile, "isOleFile", lambda data=None: True)
    monkeypatch.setattr(doc_types.olefile, "OleFileIO", lambda f: _FakeOle(entries, props))
    assert doc_types._is_hwp(b"\0" * 600) is ok


def test_hwpx_with_scripts_folder_rejected():
    from app import doc_types
    bad = _zip({"mimetype": b"application/hwp+zip", "Contents/section0.xml": b"<x/>", "Scripts/headerScripts": b"x"})
    assert doc_types._zip_kind(HWPX) == "hwpx"
    assert doc_types._zip_kind(bad) is None
    with pytest.raises(Exception):
        doc_types.detect(bad, "보고.hwpx")


def test_files_accept_zip(w):
    """일정 문서에도 zip 을 올린다 (2026-12-17) — 실행 파일이 없으면 받고, 내려받기는 attachment"""
    client, _, _ = w
    iid = client.post(f"{URL}/items", json=item()).json()["id"]
    data = _zip({"docs/readme.txt": b"hello", "img/a.txt": b"x"})
    r = up(client, iid, "자료.zip", data)
    assert r.status_code == 200, r.text
    f = next(x for x in client.get(URL).json()["items"][0]["files"] if x["name"] == "자료.zip")
    got = client.get(f"{URL}/items/{iid}/files/{f['id']}")
    assert got.status_code == 200 and got.content == data and got.headers["content-disposition"].startswith("attachment")


def test_doc_type_groups_can_be_turned_off(w):
    """관리자가 형식 묶음을 끄면 그 형식은 고르기 칸에서 빠지고 서버도 받지 않는다 (2026-12-17). 다시 켜면 받는다"""
    client, _, _ = w
    iid = client.post(f"{URL}/items", json=item()).json()["id"]
    eml = b"From: a@example.com\r\nSubject: hi\r\n\r\nbody\r\n"
    assert ".eml" in client.get(URL).json()["file_accept"].split(",")
    assert client.put("/api/admin/settings/doc_type_mail", json={"value": "off"}).status_code == 200
    accept = client.get(URL).json()["file_accept"].split(",")
    assert ".eml" not in accept and ".msg" not in accept and ".pdf" in accept
    r = up(client, iid, "회의.eml", eml)
    assert r.status_code == 415 and r.json()["code"] == "UNSUPPORTED_FILE"
    assert up(client, iid, "메모.txt", b"hello").status_code == 200  # 다른 묶음은 그대로
    client.put("/api/admin/settings/doc_type_mail", json={"value": "on"})
    assert up(client, iid, "회의.eml", eml).status_code == 200


def test_upload_after_item_deleted_is_404(w, monkeypatch):
    """올리는 사이 일정이 지워지면 404 — 파일도 남기지 않는다 (2026-12-28)"""
    from app import doc_types
    client, _, settings = w
    iid = client.post(f"{URL}/items", json=item()).json()["id"]

    def detect(*a):
        assert client.delete(f"{URL}/items/{iid}").status_code == 200
        return "txt", "text/plain"
    monkeypatch.setattr(doc_types, "detect", detect)
    assert up(client, iid, "a.txt", b"hi").status_code == 404
    assert not [f for f in settings.uploads_dir.rglob("*") if f.is_file()]
