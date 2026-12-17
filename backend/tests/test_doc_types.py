"""타임라인 문서 형식 판정 (doc_types.py) — 2026-12-17 넓힌 형식: 내용이 확장자와 맞아야 받고, 안의 실행 파일은 거절한다."""

from __future__ import annotations

import email.message
import gzip
import io
import tarfile
import zipfile

import pytest
from PIL import Image

from app import doc_types
from app.errors import ApiError


def _img(fmt: str) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(buf, fmt)
    return buf.getvalue()


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, d in files.items():
            z.writestr(n, d)
    return buf.getvalue()


def _tar(files: dict[str, bytes], mode: str = "w") -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode=mode) as t:
        for n, d in files.items():
            info = tarfile.TarInfo(n)
            info.size = len(d)
            t.addfile(info, io.BytesIO(d))
    return buf.getvalue()


def _eml(attach: tuple[str, bytes] | None = None) -> bytes:
    m = email.message.EmailMessage()
    m["From"], m["To"], m["Subject"] = "a@example.com", "b@example.com", "회의 자료"
    m.set_content("본문")
    if attach:
        m.add_attachment(attach[1], maintype="application", subtype="octet-stream", filename=attach[0])
    return m.as_bytes()


def _ok(data: bytes, name: str) -> str:
    return doc_types.detect(data, name)[0]


def _refused(data: bytes, name: str) -> str:
    with pytest.raises(ApiError) as e:
        doc_types.detect(data, name)
    return e.value.code


@pytest.mark.parametrize("name,data", [
    ("a.gif", _img("GIF")), ("a.bmp", _img("BMP")), ("a.webp", _img("WEBP")), ("a.tif", _img("TIFF")), ("a.tiff", _img("TIFF")),
    ("a.svg", b'<?xml version="1.0"?>\n<svg xmlns="http://www.w3.org/2000/svg"></svg>'),
    ("a.ai", b"%PDF-1.6\n..."), ("b.ai", b"%!PS-Adobe-3.0\n..."), ("a.eps", b"%!PS-Adobe-3.0 EPSF-3.0\n"),
    ("a.eps", b"\xc5\xd0\xd3\xc6" + b"\0" * 28), ("a.psd", b"8BPS" + b"\0" * 22),
    ("a.log", b"2026-12-17 ok\n"), ("a.sql", "SELECT 1; -- 한글".encode()), ("a.json", b"{}"), ("a.yml", b"a: 1"),
    ("a.tsv", b"a\tb"), ("a.xml", b"<a/>"),
    ("a.odt", _zip({"mimetype": b"application/vnd.oasis.opendocument.text", "content.xml": b"<x/>"})),
    ("a.ods", _zip({"mimetype": b"application/vnd.oasis.opendocument.spreadsheet", "content.xml": b"<x/>"})),
    ("a.eml", _eml()), ("b.eml", _eml(("메모.txt", b"hello"))),
    ("a.tar", _tar({"docs/a.txt": b"hello"})), ("a.tgz", _tar({"a.txt": b"x"}, "w:gz")),
    ("a.tar.gz", _tar({"a.txt": b"x"}, "w:gz")), ("app.log.gz", gzip.compress(b"log line")),
    ("a.7z", b"7z\xbc\xaf\x27\x1c" + b"\0" * 26), ("a.rar", b"Rar!\x1a\x07\x01\x00" + b"\0" * 8),
])
def test_new_types_accepted(name, data):
    assert _ok(data, name) == name.rsplit(".", 1)[-1].lower()


@pytest.mark.parametrize("name,data", [
    ("a.gif", _img("PNG")),                                  # 확장자와 내용이 다르다
    ("a.svg", b"<html><script>x</script></html>"),           # svg 가 아니다
    ("a.psd", b"%PDF-1.4"), ("a.ai", b"hello"), ("a.7z", b"PK\x03\x04"), ("a.rar", b"hello"),
    ("a.eml", b"\x00\x01binary"), ("a.eml", b"just text without headers"),
    ("a.odt", _zip({"mimetype": b"application/vnd.oasis.opendocument.text", "Basic/Standard/Module1.xml": b"x"})),  # 매크로
    ("a.tar", b"not a tar"), ("a.gz", b"not gzip"),
    ("a.html", b"<html></html>"),                            # 브라우저가 실행하는 글자 파일은 받지 않는다 (.js 는 실행 파일로 거절)
])
def test_mismatch_or_unsupported_refused(name, data):
    assert _refused(data, name) == "UNSUPPORTED_FILE"


