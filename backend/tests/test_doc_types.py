"""타임라인 문서 형식 판정 (doc_types.py) — 2026-12-17 넓힌 형식: 내용이 확장자와 맞아야 받고, 안의 실행 파일은 거절한다."""

from __future__ import annotations

import email.message
import gzip
import io
import tarfile
import zipfile
from pathlib import Path

import py7zr

import pytest
from PIL import Image

from app import doc_types
from app.errors import ApiError


DATA = Path(__file__).parent / "data"  # 시험 파일: oletools 0.60.2 소스 묶음의 tests 폴더에서 가져왔다


def _7z(files: dict[str, bytes], password: str | None = None, header_encryption: bool = False) -> bytes:
    buf = io.BytesIO()
    with py7zr.SevenZipFile(buf, "w", password=password, header_encryption=header_encryption) as z:
        for name, data in files.items():
            z.writestr(data, name)
    return buf.getvalue()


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
    return doc_types.detect_inline(data, name)[0]


def _refused(data: bytes, name: str) -> str:
    with pytest.raises(ApiError) as e:
        doc_types.detect_inline(data, name)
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
    ("a.7z", _7z({"docs/a.txt": b"hello"})), ("b.7z", _7z({"a.txt": b"hi"}, password="pw")),  # 내용만 암호 — 이름은 본다
    ("a.ppt", (DATA / "embedded-simple-2007.ppt").read_bytes()),
])
def test_new_types_accepted(name, data):
    assert _ok(data, name) == name.rsplit(".", 1)[-1].lower()


@pytest.mark.parametrize("name,data", [
    ("a.gif", _img("PNG")),                                  # 확장자와 내용이 다르다
    ("a.svg", b"<html><script>x</script></html>"),           # svg 가 아니다
    ("a.psd", b"%PDF-1.4"), ("a.ai", b"hello"), ("a.7z", b"PK\x03\x04"),
    ("a.eml", b"\x00\x01binary"), ("a.eml", b"just text without headers"),
    ("a.odt", _zip({"mimetype": b"application/vnd.oasis.opendocument.text", "Basic/Standard/Module1.xml": b"x"})),  # 매크로
    ("a.tar", b"not a tar"), ("a.gz", b"not gzip"),
    ("c.7z", _7z({"a.txt": b"hi"}, password="pw", header_encryption=True)),  # 목록에 암호 — 안을 볼 수 없다
    ("m.ppt", (DATA / "sample_with_vba.ppt").read_bytes()),                  # 본문 스트림 안의 VBA 매크로
    ("m.xls", (DATA / "excel4_sample_macro.xls").read_bytes()),              # Excel4(XLM) 매크로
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
    ("a.7z", _7z({"bin/setup.exe": b"hi"})),                 # 7z 안의 실행 파일 이름
    ("b.7z", _7z({"notes.txt": b"MZ\x90\x00"})),             # 7z 안의 이름을 바꾼 실행 파일
    ("c.7z", _7z({"a.exe": b"hi"}, password="pw")),          # 내용에 암호를 건 7z 의 실행 파일 이름
])
def test_executables_inside_refused(name, data):
    assert _refused(data, name) == "EXECUTABLE_NOT_ALLOWED"


@pytest.mark.parametrize("name,data", [
    ("a.zip", _zip({"inner.zip": _zip({"setup.exe": b"MZ\x90\x00"})})),   # zip 안의 zip
    ("b.zip", _zip({"inner.dat": _zip({"a.txt": b"x"})})),                  # 이름을 바꾼 zip
    ("a.tar", _tar({"x.7z": b"7z\xbc\xaf\x27\x1c"})),                      # tar 안의 7z
    ("a.7z", _7z({"in.tgz": gzip.compress(b"x")})),
    ("b.7z", _7z({"in.rar": b"Rar!\x1a\x07\x01\x00"})),                     # 7z 안의 rar
    ("data.gz", gzip.compress(_tar({"setup.exe": b"MZ\x90\x00"}))),  # 이름은 .gz, 안은 tar → tar 로 본다
    ("c.eml", _eml(("tools.zip", _zip({"inner.zip": _zip({"a.txt": b"x"})})))),  # 메일 첨부 zip 안의 zip
])
def test_nested_archives_refused(name, data):
    """압축 안의 압축은 안쪽을 검사할 수 없어 받지 않는다 (6차 F15). 이름만 .gz 인 tar 는 tar 로 본다"""
    assert _refused(data, name) in ("NESTED_ARCHIVE", "EXECUTABLE_NOT_ALLOWED")


DOCX = _zip({"[Content_Types].xml": b"<x/>", "word/document.xml": b"<w:document/>"})
FAKE_DOCX = _zip({"setup.scr.txt": b"x", "inner.zip": _zip({"a.txt": b"x"})})  # 이름만 .docx 인 zip


@pytest.mark.parametrize("name,data", [
    ("a.zip", _zip({"보고서.docx": FAKE_DOCX})),
    ("a.tar", _tar({"보고서.docx": FAKE_DOCX})),
    ("a.7z", _7z({"보고서.docx": FAKE_DOCX})),
    ("보고서.docx.gz", gzip.compress(FAKE_DOCX)),
    ("a.eml", _eml(("보고서.docx", FAKE_DOCX))),
])
def test_zip_renamed_to_office_inside_archives_refused(name, data):
    assert _refused(data, name) == "UNSUPPORTED_FILE"


@pytest.mark.parametrize("name,data", [
    ("a.tar", _tar({"보고서.docx": DOCX})), ("a.7z", _7z({"보고서.docx": DOCX})),
    ("보고서.docx.gz", gzip.compress(DOCX)), ("a.eml", _eml(("보고서.docx", DOCX))),
])
def test_real_office_inside_archives_accepted(name, data):
    assert _ok(data, name)


