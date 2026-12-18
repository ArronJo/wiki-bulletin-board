"""페이지 댓글 — 쓰기 · 고치기 · 지우기 권한, 입력 검사, 개인 스페이스, 페이지 삭제와의 관계."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from datetime import timedelta

from app import trash
from app.auth_api import LOCKED_MESSAGE
from app.db import connect
from app.policy import COMMENT_MAX_CHARS
from tests.helpers import add_user, export_bytes, login, new_page, run_import, setup_with_member


def _url(pid: int) -> str:
    return f"/api/pages/{pid}/comments"


def _audit(settings, prefix: str = "comment.") -> list[tuple[str, str]]:
    conn = connect(settings.db_path)
    rows = [(r[0], r[1]) for r in conn.execute(
        "SELECT action, detail_json FROM audit_logs WHERE action LIKE ? ORDER BY id", (prefix + "%",))]
    conn.close()
    return rows


def test_author_can_create_edit_delete_and_audit_has_no_body(env):
    client, _, settings = setup_with_member(env)
    pid = new_page(client, "글")
    login(client, "kim")
    r = client.post(_url(pid), json={"body": "  비밀 내용\r\n둘째 줄  "})
    assert r.status_code == 200, r.text
    c = r.json()
    assert c["body"] == "비밀 내용\n둘째 줄" and c["can_edit"] and c["can_delete"] and c["updated_at"] is None

    r = client.put(f"/api/comments/{c['id']}", json={"body": "고친 내용"})
    assert r.status_code == 200 and r.json()["body"] == "고친 내용" and r.json()["updated_at"]

    listed = client.get(_url(pid)).json()
    assert [x["body"] for x in listed["items"]] == ["고친 내용"]
    assert listed["can_comment"] and listed["max_chars"] == COMMENT_MAX_CHARS

    assert client.delete(f"/api/comments/{c['id']}").status_code == 200
    assert client.get(_url(pid)).json()["items"] == []
    logs = _audit(settings)
    assert [a for a, _ in logs] == ["comment.create", "comment.update", "comment.delete"]
    assert all("내용" not in d for _, d in logs)


def test_only_author_edits_and_admin_can_delete(env):
    client, _, settings = setup_with_member(env)
    add_user(settings, "lee")
    pid = new_page(client, "글")
    login(client, "kim")
    cid = client.post(_url(pid), json={"body": "kim 의 댓글"}).json()["id"]

    login(client, "lee")
    seen = client.get(_url(pid)).json()["items"][0]
    assert not seen["can_edit"] and not seen["can_delete"]
    assert client.put(f"/api/comments/{cid}", json={"body": "가로채기"}).status_code == 403
    assert client.delete(f"/api/comments/{cid}").status_code == 403

    login(client, "chief")
    seen = client.get(_url(pid)).json()["items"][0]
    assert not seen["can_edit"] and seen["can_delete"]
    assert client.put(f"/api/comments/{cid}", json={"body": "관리자 수정"}).status_code == 403
    assert client.delete(f"/api/comments/{cid}").status_code == 200


def test_rejects_invalid_body(env):
    client, _, _ = setup_with_member(env)
    pid = new_page(client, "글")
    for bad in ("", "   \n ", "x" * (COMMENT_MAX_CHARS + 1), "제어\x07문자"):
        assert client.post(_url(pid), json={"body": bad}).status_code == 400
    assert client.post(_url(pid), json={"body": "x" * COMMENT_MAX_CHARS}).status_code == 200
    assert client.post(_url(99999), json={"body": "없는 글"}).status_code == 404
    assert client.put("/api/comments/99999", json={"body": "없음"}).status_code == 404


def test_personal_space_is_hidden_and_read_only_for_primary_owner(env):
    client, _, settings = setup_with_member(env)
    add_user(settings, "lee")
    login(client, "kim")
    project = client.post("/api/projects/personal", json={}).json()["id"]
    pid = new_page(client, "kim 메모", project_id=project)
    cid = client.post(_url(pid), json={"body": "개인 댓글"}).json()["id"]

    login(client, "lee")
    assert client.get(_url(pid)).status_code == 404
    assert client.post(_url(pid), json={"body": "침입"}).status_code == 404
    assert client.delete(f"/api/comments/{cid}").status_code == 404

    login(client, "chief")
    listed = client.get(_url(pid)).json()
    assert not listed["can_comment"] and not listed["items"][0]["can_delete"]
    assert client.post(_url(pid), json={"body": "관리자"}).status_code == 403
    assert client.delete(f"/api/comments/{cid}").status_code == 403
    assert [a for a, _ in _audit(settings, "comment.view")] == ["comment.view_private"]


def test_others_can_reply_one_level_only(env):
    client, _, settings = setup_with_member(env)
    pid, other = new_page(client, "글"), new_page(client, "다른 글")
    root = client.post(_url(pid), json={"body": "원 댓글"}).json()["id"]
    login(client, "kim")
    r = client.post(_url(pid), json={"body": "kim 의 답글", "parent_id": root})
    assert r.status_code == 200 and r.json()["parent_id"] == root
    reply = r.json()["id"]

    listed = client.get(_url(pid)).json()
    assert listed["total"] == 2 and len(listed["items"]) == 1
    assert [x["body"] for x in listed["items"][0]["replies"]] == ["kim 의 답글"]
    assert client.post(_url(pid), json={"body": "답글의 답글", "parent_id": reply}).status_code == 400
    assert client.post(_url(other), json={"body": "다른 페이지", "parent_id": root}).status_code == 404
    assert client.post(_url(pid), json={"body": "없는 부모", "parent_id": 99999}).status_code == 404


def test_deleting_parent_keeps_replies_then_cleans_up(env):
    client, _, settings = setup_with_member(env)
    pid = new_page(client, "글")
    root = client.post(_url(pid), json={"body": "지울 원문"}).json()["id"]
    login(client, "kim")
    reply = client.post(_url(pid), json={"body": "남는 답글", "parent_id": root}).json()["id"]

    login(client, "chief")
    assert client.delete(f"/api/comments/{root}").status_code == 200
    listed = client.get(_url(pid)).json()
    top = listed["items"][0]
    assert listed["total"] == 1 and top["deleted"] and top["body"] == "" and top["author"] is None
    assert not top["can_edit"] and not top["can_delete"] and top["replies"][0]["body"] == "남는 답글"
    conn = connect(settings.db_path)
    assert conn.execute("SELECT body FROM page_comments WHERE id = ?", (root,)).fetchone()[0] == ""  # 원문이 DB 에도 남지 않는다
    conn.close()
    assert client.put(f"/api/comments/{root}", json={"body": "되살리기"}).status_code == 404
    assert client.delete(f"/api/comments/{root}").status_code == 404
    assert client.post(_url(pid), json={"body": "지운 댓글에 답글", "parent_id": root}).status_code == 404

    login(client, "kim")
    assert client.delete(f"/api/comments/{reply}").status_code == 200
    listed = client.get(_url(pid)).json()
    assert listed["items"] == [] and listed["total"] == 0


def _unzip(data: bytes) -> tuple[str, dict[str, bytes]]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = [n for n in z.namelist() if not n.endswith("/")]
        folder = next(n.split("/")[1] for n in names if n.endswith("/manifest.json"))
        return folder, {n.split("/", 2)[2]: z.read(n) for n in names}


def _zip(folder: str, files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for n, b in files.items():
            z.writestr(f"top/{folder}/{n}", b)
    return out.getvalue()


def _reseal(files: dict[str, bytes]) -> dict[str, bytes]:
    m = json.loads(files["manifest.json"])
    m["files"] = {n: {"sha256": hashlib.sha256(b).hexdigest(), "bytes": len(b)} for n, b in files.items() if n != "manifest.json"}
    return files | {"manifest.json": json.dumps(m).encode()}


def test_comments_move_with_project_export_and_import(env):
    client, _, settings = setup_with_member(env)
    project = client.post("/api/projects", json={"name": "원본"}).json()["id"]
    pid = new_page(client, "글", project_id=project)
    root = client.post(_url(pid), json={"body": "지워질 원문"}).json()["id"]
    login(client, "kim")
    client.post(_url(pid), json={"body": "kim 의 답글", "parent_id": root})
    login(client, "chief")
    other = client.post(_url(pid), json={"body": "둘째 줄\n댓글"}).json()["id"]
    client.put(f"/api/comments/{other}", json={"body": "고친 댓글"})
    client.delete(f"/api/comments/{root}")

    data = export_bytes(client, project)
    folder, files = _unzip(data)
    assert b"\xec\xa7\x80\xec\x9b\x8c\xec\xa7\x88" not in files["page_comments.jsonl"]  # 지운 원문은 파일에도 없다
    assert json.loads(files["manifest.json"])["rows"]["page_comments"] == 3
    r = run_import(client, [{"folder": folder, "mode": "new", "name": "사본"}], archive=data)
    assert r.status_code == 200, r.text
    made = r.json()["projects"][0]
    assert made["comments"] == 3
    conn = connect(settings.db_path)
    new_pid = conn.execute("SELECT id FROM pages WHERE project_id = ?", (made["project_id"],)).fetchone()[0]
    conn.close()
    listed = client.get(_url(new_pid)).json()
    assert listed["total"] == 2 and listed["items"][0]["deleted"]
    reply = listed["items"][0]["replies"][0]
    assert reply["body"] == "kim 의 답글" and reply["author"]["name"] == "관리자" and reply["source_author"] == "kim"  # D-67
    assert listed["items"][1]["body"] == "고친 댓글" and listed["items"][1]["updated_at"]


def test_import_accepts_old_export_and_rejects_bad_comments(env):
    client, _, _ = setup_with_member(env)
    project = client.post("/api/projects", json={"name": "원본"}).json()["id"]
    pid = new_page(client, "글", project_id=project)
    client.post(_url(pid), json={"body": "댓글"})
    folder, files = _unzip(export_bytes(client, project))

    old = _reseal({k: v for k, v in files.items() if k != "page_comments.jsonl"})
    r = run_import(client, [{"folder": folder, "mode": "new", "name": "예전 형식"}], archive=_zip(folder, old))
    assert r.status_code == 200 and r.json()["projects"][0]["comments"] == 0

    row = json.loads(files["page_comments.jsonl"])
    for bad in ({"page_id": 99999}, {"parent_id": 99999}, {"body": ""}, {"body": "제어\x07"}, {"deleted_at": "2026-11-21T00:00:00Z"}):
        broken = _reseal(files | {"page_comments.jsonl": (json.dumps(row | bad) + "\n").encode()})
        r = run_import(client, [{"folder": folder, "mode": "new", "name": "거부"}], archive=_zip(folder, broken))
        assert r.status_code == 400, bad


def test_locked_message_does_not_promise_time_based_unlock():
    assert "관리자" in LOCKED_MESSAGE and "잠시 뒤" not in LOCKED_MESSAGE


def test_trash_hides_restore_keeps_and_purge_removes(env):
    client, clock, settings = setup_with_member(env)
    pid = new_page(client, "글")
    cid = client.post(_url(pid), json={"body": "남는 댓글"}).json()["id"]
    assert client.delete(f"/api/pages/{pid}").status_code == 200
    assert client.get(_url(pid)).status_code == 404
    assert client.put(f"/api/comments/{cid}", json={"body": "휴지통"}).status_code == 404

    conn = connect(settings.db_path)
    assert conn.execute("SELECT COUNT(*) FROM page_comments").fetchone()[0] == 1
    at = clock() + timedelta(days=1)
    assert trash.purge_expired(conn, settings.uploads_dir, at, at)
    assert conn.execute("SELECT COUNT(*) FROM page_comments").fetchone()[0] == 0
    conn.close()


def test_comment_rate_and_list_are_bounded(env, monkeypatch):
    """한 사람이 1분에 쓸 수 있는 댓글 수와 목록에 넣는 수에 상한이 있다 (6차 F40)"""
    from app import comments_api
    monkeypatch.setattr(comments_api, "COMMENT_USER_PER_MINUTE", 3)
    monkeypatch.setattr(comments_api, "COMMENT_LIST_MAX", 2)
    client, clock, _ = setup_with_member(env)
    pid = new_page(client, "글")
    for i in range(3):
        assert client.post(_url(pid), json={"body": f"댓글{i}"}).status_code == 200
    r = client.post(_url(pid), json={"body": "넷째"})
    assert r.status_code == 429 and r.json()["code"] == "COMMENT_LIMIT"
    clock.advance(seconds=61)
    assert client.post(_url(pid), json={"body": "넷째"}).status_code == 200
    assert [x["body"] for x in client.get(_url(pid)).json()["items"]] == ["댓글2", "넷째"]  # 최근 것만, 오래된 것부터
