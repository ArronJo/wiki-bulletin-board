"""개인 스페이스 (FR-145) — 주인과 primary-owner 만 본다. primary-owner 는 읽기만, 볼 때 감사 로그.

다른 사람에게는 페이지를 내주는 모든 길(단건 · 트리 · 검색 · 최근 · 목록 · 이미지 · 동시 편집 · 휴지통 ·
사용자별 글 · 내보내기)에서 없는 것과 같아야 한다.
"""

from __future__ import annotations

import json

import io

import pytest
from PIL import Image

from app import collab_sig
from app.db import connect
from tests.conftest import ORIGIN
from tests.helpers import add_user, doc, login, new_page, setup_with_member


def _png() -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(b, "PNG")
    return b.getvalue()


def _save(client, pid, title, text):
    v = client.get(f"/api/pages/{pid}").json()["version_no"]
    r = client.put(f"/api/pages/{pid}", json={"base_version_no": v, "title": title, "body": doc(text)})
    assert r.status_code == 200, r.text


@pytest.fixture
def w(env):
    """kim(member) 의 개인 스페이스에 '비밀 메모' 한 장 + 이미지. lee(member) · boss(owner) 는 남, admin 은 primary-owner."""
    client, clock, settings = setup_with_member(env)
    add_user(settings, "lee")
    add_user(settings, "boss", role="owner")
    login(client, "kim")
    r = client.post("/api/projects/personal", json={})
    assert r.status_code == 200, r.text
    space = r.json()["id"]
    pid = new_page(client, "비밀 메모", project_id=space)
    _save(client, pid, "비밀 메모", "아무도 몰라야 하는 내용")
    img = client.post(f"/api/pages/{pid}/images", files={"file": ("a.png", _png(), "image/png")}).json()["url"]
    return client, settings, space, pid, img


def _others(client):
    for who in ("lee", "boss"):
        login(client, who)
        yield who


def test_one_per_person_and_owner_sees_it(w):
    client, _, space, pid, _ = w
    assert client.post("/api/projects/personal", json={}).json()["code"] == "PERSONAL_EXISTS"
    mine = [p for p in client.get("/api/projects").json()["projects"] if p["id"] == space][0]
    assert mine["personal"] == {"mine": True} and mine["can_admin"] is True and mine["name"] == "kim의 스페이스"
    p = client.get(f"/api/pages/{pid}").json()
    assert p["can_edit"] and p["project"]["personal"] is True
    assert any(h["id"] == pid for h in client.get("/api/search", params={"q": "몰라야"}).json()["results"])
    assert client.patch(f"/api/projects/{space}", json={"name": "내 메모장"}).status_code == 200  # member 도 내 것은 관리


def test_invisible_to_everyone_else(w):
    client, settings, space, pid, img = w
    secret = settings.collab_key_path.read_text().strip()
    for who in _others(client):
        assert client.get(f"/api/pages/{pid}").status_code == 404, who
        assert client.get(f"/api/pages/{pid}/versions").status_code == 404
        assert client.get(f"/api/projects/{space}").status_code == 404
        assert all(p["id"] != space for p in client.get("/api/projects").json()["projects"])
        assert all(t["id"] != pid for t in client.get("/api/pages/tree").json())
        assert client.get("/api/search", params={"q": "몰라야"}).json()["results"] == []
        assert client.get("/api/search", params={"q": "비밀"}).json()["results"] == []  # 짧은 검색어 경로
        assert all(p["id"] != pid for p in client.get("/api/recent/updates").json()["pages"])
        assert client.get(img).status_code == 404
        assert client.post("/api/pages", json={"title": "끼어들기", "project_id": space}).status_code == 404
        assert client.patch(f"/api/projects/{space}", json={"name": "뺏기"}).status_code == 404
        cookie = "; ".join(f"{k}={v}" for k, v in client.cookies.items())
        body = json.dumps({"page_id": pid, "cookie": cookie, "origin": ORIGIN, "host": "testserver"}).encode()
        r = client.post("/internal/collab/auth", content=body,
                        headers={collab_sig.HEADER: collab_sig.sign(secret, "POST", "/internal/collab/auth", body),
                                 "content-type": "application/json"})
        assert r.status_code == 404
    # owner 의 관리 화면에서도
    assert client.get("/api/admin/users").status_code == 200
    kim = [u for u in client.get("/api/admin/users").json() if u["login_id"] == "kim"][0]
    assert kim["page_count"] == 0
    assert client.get(f"/api/admin/users/{kim['id']}/pages").json()["pages"] == []
    r = client.post("/api/projects/export", json={"project_ids": [space]})
    assert r.status_code == 404