def test_office_documents_inside_zip_are_not_nested_archives():
    assert _ok(_zip({"보고서.docx": DOCX, "a.txt": b"x"}), "a.zip") == "zip"
    assert _ok(_eml(("tools.zip", _zip({"a.txt": b"x"}))), "d.eml") == "eml"  # 안쪽이 깨끗한 첨부 zip 은 받는다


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
    monkeypatch.setattr(doc_types, "_has_macro", lambda data: False)  # 가짜 OLE — 매크로 판정은 진짜 파일로 따로 본다
    monkeypatch.setattr(doc_types, "_check_embedded", lambda data: None)  # 넣은 개체 판정도 진짜 파일로 따로 본다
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
        doc_types.detect_inline(_eml(), "a.eml", {"office", "text"})  # 메일 묶음을 껐다
    assert doc_types.detect_inline(b"hello", "a.txt", {"text"})[0] == "txt"
    assert doc_types.accept({"mail"}) == ".eml,.msg"
    assert set(doc_types.accept().split(",")) == {f".{e}" for e in doc_types.TYPES}


def test_detect_runs_in_a_separate_process_with_limits(monkeypatch):
    """detect 는 따로 띄운 프로세스에서 판정한다 — 시간 · 메모리를 넘으면 그 프로세스만 끝내고 받지 않는다 (6차 F1 · F3 ~ F7)"""
    assert doc_types.detect(b"hello", "a.txt") == ("txt", "text/plain; charset=utf-8")
    with pytest.raises(ApiError) as e:
        doc_types.detect(b"MZ\x90\x00", "a.txt")
    assert e.value.code == "EXECUTABLE_NOT_ALLOWED"
    with pytest.raises(ApiError) as e:
        doc_types.detect(b"hello", "a.html")
    assert e.value.code == "UNSUPPORTED_FILE"
    with pytest.raises(ApiError) as e:
        doc_types.detect(_zip({"in.zip": _zip({"a.txt": b"x"})}), "a.zip")
    assert e.value.code == "NESTED_ARCHIVE"  # 검사 프로세스의 거절 까닭이 그대로 온다
    sys_exe = doc_types.sys.executable
    monkeypatch.setattr(doc_types, "CHECK_SECONDS", 0.5)
    monkeypatch.setattr(doc_types, "_CHILD", [sys_exe, "-c", "import time; time.sleep(30)"])
    started = doc_types.time.monotonic()
    with pytest.raises(ApiError) as e:
        doc_types.detect(b"hello", "a.txt")
    assert e.value.code == "UNSUPPORTED_FILE" and doc_types.time.monotonic() - started < 5
    monkeypatch.setattr(doc_types, "CHECK_SECONDS", 30)
    monkeypatch.setattr(doc_types, "CHECK_MEMORY", 64 * 1024 * 1024)
    monkeypatch.setattr(doc_types, "_CHILD", [sys_exe, "-c", "import time; b = bytearray(512 << 20); b[::4096] = b'x' * len(b[::4096]); time.sleep(30)"])
    started = doc_types.time.monotonic()
    with pytest.raises(ApiError):
        doc_types.detect(b"hello", "a.txt")
    assert doc_types.time.monotonic() - started < 10


def test_rar_is_not_accepted():
    """rar 는 받지 않는다 — 압축된 항목은 외부 프로그램 없이 풀 수 없어 안을 검사하지 못한다 (2026-12-18 요청자 결정)"""
    assert "rar" not in doc_types.TYPES
    assert _refused(b"Rar!\x1a\x07\x01\x00" + b"\0" * 8, "a.rar") == "UNSUPPORTED_FILE"
    assert _refused(_eml(("in.rar", b"Rar!\x1a\x07\x01\x00")), "a.eml") == "NESTED_ARCHIVE"  # 메일 첨부 rar 도


@pytest.mark.parametrize("name,file", [
    ("a.doc", "sample_with_lnk_file.doc"),      # 문서 안에 넣은 바로가기(.lnk)
    ("b.doc", "sample_with_lnk_to_calc.doc"),   # 실행 파일(calc.exe)을 가리키는 개체
    ("c.ppt", "sample_with_lnk_file.ppt"),      # ppt 본문 안에 압축해 넣은 바로가기
])
def test_executables_embedded_in_documents_refused(name, file):
    """문서 안에 넣은 개체(OLE Package)의 실행 파일 · 바로가기 — 두 번 누르면 실행된다 (2026-12-18). 시험 파일: oletools 0.60.2"""
    assert _refused((DATA / file).read_bytes(), name) == "EXECUTABLE_NOT_ALLOWED"


def test_documents_with_harmless_embedded_objects_pass():
    assert _ok((DATA / "embedded-simple-2007.docx").read_bytes(), "a.docx") == "docx"  # 글자 파일을 넣은 문서
    assert _ok((DATA / "embedded-simple-2007.ppt").read_bytes(), "a.ppt") == "ppt"


def test_encrypted_ooxml_is_accepted_but_default_password_is_opened():
    """암호 건 docx · xlsx · pptx 는 받는다 (2026-12-18 요청자 결정). 누구나 아는 기본 암호로 잠근 것은 풀어서 검사한다 —
    매크로 든 xlsm 을 기본 암호로 잠그고 이름만 .xlsx 로 바꾸면 통과했다. 시험 파일: oletools 0.60.2"""
    assert _ok((DATA / "encrypted.docx").read_bytes(), "a.docx") == "docx"
    assert _refused((DATA / "macro-default-password.xlsm").read_bytes(), "renamed.xlsx") == "UNSUPPORTED_FILE"
