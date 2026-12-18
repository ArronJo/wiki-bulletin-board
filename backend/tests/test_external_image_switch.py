"""외부 이미지 켜기/끄기 (FR-150-1)."""

from __future__ import annotations

from app.db import connect
from tests.helpers import login, new_page, setup_with_member

SRC = "https://images.example-cdn.net/a.png"
URL = "/api/admin/settings/external_image"


def _save(client, pid, *srcs, text="본문"):
    p = client.get(f"/api/pages/{pid}").json()
    content = [{"type": "paragraph", "content": [{"type": "text", "text": text}]}] + [{"type": "image", "attrs": {"src": s}} for s in srcs]
    return client.put(f"/api/pages/{pid}", json={"base_version_no": p["version_no"], "title": p["title"], "body": {"type": "doc", "content": content}})


def test_default_off_and_only_admin_changes_with_audit(env):
    client, _, settings = setup_with_member(env)
    assert client.get("/api/features").json()["external_image"] is False  # 기본 꺼짐 (2026-11-26 요청자 지시)
    assert client.get("/api/features").json()["link_preview"] is False  # OG 도 기본 꺼짐
    login(client, "kim")
    assert client.put(URL, json={"value": "on"}).status_code == 403
    login(client, "chief")
    assert client.put(URL, json={"value": "on"}).json()["external_image"] == "on"
    assert client.get("/api/features").json()["external_image"] is True
    assert client.get("/api/features").json()["link_preview"] is False  # 서로 영향 없다
    conn = connect(settings.db_path)
    assert conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'system.setting' AND target_id = 'external_image'").fetchone()[0] == 1
    conn.close()


def test_off_blocks_new_but_keeps_existing(env):
    client, _, _ = setup_with_member(env)
    pid = new_page(client, "외부")
    client.put(URL, json={"value": "on"})  # 기본 꺼짐 — 켠 상태에서 넣어 둔다
    assert _save(client, pid, SRC).status_code == 200
    client.put(URL, json={"value": "off"})
    assert _save(client, pid, SRC, text="다른 내용 고침").status_code == 200  # 있던 이미지는 저장을 막지 않는다
    r = _save(client, pid, SRC, "https://images.example-cdn.net/new.png")
    assert r.status_code == 409 and r.json()["code"] == "EXTERNAL_IMAGE_OFF"
    assert _save(client, pid, text="외부 이미지 뺌").status_code == 200
    assert _save(client, pid, SRC).status_code == 409  # 뺀 뒤 다시 넣는 것도 새로 넣는 것이다
    client.put(URL, json={"value": "on"})
    assert _save(client, pid, SRC).status_code == 200


def test_external_image_resolving_to_internal_address_is_refused(env, monkeypatch):
    """외부 이미지 이름이 사내(공인 아닌) 주소로 풀리면 받지 않는다. 조회하지 못하면 받는다 (6차 F39)"""
    from app import link_preview, pages_api
    monkeypatch.setattr(pages_api, "_EXTERNAL_DNS_BUDGET", 5.0)
    answers = {"gitlab.corp-example.com": "private_address", "down.example.com": "dns"}

    def fake(host, port, timeout=None):
        if host in answers:
            raise link_preview.PreviewError(answers[host])
        return "93.184.216.34"
    monkeypatch.setattr(link_preview, "_public_ip", fake)
    client, _, _ = setup_with_member(env)
    client.put(URL, json={"value": "on"})
    pid = new_page(client, "외부")
    r = _save(client, pid, "https://gitlab.corp-example.com/x.png")
    assert r.status_code == 400 and r.json()["code"] == "EXTERNAL_IMAGE_INTERNAL"
    assert _save(client, pid, SRC, "https://down.example.com/a.png").status_code == 200
