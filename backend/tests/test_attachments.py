"""첨부 파일 (2026-12-17) — 이미지가 아닌 파일도 올린다. 실행 파일만 막는다 (app/attachments.py)."""
from __future__ import annotations

import io
import zipfile

import pytest

from app.content import clean_body
from tests.helpers import new_page, setup_with_member


@pytest.fixture
def w(env):
    return setup_with_member(env)


def upload(client, pid, data: bytes, name: str):
    return client.post(f"/api/pages/{pid}/images", files={"file": (name, data, "application/octet-stream")})


def zip_of(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, d in entries.items():
            z.writestr(n, d)
    return buf.getvalue()


def test_html_refused_and_files_downloaded_only_through_file_flow(w):
    client, _, _ = w
    pid = new_page(client, "문서")
    # html 은 받지 않는다 (업로드 파일 형식, 2026-12-17) — 내려받기 흐름은 글자 파일로 본다
    r = upload(client, pid, b"<html><script>alert(1)</script></html>", "page.html")
    assert r.status_code == 415 and r.json()["code"] == "UNSUPPORTED_FILE"
    html = b"<html><script>alert(1)</script></html> as text"
    r = upload(client, pid, html, "page.txt")
    assert r.status_code == 200
    body = r.json()
    assert body["kind"] == "file" and body["name"] == "page.txt" and body["size"] == len(html)
    assert client.get(body["url"]).status_code == 404  # 그림 주소로는 열지 않는다
    # 본문에 첨부 칸으로 넣을 수 있다
    cleaned, _, text = clean_body({"type": "doc", "content": [
        {"type": "fileAttachment", "attrs": {"src": body["url"], "name": "page.txt", "size": len(html)}}]})
    assert cleaned["content"][0]["attrs"]["src"] == body["url"] and "page.txt" in text
    # 내려받기는 파일 관리(FR-167) 흐름으로 — 사유 → 표 → 내용, 언제나 attachment
    files = client.get(f"/api/pages/{pid}/files").json()["files"]
    fid = next(f["id"] for f in files if f["url"] == body["url"])
    t = client.post(f"/api/files/{fid}/download", json={"reason": "검토"}).json()
    got = client.get(f"/api/files/download/{t['ticket']}")
    assert got.status_code in (200, 206) and got.content == html
    assert got.headers["content-disposition"].startswith("attachment")
    assert upload(client, pid, zip_of({"docs/readme.txt": b"hello"}), "a.zip").json()["kind"] == "file"


@pytest.mark.parametrize("data,name", [
    (b"MZ\x90\x00" + b"\x00" * 60, "setup.exe"),     # 이름 · 내용 모두
    (b"plain text", "run.bat"),                     # 이름 (내용은 글자)
    (b"plain text", "Run.PS1. "),                   # 대소문자 · 끝의 점과 공백
    (b"MZ\x90\x00" + b"\x00" * 60, "report.pdf"),   # 이름을 바꿔도 내용(MZ)으로
    (b"\x7fELF\x02\x01", "data.dat"),               # Linux 실행 파일
    (b"#!/bin/sh\necho hi\n", "notes.txt"),         # 스크립트
])
def test_executables_rejected(w, data, name):
    client, _, _ = w
    pid = new_page(client, "문서")
    r = upload(client, pid, data, name)
    assert r.status_code == 415 and r.json()["code"] == "EXECUTABLE_NOT_ALLOWED"


@pytest.mark.parametrize("entries", [
    {"bin/tool.exe": b"anything"},                 # 안의 이름
    {"bin/tool.dat": b"MZ\x90\x00rest"},           # 안의 내용
    {"sub/../x.CMD": b"echo"},
])
def test_zip_with_executable_inside_rejected(w, entries):
    client, _, _ = w
    pid = new_page(client, "문서")
    r = upload(client, pid, zip_of(entries), "pack.zip")
    assert r.status_code == 415 and r.json()["code"] == "EXECUTABLE_NOT_ALLOWED"


def test_attachment_src_must_be_bin_upload(w):
    """본문 첨부 칸의 주소는 올린 첨부 파일(.bin)만 — 이미지 주소 · 바깥 주소는 받지 않는다"""
    for src in ("/api/images/" + "a" * 32 + ".png", "https://evil.example/x.exe", "/api/images/../x.bin"):
        with pytest.raises(Exception):
            clean_body({"type": "doc", "content": [{"type": "fileAttachment", "attrs": {"src": src, "name": "x"}}]})
