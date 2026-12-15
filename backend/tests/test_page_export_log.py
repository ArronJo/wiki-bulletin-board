"""전달용 내보내기 기록 (POST /api/pages/export-log) — 볼 수 있는 페이지만, 감사 로그에 번호 · 형식만."""

from __future__ import annotations

from app.db import connect
from tests.helpers import login, new_page, setup_with_member

URL = "/api/pages/export-log"


def _logs(settings):
    conn = connect(settings.db_path)
    rows = [r[0] for r in conn.execute("SELECT detail_json FROM audit_logs WHERE action = 'page.export' ORDER BY id")]
    conn.close()
    return rows


def test_logs_ids_format_and_count_without_titles(env):
    client, _, settings = setup_with_member(env)
    a = new_page(client, "비밀 제목 A")
    b = new_page(client, "하위 B", parent_id=a)
    r = client.post(URL, json={"page_ids": [a, b, a], "format": "html", "layout": "per-page"})
    assert r.status_code == 200
    logs = _logs(settings)
    assert len(logs) == 1 and '"count": 2' in logs[0] and f'"page_ids": [{a}, {b}]' in logs[0]
    assert "비밀 제목" not in logs[0]  # 제목은 남기지 않는다


def test_rejects_bad_format_empty_and_unseen_pages(env):
    client, _, settings = setup_with_member(env)
    a = new_page(client, "공개")
    assert client.post(URL, json={"page_ids": [a], "format": "exe", "layout": "single"}).status_code == 400
    assert client.post(URL, json={"page_ids": [], "format": "pdf", "layout": "single"}).status_code == 400
    assert client.post(URL, json={"page_ids": [a, 99999], "format": "pdf", "layout": "single"}).status_code == 404
    # 남의 개인 스페이스 페이지 — kim 의 개인 페이지를 다른 사람(chief 아닌 member)이 내보내려 하면 404
    login(client, "kim")
    pid = client.post("/api/projects/personal", json={}).json()["id"]
    mine = new_page(client, "kim 의 메모", project_id=pid)
    assert client.post(URL, json={"page_ids": [mine], "format": "docx", "layout": "single"}).status_code == 200
    from tests.helpers import add_user
    add_user(settings, "lee")
    login(client, "lee")
    assert client.post(URL, json={"page_ids": [mine], "format": "docx", "layout": "single"}).status_code == 404
    assert len(_logs(settings)) == 1  # 거부된 것은 남지 않는다