@pytest.mark.parametrize("name,data", [
    ("a.eml", _eml(("setup.exe", b"MZ\x90\x00"))),           # 메일 첨부의 실행 파일
    ("b.eml", _eml(("notes.txt", b"MZ\x90\x00"))),           # 이름을 바꾼 실행 파일
    ("a.tar", _tar({"bin/run.sh": b"#!/bin/sh\n"})),         # tar 안의 스크립트
    ("a.tgz", _tar({"x.dll": b"hello"}, "w:gz")),            # tgz 안의 실행 파일 이름
    ("tool.gz", gzip.compress(b"\x7fELF\x02")),              # gzip 으로 싼 실행 파일
])
def test_executables_inside_refused(name, data):
    assert _refused(data, name) == "EXECUTABLE_NOT_ALLOWED"


class _FakeOle:
    """olefile 은 쓰기를 못 해 진짜 OLE 파일을 만들 수 없다 — 판정에 쓰는 메서드만 흉내 낸다"""

    def __init__(self, entries, streams=None):
        self.entries, self.streams = entries, streams or {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def listdir(self, streams=True, storages=False):
        return self.entries

    def exists(self, name):
        return name in self.streams

    def openstream(self, name):
        return io.BytesIO(self.streams[name])


@pytest.mark.parametrize("ext,entries,ok", [
    ("doc", [["WordDocument"], ["1Table"]], True),
    ("doc", [["WordDocument"], ["Macros", "VBA", "dir"]], False),        # Word 매크로
    ("xls", [["Workbook"]], True),
    ("xls", [["Workbook"], ["_VBA_PROJECT_CUR", "VBA", "dir"]], False),  # Excel 매크로
    ("ppt", [["PowerPoint Document"]], True),
    ("ppt", [["WordDocument"]], False),                                  # 본문 스트림이 다르다
])
def test_old_office(monkeypatch, ext, entries, ok):
    monkeypatch.setattr(doc_types.olefile, "isOleFile", lambda data=None: True)
    monkeypatch.setattr(doc_types.olefile, "OleFileIO", lambda f: _FakeOle(entries))
    assert doc_types._is_ole_office(b"\0" * 600, ext) is ok


def test_msg_attachments_checked(monkeypatch):
    att = "__attach_version1.0_#00000000"
    name = "setup.exe".encode("utf-16-le")
    streams = {"__properties_version1.0": b"", f"{att}/__substg1.0_3707001F": name, f"{att}/__substg1.0_37010102": b"hello"}
    monkeypatch.setattr(doc_types.olefile, "isOleFile", lambda data=None: True)
    monkeypatch.setattr(doc_types.olefile, "OleFileIO", lambda f: _FakeOle([[att]], streams))
    with pytest.raises(ApiError) as e:
        doc_types._is_msg(b"\0" * 600)
    assert e.value.code == "EXECUTABLE_NOT_ALLOWED"
    streams[f"{att}/__substg1.0_3707001F"] = "회의록.docx".encode("utf-16-le")
    assert doc_types._is_msg(b"\0" * 600) is True
    del streams["__properties_version1.0"]
    assert doc_types._is_msg(b"\0" * 600) is False  # Outlook 메일이 아니다


def test_groups_limit_types():
    assert _ok(_eml(), "a.eml") == "eml"
    with pytest.raises(ApiError):
        doc_types.detect(_eml(), "a.eml", {"office", "text"})  # 메일 묶음을 껐다
    assert doc_types.detect(b"hello", "a.txt", {"text"})[0] == "txt"
    assert doc_types.accept({"mail"}) == ".eml,.msg"
    assert set(doc_types.accept().split(",")) == {f".{e}" for e in doc_types.TYPES}
