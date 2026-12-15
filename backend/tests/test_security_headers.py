"""API 응답 보안 헤더 (D-65)."""

from __future__ import annotations

import io

from PIL import Image

from app.security_headers import API_CSP
from tests.helpers import new_page, setup_with_member


def _ok(r):
    assert r.headers["content-security-policy"] == API_CSP
    assert r.headers["x-content-type-options"] == "nosniff"


def test_json_error_and_image_all_have_headers(env):
    client, _, _ = setup_with_member(env)
    _ok(client.get("/api/auth/me"))
    _ok(client.get("/api/pages/999999"))  # 오류 응답도
    b = io.BytesIO()
    Image.new("RGB", (2, 2)).save(b, "PNG")
    pid = new_page(client, "헤더")
    url = client.post(f"/api/pages/{pid}/images", files={"file": ("a.png", b.getvalue(), "image/png")}).json()["url"]
    r = client.get(url)
    assert r.status_code == 200 and r.content == b.getvalue()  # 본문은 그대로
    _ok(r)
    assert len(r.headers.get_list("x-content-type-options")) == 1  # 이미 있던 헤더를 겹치지 않는다


def test_guard_rejection_has_headers(env):
    client, _, _ = setup_with_member(env)
    r = client.post("/api/auth/logout", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    _ok(r)