def test_primary_owner_reads_only_and_is_audited(w):
    client, settings, space, pid, img = w
    login(client, "chief")
    listed = [p for p in client.get("/api/projects").json()["projects"] if p["id"] == space][0]
    assert listed["personal"] == {"mine": False} and listed["can_admin"] is False
    p = client.get(f"/api/pages/{pid}").json()
    assert p["can_edit"] is False and p["can_delete"] is False and p["can_move"] is False and p["can_duplicate"] is False
    assert client.get(img).status_code == 200
    assert any(t["id"] == pid and t["can_move"] is False for t in client.get("/api/pages/tree").json())
    # 목록에는 나오지 않는다
    assert client.get("/api/search", params={"q": "몰라야"}).json()["results"] == []
    assert all(x["id"] != pid for x in client.get("/api/recent/updates").json()["pages"])
    # 고치지 못한다
    r = client.put(f"/api/pages/{pid}", json={"base_version_no": p["version_no"], "title": "x", "body": doc("x")})
    assert r.status_code == 403
    assert client.post("/api/pages", json={"title": "x", "project_id": space}).status_code == 403
    assert client.delete(f"/api/pages/{pid}").status_code == 403
    assert client.post("/api/admin/pages/bulk-delete", json={"page_ids": [pid]}).status_code == 403
    assert client.patch(f"/api/projects/{space}", json={"name": "x"}).status_code == 403
    assert client.post(f"/api/projects/{space}/editors", json={"user_id": 3}).json()["code"] == "PERSONAL_SPACE"
    conn = connect(settings.db_path)
    views = conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'page.view_private' AND target_id = ?",
                         (str(pid),)).fetchone()[0]
    titles = [d for (d,) in conn.execute("SELECT detail_json FROM audit_logs WHERE detail_json LIKE '%비밀 메모%'")]
    conn.close()
    assert views == 1
    assert titles == []  # 감사 로그(관리자가 본다)에 개인 페이지 제목을 남기지 않는다


def test_no_grants_and_moves_only_my_own_pages(w):
    client, settings, space, pid, _ = w
    lee = connect(settings.db_path).execute("SELECT id FROM users WHERE login_id = 'lee'").fetchone()[0]
    assert client.post(f"/api/pages/{pid}/editors", json={"user_id": lee}).json()["code"] == "PERSONAL_SPACE"
    # 공개 스페이스의 내 글 → 개인 스페이스로 옮길 수 있다. 남의 글이 섞여 있으면 안 된다
    mine = new_page(client, "내 공개 글")
    assert client.post(f"/api/pages/{mine}/move", json={"new_parent_id": None, "new_project_id": space,
                                                         "new_position": 0}).status_code == 200
    root = new_page(client, "공개 부모")
    client.post(f"/api/pages/{root}/editors", json={"user_id": lee})
    login(client, "lee")
    new_page(client, "lee 하위", root)
    login(client, "kim")
    r = client.post(f"/api/pages/{root}/move", json={"new_parent_id": None, "new_project_id": space, "new_position": 0})
    assert r.status_code == 409 and r.json()["code"] == "NOT_ALL_MINE"
    # 내가 쓴 페이지라도 남의 댓글이 달려 있으면 옮기지 않는다 — 그 사람이 자기 댓글을 볼 수도 지울 수도 없게 된다 (보안 점검 2차 F14)
    talked = new_page(client, "댓글 달린 내 글")
    login(client, "lee")
    assert client.post(f"/api/pages/{talked}/comments", json={"body": "lee 의 댓글"}).status_code in (200, 201)
    login(client, "kim")
    r = client.post(f"/api/pages/{talked}/move", json={"new_parent_id": None, "new_project_id": space, "new_position": 0})
    assert r.status_code == 409 and r.json()["code"] == "OTHERS_CONTENT"
    # 내 개인 스페이스에서 공개로 꺼내기는 된다
    assert client.post(f"/api/pages/{mine}/move", json={"new_parent_id": None, "new_project_id": 1,
                                                         "new_position": 0}).status_code == 200
    # 남이 자기 글을 내 개인 스페이스로 밀어 넣지 못한다
    login(client, "lee")
    theirs = new_page(client, "lee 글")
    r = client.post(f"/api/pages/{theirs}/move", json={"new_parent_id": None, "new_project_id": space, "new_position": 0})
    assert r.status_code == 404


def test_trash_only_for_owner_side(w):
    client, _, space, pid, _ = w
    assert client.delete(f"/api/pages/{pid}").status_code == 200
    login(client, "boss")
    assert all(b["pages"][0]["id"] != pid for b in client.get("/api/admin/trash").json())
    login(client, "chief")
    batches = [b for b in client.get("/api/admin/trash").json() if b["pages"][0]["id"] == pid]
    assert len(batches) == 1  # primary-owner 는 복구해 줄 수 있다


def test_personal_name_does_not_clash_with_public(w):
    client, _, space, _, _ = w
    login(client, "chief")
    assert client.post("/api/projects", json={"name": "kim의 스페이스"}).status_code == 200  # 개인 이름이 드러나지 않는다


