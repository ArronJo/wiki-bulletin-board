"""외부 이미지 주소 (FR-150) — 공개 https 만 받고, 이 서버의 파일로 취급하지 않는다."""

from __future__ import annotations

import pytest

from app.content import clean_body, image_names
from app.errors import ApiError
from tests.helpers import new_page, setup_with_member

GOOD = "https://cdn.example.com/a/b.png?w=800#x"


def _doc(src: str) -> dict:
    return {"type": "doc", "content": [{"type": "image", "attrs": {"src": src, "width": 320}}]}


@pytest.mark.parametrize("src", [GOOD, "https://images.unsplash.com/photo-1?auto=format", "https://cdn.example.com:443/a.webp"])
def test_public_https_is_kept(src):
    assert clean_body(_doc(src))[0]["content"][0]["attrs"]["src"] == src


@pytest.mark.parametrize("src", [
    "http://cdn.example.com/a.png",
    "javascript:alert(1)",
    "data:image/png;base64,AAAA",
    "//cdn.example.com/a.png",
    "https://user:pw@cdn.example.com/a.png",
    "https://cdn.example.com:8443/a.png",
    "https://localhost/a.png",
    "https://intranet/a.png",
    "https://wiki.corp/a.png",
    "https://server.local/a.png",
    "https://127.0.0.1/a.png",
    "https://10.0.0.5/a.png",
    "https://127.1/a.png",
    "https://0x7f.0.0.1/a.png",
    "https://127.0.0.%31/a.png",  # 브라우저가 %31 을 1 로 풀어 IP 로 본다 (F32)
    "https://10.0.0\uff0e1/a.png",  # 전각 점
    "https://cdn.example.com%2e/a.png",
    "https://2130706433/a.png",
    "https://[::1]/a.png",
    "https:\\\\cdn.example.com/a.png",
    "https://cdn.example.com/a b.png",
    "https://cdn.example.com/" + "a" * 2048,
])
def test_unsafe_address_is_rejected(src):
    with pytest.raises(ApiError):
        clean_body(_doc(src))


def test_map_capture_stays_internal_only():
    body = {"type": "doc", "content": [{"type": "googleMap", "attrs": {"q": "서울", "image": GOOD}}]}
    assert "image" not in clean_body(body)[0]["content"][0]["attrs"]


def test_external_is_not_a_stored_file():
    internal = "/api/images/" + "a" * 32 + ".png"
    body = {"type": "doc", "content": [_doc(GOOD)["content"][0], _doc(internal)["content"][0]]}
    assert image_names(body) == {"a" * 32 + ".png"}


def test_save_view_and_duplicate(env):
    client, _, _ = setup_with_member(env)
    assert client.put("/api/admin/settings/external_image", json={"value": "on"}).status_code == 200  # 기본 꺼짐 (2026-11-26)
    space = client.post("/api/projects", json={"name": "외부"}).json()["id"]
    pid = new_page(client, "외부 이미지", project_id=space)
    r = client.put(f"/api/pages/{pid}", json={"base_version_no": 1, "title": "외부 이미지", "body": _doc(GOOD)})
    assert r.status_code == 200, r.text
    assert client.get(f"/api/pages/{pid}").json()["body"]["content"][0]["attrs"]["src"] == GOOD
    copy = client.post(f"/api/pages/{pid}/duplicate").json()["id"]
    assert client.get(f"/api/pages/{copy}").json()["body"]["content"][0]["attrs"]["src"] == GOOD
