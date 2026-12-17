from __future__ import annotations

import io

import pytest
from PIL import Image

from app.content import clean_body
from tests.helpers import login, new_page, setup_with_member


def png_bytes(size=(4, 4)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (200, 0, 0)).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def w(env):
    return setup_with_member(env)


def upload(client, pid, data: bytes, name="a.png"):
    return client.post(f"/api/pages/{pid}/images", files={"file": (name, data, "image/png")})


def test_upload_and_download(w):
    client, _, settings = w
    pid = new_page(client, "문서")
    r = upload(client, pid, png_bytes())
    assert r.status_code == 200
    url = r.json()["url"]
    # 돌려준 주소는 본문 검사를 통과하는 형식이다
    clean_body({"type": "doc", "content": [{"type": "image", "attrs": {"src": url}}]})
    g = client.get(url)
    assert g.status_code == 200 and g.headers["content-type"] == "image/png"
    assert g.headers["x-content-type-options"] == "nosniff"
    assert g.content == png_bytes()
    assert len([f for f in settings.uploads_dir.rglob("*") if f.is_file()]) == 1


def test_content_type_decided_by_content_not_extension(w):
    """이미지 이름이어도 내용이 본문 이미지가 아니면 이미지가 아니다 (2026-12-17).
    확장자와 내용이 다르면 거절하고(업로드 형식 설정 — doc_types.detect), 맞는 형식이면 첨부 파일로 받되 그림 주소로는 내주지 않는다"""
    client, _, _ = w
    pid = new_page(client, "문서")
    buf = io.BytesIO()
    Image.new("RGB", (2, 2)).save(buf, "BMP")
    for data, name in ((b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>", "x.png"),
                       (b"GIF89a not really", "x.gif"), (buf.getvalue(), "x.png")):
        r = upload(client, pid, data, name)
        assert r.status_code == 415 and r.json()["code"] == "UNSUPPORTED_FILE"
    for data, name in ((b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>", "x.svg"),
                       (buf.getvalue(), "x.bmp")):
        r = upload(client, pid, data, name)
        assert r.status_code == 200 and r.json()["kind"] == "file" and r.json()["url"].endswith(".bin")
        assert client.get(r.json()["url"]).status_code == 404  # 위키 주소에서 열지 않는다


def test_size_limit(w, monkeypatch):
    client, _, _ = w
    import app.images_api as m
    monkeypatch.setattr(m, "UPLOAD_MAX_BYTES", 100)
    pid = new_page(client, "문서")
    assert upload(client, pid, png_bytes((64, 64))).status_code == 413


def test_pixel_limit(w):
    """파일은 작아도 해상도가 크면 보는 사람의 브라우저가 풀면서 메모리를 크게 쓴다."""
    client, _, _ = w
    from app.policy import UPLOAD_MAX_PIXELS
    side = int(UPLOAD_MAX_PIXELS ** 0.5) + 1
    buf = io.BytesIO()
    Image.new("1", (side, side)).save(buf, "PNG")
    pid = new_page(client, "문서")
    r = upload(client, pid, buf.getvalue())
    assert r.status_code == 413 and r.json()["code"] == "IMAGE_TOO_MANY_PIXELS"


def test_body_not_read_before_auth(w, monkeypatch):
    """로그인하지 않은 요청의 본문은 디스크에 받지 않는다."""
    client, _, _ = w
    import starlette.datastructures as sd
    written = {"n": 0}
    orig = sd.UploadFile.write

    async def counting(self, data):
        written["n"] += len(data)
        return await orig(self, data)

    monkeypatch.setattr(sd.UploadFile, "write", counting)
    pid = new_page(client, "문서")
    client.cookies.clear()
    r = upload(client, pid, b"\0" * (2 * 1024 * 1024))
    assert r.status_code == 401 and written["n"] == 0


def test_declared_length_over_limit_rejected_before_reading(w, monkeypatch):
    client, _, _ = w
    import app.images_api as m
    monkeypatch.setattr(m, "UPLOAD_MAX_BYTES", 100)
    monkeypatch.setattr(m, "_MULTIPART_OVERHEAD", 100)
    pid = new_page(client, "문서")
    r = upload(client, pid, png_bytes((64, 64)))
    assert r.status_code == 413 and r.json()["code"] == "FILE_TOO_LARGE"


def test_only_author_can_upload_and_login_required_to_view(w):
    client, _, _ = w
    pid = new_page(client, "관리자 글")
    url = upload(client, pid, png_bytes()).json()["url"]
    login(client, "kim")
    assert upload(client, pid, png_bytes()).status_code == 403
    assert client.get(url).status_code == 200
    client.cookies.clear()
    assert client.get(url).status_code == 401


def test_upload_quota_and_disk_reserve(w, monkeypatch):
    """한 사람이 올린 파일 합계와 남은 디스크에 상한이 있다 (보안 점검 2차 F6)"""
    import shutil
    from collections import namedtuple
    from app import upload_quota
    client, _, _ = w
    pid = new_page(client, "올리기")
    assert upload(client, pid, png_bytes()).status_code == 200
    # 사람별 용량 — 시스템 설정(GB)보다 많이 올렸으면 거절
    monkeypatch.setattr(upload_quota, "GB", 1)  # 1GB 를 1바이트로 — 지금 올린 것만으로 한도를 넘는다
    r = upload(client, pid, png_bytes((5, 5)))
    assert r.status_code == 413 and r.json()["code"] == "UPLOAD_QUOTA_EXCEEDED"
    monkeypatch.undo()
    # 남은 디스크가 하한보다 적으면 거절 — 서비스(DB 쓰기)를 지키려고 업로드만 막는다
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda p: usage(10, 10, 0))
    r = upload(client, pid, png_bytes((6, 6)))
    assert r.status_code == 507 and r.json()["code"] == "DISK_FULL"
    monkeypatch.undo()
    assert upload(client, pid, png_bytes((7, 7))).status_code == 200


def test_upload_quota_setting_is_primary_owner_only(w):
    client, _, _ = w
    r = client.put("/api/admin/settings/upload_quota_gb", json={"value": "5"})
    assert r.status_code == 200 and r.json()["upload_quota_gb"] == "5" and r.json()["upload_quota_range"] == [1, 100]
    assert client.put("/api/admin/settings/upload_quota_gb", json={"value": "0"}).status_code == 400


def test_upload_types_setting_applies_to_page_attachments(w):
    """업로드 형식 설정은 페이지 첨부에도 적용된다 (2026-12-17) — 끈 묶음은 받지 않고, 고르기 창 필터(upload_accept)에서도 빠진다.
    본문 이미지(PNG 등)는 이미지 묶음을 꺼도 넣을 수 있다"""
    client, _, _ = w
    pid = new_page(client, "문서")
    eml = b"From: a@example.com\r\nSubject: hi\r\n\r\nbody\r\n"
    assert upload(client, pid, eml, "회의.eml").json()["kind"] == "file"
    client.put("/api/admin/settings/doc_type_mail", json={"value": "off"})
    client.put("/api/admin/settings/doc_type_image", json={"value": "off"})
    r = upload(client, pid, eml, "회의.eml")
    assert r.status_code == 415 and r.json()["code"] == "UNSUPPORTED_FILE"
    accept = client.get("/api/features").json()["upload_accept"].split(",")
    assert ".eml" not in accept and ".bmp" not in accept and ".png" in accept and ".pdf" in accept
    assert upload(client, pid, png_bytes((4, 4)), "a.png").json()["kind"] == "image"  # 본문 이미지는 그대로
    assert upload(client, pid, b"%PDF-1.4 x", "a.pdf").json()["kind"] == "file"     # 다른 묶음은 그대로