def test_primary_owner_cannot_change_personal_files_and_views_are_audited(w):
    """남의 개인 스페이스 파일은 primary-owner 도 지우거나 되살리지 못하고, 파일 목록 · 일정을 보면 남는다 (F11 · F12 · F21 · F23)"""
    from tests.helpers import GOOD_PW
    from tests.pwenv import seal
    client, settings, space, pid, img = w
    fid = client.get(f"/api/pages/{pid}/files").json()["files"][0]["id"]
    tl = client.post(f"/api/projects/{space}/timelines", json={"name": "내 일정"}).json()["id"]
    login(client, "chief")
    r = client.get(f"/api/pages/{pid}/files")
    assert r.status_code == 200 and r.json()["can_delete"] is False
    body = {"reason": "정리", "password_envelope": seal(client, "reauth", {"password": GOOD_PW})}
    assert client.post(f"/api/files/{fid}/delete", json=body).status_code == 403
    login(client, "kim")  # 주인이 지운 것을
    assert client.post(f"/api/files/{fid}/delete",
                       json={"reason": "정리", "password_envelope": seal(client, "reauth", {"password": GOOD_PW})}).status_code == 200
    login(client, "chief")  # primary-owner 가 되살리지 못한다
    assert client.post(f"/api/admin/files/{fid}/restore").status_code == 403
    assert client.get(f"/api/projects/{space}/timelines/{tl}").status_code == 200
    conn = connect(settings.db_path)
    acts = [a for (a,) in conn.execute("SELECT action FROM audit_logs WHERE action IN ('file.view_private', 'timeline.view_private')")]
    conn.close()
    assert acts == ["file.view_private", "timeline.view_private"]
    conn = connect(settings.db_path)
    d = conn.execute("SELECT detail_json FROM audit_logs WHERE action = 'file.delete'").fetchone()[0]
    conn.close()
    assert '"personal": true' in d and "a.png" not in d and "정리" not in d  # 이름 · 까닭은 owner 도 읽는 감사 로그에 남기지 않는다 (F16)


def test_personal_views_after_admin_reset_are_recorded_and_shown(env):
    """관리자가 임시 비밀번호를 발급한 뒤 본인 계정으로 개인 스페이스를 연 기록이 남고, 본인이 볼 수 있다 (보안 점검 2차 F17)"""
    from tests.conftest import GOOD_PW
    client, clock, settings = setup_with_member(env)
    login(client, "kim")
    space = client.post("/api/projects/personal", json={}).json()["id"]
    pid = new_page(client, "비밀 메모", project_id=space)
    assert client.get(f"/api/pages/{pid}").status_code == 200
    assert client.get("/api/auth/reset-views").json() == {"reset_at": None, "views": []}  # 초기화 전에는 남기지 않는다
    login(client, "chief")
    kim = next(u for u in client.get("/api/admin/users").json() if u["login_id"] == "kim")
    temp = client.post(f"/api/admin/users/{kim['id']}/reset-password").json()["temp_password"]
    client.cookies.clear()
    assert client.post("/api/auth/login", json={"login_id": "kim", "password": temp}).status_code == 200
    assert client.post("/api/auth/password", json={"current_password": temp, "new_password": "Newpass2@"}).status_code == 200
    assert client.get(f"/api/pages/{pid}").status_code == 200  # 관리자가 kim 인 척 열었다
    r = client.get("/api/auth/reset-views").json()
    assert r["reset_at"] and sum(v["count"] for v in r["views"]) == 1
    conn = connect(settings.db_path)
    detail = conn.execute("SELECT detail_json FROM audit_logs WHERE action = 'page.view_after_reset'").fetchone()[0]
    conn.close()
    assert "비밀 메모" not in detail  # 제목은 남기지 않는다
    # 다시 초기화해도 앞의 열람이 알림에서 빠지지 않는다 (6차 F18)
    first_reset = r["reset_at"]
    login(client, "chief")
    temp = client.post(f"/api/admin/users/{kim['id']}/reset-password").json()["temp_password"]
    client.cookies.clear()
    assert client.post("/api/auth/login", json={"login_id": "kim", "password": temp}).status_code == 200
    assert client.post("/api/auth/password", json={"current_password": temp, "new_password": "Newpass3@"}).status_code == 200
    r = client.get("/api/auth/reset-views").json()
    assert r["reset_at"] == first_reset and sum(v["count"] for v in r["views"]) == 1
    # 타임라인으로 읽은 것도 남긴다 (6차 F31)
    tl = client.post(f"/api/projects/{space}/timelines", json={"name": "일정"}).json()["id"]
    assert client.get(f"/api/projects/{space}/timelines/{tl}").status_code == 200
    assert sum(v["count"] for v in client.get("/api/auth/reset-views").json()["views"]) == 2
    clock.advance(days=15)  # 기간이 지나면 남기지 않고 알리지도 않는다
    client.post("/api/auth/login", json={"login_id": "kim", "password": "Newpass3@"})
    assert client.get("/api/auth/reset-views").json()["reset_at"] is None


def test_personal_space_can_be_renamed_to_a_public_name(w):
    client, _, space, _, _ = w
    login(client, "kim")
    assert client.patch(f"/api/projects/{space}", json={"name": "기본"}).status_code == 200
