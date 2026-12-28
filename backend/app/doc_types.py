"""업무 문서 종류 판정 (타임라인 문서, 2026-12-02 요청자 지시) — 확장자가 아니라 내용으로 판정한다.

종류는 묶음(GROUPS)으로 나눈다. 관리자가 시스템 설정에서 묶음마다 켜고 끈다 (doc_type_<묶음>, 2026-12-17 요청자 지시).

| 묶음 | 확장자 | 내용 판정 (검증된 구현) |
|---|---|---|
| 오피스 | .pdf | 머리 `%PDF-` |
| | .docx · .xlsx · .pptx | zipfile — `[Content_Types].xml` + 본문 부품(word/document.xml 등). 매크로(vbaProject.bin · macroEnabled)는 거부 |
| | .odt · .ods · .odp | zipfile — `mimetype` 이 OpenDocument 종류. 매크로 폴더 `Basic/` · `Scripts/` 가 있으면 거부 |
| | .doc · .xls · .ppt | olefile — 본문 스트림(WordDocument · Workbook/Book · PowerPoint Document). oletools(olevba)가 VBA · XLM 매크로를 찾으면 거부 — ppt 는 VBA 를 본문 스트림 안에 압축해 넣는다 (2026-12-17) |
| | 오피스 공통 | 문서 안에 넣은 개체(OLE Package)를 oletools(oleobj)로 꺼내 실행 파일 판정 — 실행 파일 · 바로가기(.lnk)를 넣은 문서는 거부 (2026-12-18). 암호 건 doc · xls · ppt · docx · xlsx · pptx 는 안을 볼 수 없어도 받는다 (2026-12-18 요청자 결정) |
| | .hwpx | zipfile — `mimetype` 이 `application/hwp+zip`. 스크립트(매크로) 폴더 `Scripts/` 가 있으면 거부 |
| | .hwp | olefile — OLE 문서의 `FileHeader` 가 `HWP Document File` 로 시작. 스크립트(매크로) 저장소 `Scripts` 가 있거나 FileHeader 속성의 '스크립트 저장' 비트가 켜져 있으면 거부. 안에 넣은 개체(BinData)는 한글 고유 방식으로 압축돼 있어 보지 않는다 (2026-12-18 요청자 결정 — 지금 상태 유지) |
| 텍스트 | .txt · .log · .sql · .md · .csv · .tsv · .json · .xml · .yaml · .yml | NUL 이 없고 UTF-8(또는 CP949)로 읽힌다 |
| 이미지 | .png · .jpg · .jpeg · .gif · .bmp · .webp · .tif · .tiff | pillow — 열어서 그 형식인지 |
| | .svg | 텍스트이고 앞부분에 `<svg` 가 있다 |
| 일러스트 | .ai | 머리 `%PDF-` 또는 `%!PS-Adobe` (일러스트레이터 파일은 PDF · PostScript 바탕) |
| | .eps | 머리 `%!PS-Adobe` 또는 DOS EPS 머리 `C5 D0 D3 C6` |
| | .psd | 머리 `8BPS` |
| 메일 | .eml | email 패키지(표준) — 머리글(From · Subject 등)이 있는 메일. 첨부마다 실행 파일 판정 |
| | .msg | olefile — Outlook 메일 속성 스트림. 첨부마다 실행 파일 판정 |
| 압축 | .zip | zipfile 로 열리고, 항목 수 · 펼친 크기가 상한 안이다 (안의 실행 파일은 attachments.check 가 본다) |
| | .tar · .tgz · .gz | tarfile · gzip(표준) — 항목마다 이름 · 앞부분으로 실행 파일 판정. 항목 수 · 펼친 크기 상한 |
| | .7z | py7zr — 항목 수 · 펼친 크기 상한 안이고, 항목마다 이름 · 앞부분으로 실행 파일 판정. 목록에 암호가 걸려 열 수 없으면 거부, 내용만 암호면 이름만 본다 (2026-12-17 요청자 결정) |

모든 종류는 먼저 attachments.check (페이지 첨부와 같은 실행 파일 판정 — 내용 머리 · zip 안 항목)를 거친다 (2026-12-17).
받지 않는 형식: html · js 처럼 브라우저가 실행하는 글자 파일 (svg 만 예외 — 이미지로 많이 쓴다).

- 확장자와 내용이 같은 종류여야 받는다 (.pdf 인데 내용이 zip 이면 거부).
- 압축 문서는 풀어 두지 않는다. 목록과 각 항목 앞부분만 본다. 항목 수 · 펼친 크기가 크면 거부한다 (압축 폭탄).
- 내려줄 때는 언제나 '내려받기'(attachment)로만 준다 — 브라우저가 열어서 실행하지 않게.
"""

from __future__ import annotations

import email
import email.policy
import gzip
import io
import json
import re
import subprocess
import sys
import tarfile
import threading
import time
import zipfile
from pathlib import Path
from typing import Callable

import olefile
import psutil
import py7zr
import msoffcrypto
from oletools import crypto, oleobj, olevba
from py7zr.io import Py7zBytesIO, WriterFactory
from PIL import Image

from zlib import error as zlib_error

from . import attachments
from .errors import ApiError

ZIP_MAX_ENTRIES = 5000
ZIP_MAX_UNPACKED = 500 * 1024 * 1024
# 내용 검사는 따로 띄운 프로세스에서 한다 (detect). 조작한 파일(끝없이 풀리는 압축 · 고리진 OLE · 거대한 메일 머리글 등)이
# 검사 라이브러리를 오래 붙잡거나 메모리를 다 쓰게 해, API 서버 하나가 통째로 멈췄다 (6차 점검 F1 · F3 ~ F7).
# 시간 · 메모리를 넘으면 그 프로세스만 끝내고 받지 않는다. 메모리는 psutil 로 지켜본다 — setrlimit 은 macOS · Windows 에서
# 걸리지 않아 OS 마다 동작이 달라진다 (CLAUDE.md §2)
CHECK_SECONDS = 30.0
CHECK_MEMORY = 256 * 1024 * 1024  # 정상 문서 검사는 60~80MB. 7z 는 풀면서 메모리를 더 써(0 으로 채운 것은 푼 크기의 약 3배), 풀었을 때 약 60MB(0 채움) ~ 120MB 이상(글자)을 넘는 7z 는 거절된다 (2026-12-18 요청자 결정 — 올리는 파일은 10MB 까지라, 그보다 크게 풀리는 것은 아주 잘 압축되는 내용뿐이다)
CHECK_PARALLEL = 2  # 동시에 띄우는 검사 프로세스 수 — 많이 올려도 서버 메모리는 이만큼까지만 쓴다
_CHECK_SLOTS = threading.BoundedSemaphore(CHECK_PARALLEL)
_CHILD = [sys.executable, "-m", "app.doc_check"]
_BACKEND = Path(__file__).resolve().parent.parent

# 묶음 → 확장자 → (종류, mime). 묶음 이름은 시스템 설정 키 doc_type_<묶음> 이 된다 (system_api.SETTINGS)
GROUPS: dict[str, dict[str, tuple[str, str]]] = {
    "office": {
        "pdf": ("pdf", "application/pdf"),
        "docx": ("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        "xlsx": ("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        "pptx": ("pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
        "doc": ("doc", "application/msword"),
        "xls": ("xls", "application/vnd.ms-excel"),
        "ppt": ("ppt", "application/vnd.ms-powerpoint"),
        "odt": ("odt", "application/vnd.oasis.opendocument.text"),
        "ods": ("ods", "application/vnd.oasis.opendocument.spreadsheet"),
        "odp": ("odp", "application/vnd.oasis.opendocument.presentation"),
        "hwpx": ("hwpx", "application/hwp+zip"),
        "hwp": ("hwp", "application/x-hwp"),
    },
    "text": {
        "txt": ("text", "text/plain; charset=utf-8"),
        "log": ("text", "text/plain; charset=utf-8"),
        "sql": ("text", "application/sql"),
        "md": ("text", "text/markdown; charset=utf-8"),
        "csv": ("text", "text/csv; charset=utf-8"),
        "tsv": ("text", "text/tab-separated-values; charset=utf-8"),
        "json": ("text", "application/json"),
        "xml": ("text", "application/xml"),
        "yaml": ("text", "application/yaml"),
        "yml": ("text", "application/yaml"),
    },
    "image": {
        "png": ("png", "image/png"),
        "jpg": ("jpeg", "image/jpeg"),
        "jpeg": ("jpeg", "image/jpeg"),
        "gif": ("gif", "image/gif"),
        "bmp": ("bmp", "image/bmp"),
        "webp": ("webp", "image/webp"),
        "tif": ("tiff", "image/tiff"),
        "tiff": ("tiff", "image/tiff"),
        "svg": ("svg", "image/svg+xml"),
    },
    "illust": {
        "ai": ("ai", "application/postscript"),
        "eps": ("eps", "application/postscript"),
        "psd": ("psd", "image/vnd.adobe.photoshop"),
    },
    "mail": {
        "eml": ("eml", "message/rfc822"),
        "msg": ("msg", "application/vnd.ms-outlook"),
    },
    "archive": {
        "zip": ("zip", "application/zip"),
        "tar": ("tar", "application/x-tar"),
        "tgz": ("gz", "application/gzip"),
        "gz": ("gz", "application/gzip"),
        "7z": ("7z", "application/x-7z-compressed"),
    },
}
TYPES: dict[str, tuple[str, str]] = {e: v for g in GROUPS.values() for e, v in g.items()}  # 확장자 → (종류, mime)


def accept(groups: set[str] | None = None) -> str:
    """화면 파일 고르기 칸의 accept 값 — 켠 묶음의 확장자만 (None 이면 전부)"""
    return ",".join(f".{e}" for g, types in GROUPS.items() if groups is None or g in groups for e in types)


_ODF = {b"application/vnd.oasis.opendocument.text": "odt", b"application/vnd.oasis.opendocument.spreadsheet": "ods",
        b"application/vnd.oasis.opendocument.presentation": "odp"}
_OOXML_PART = {"docx": "word/document.xml", "xlsx": "xl/workbook.xml", "pptx": "ppt/presentation.xml"}


def _reject() -> ApiError:
    return ApiError(415, "UNSUPPORTED_FILE",
                    "받지 않는 파일 형식이거나, 확장자와 내용이 다른 파일입니다. 매크로가 든 문서는 받지 않습니다.")


def _zip_kind(data: bytes) -> str | None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            infos = z.infolist()
            if len(infos) > ZIP_MAX_ENTRIES or sum(i.file_size for i in infos) > ZIP_MAX_UNPACKED:
                return None
            names = {i.filename for i in infos}
            if "mimetype" in names and z.getinfo("mimetype").file_size < 100:
                mt = z.read("mimetype").strip()
                if mt in _ODF:
                    # OpenDocument 매크로(Basic · 스크립트)는 Basic/ · Scripts/ 아래에 든다 — 있으면 받지 않는다
                    if any(n.lower().lstrip("/").startswith(("basic/", "scripts/")) for n in names):
                        return None
                    return _ODF[mt]
                if mt == b"application/hwp+zip":
                    # 한글 매크로(JScript)는 Scripts/ 아래에 든다 — 있으면 받지 않는다 (2026-12-08 보안 점검 F17)
                    if any(n.lower().lstrip("/").startswith("scripts/") for n in names):
                        return None
                    return "hwpx"
            if "[Content_Types].xml" not in names or any(n.lower().endswith("vbaproject.bin") for n in names):
                return None
            if z.getinfo("[Content_Types].xml").file_size > 1024 * 1024:
                return None
            if b"macroenabled" in z.read("[Content_Types].xml").lower():
                return None
            for kind, part in _OOXML_PART.items():
                if part in names:
                    return kind
    except (zipfile.BadZipFile, KeyError, OSError, RuntimeError):
        return None
    return None


def _is_zip(data: bytes) -> bool:
    """열리는 zip 이고, 항목 수 · 펼친 크기가 상한 안이고, 안에 다른 압축 파일이 없다 (_entry)"""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            infos = z.infolist()
            if len(infos) > ZIP_MAX_ENTRIES or sum(i.file_size for i in infos) > ZIP_MAX_UNPACKED:
                return False
            for i in infos:
                if i.is_dir():
                    continue
                if i.flag_bits & 0x1:  # 암호 건 항목 — 앞부분을 볼 수 없다. 이름만 본다
                    _entry(b"", i.filename)
                    continue
                with z.open(i) as fh:
                    _entry(fh.read(4), i.filename, fh.read)
    except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError, EOFError, zlib_error):
        return False
    return True


# 압축 안의 압축 (6차 F15) — 안의 안은 검사하지 않으므로, 그 속에 실행 파일을 넣어 검사를 피할 수 있었다. 받지 않는다.
# zip 으로 만든 오피스 문서는 압축이 아니라 문서로 본다 (그 안의 매크로는 문서로 올릴 때 따로 본다)
_ARCHIVE_EXTS = frozenset({"zip", "7z", "rar", "tar", "gz", "tgz", "bz2", "tbz", "tbz2", "xz", "txz", "zst", "lz", "lzma",
                           "cab", "iso", "arj", "lzh", "z"})
_OFFICE_ZIP_EXTS = frozenset({"docx", "xlsx", "pptx", "odt", "ods", "odp", "hwpx"})
_ARCHIVE_HEADS = (b"7z\xbc\xaf", b"Rar!", b"\x1f\x8b", b"BZh", b"\xfd7zX", b"\x28\xb5\x2f\xfd", b"MSCF")


def _nested_error() -> ApiError:
    return ApiError(415, "NESTED_ARCHIVE", "압축 파일 안에 다른 압축 파일이 있으면 받지 않습니다 (안쪽을 검사할 수 없습니다).")


def _is_archive(head: bytes, name: str) -> bool:
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext in _ARCHIVE_EXTS or head.startswith(_ARCHIVE_HEADS):
        return True
    return head.startswith(b"PK\x03\x04") and ext not in _OFFICE_ZIP_EXTS


def _office_ext(name: str) -> str | None:
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return ext if ext in _OFFICE_ZIP_EXTS else None


def _check_office(data: bytes, name: str) -> None:
    """이름이 오피스 문서인 zip — 직접 올릴 때와 같은 검사. 이름만 .docx 로 바꾼 zip 에 실행 파일을 넣어 통과할 수 있었다 (2026-12-28)"""
    attachments.check(data, name)
    if _zip_kind(data) != _office_ext(name):
        raise _reject()
    _check_embedded(data)


def _entry(head: bytes, name: str, rest: Callable[[], bytes] = lambda: b"") -> None:
    """압축 안 항목 하나 — 실행 파일이거나 다른 압축 파일이면 415. rest 는 head 뒤의 나머지 — 오피스 문서일 때만 읽는다"""
    attachments.check(head, name)
    if _is_archive(head, name):
        raise _nested_error()
    if head.startswith(b"PK\x03\x04"):
        _check_office(head + rest(), name)


def _check_attachment(payload: bytes, name: str) -> None:
    """메일 첨부 — 내용 전체가 있다. 실행 파일이면 415, 압축이면 그 안을 압축 파일과 같은 규칙으로 본다"""
    attachments.check(payload, name)
    if not _is_archive(payload[:8], name):
        if payload.startswith(b"PK\x03\x04"):
            _check_office(payload, name)
        return
    head = payload[:8]
    if head.startswith(b"PK\x03\x04"):
        ok = _is_zip(payload)
    elif head.startswith(b"7z\xbc\xaf"):
        ok = _check_7z(payload)
    elif head.startswith(b"\x1f\x8b"):
        ok = _is_gz(payload, name)
    else:
        ok = False  # 열어 볼 수 없는 압축 (rar · bz2 · xz · cab 등)
    if not ok:
        raise _nested_error()


def _is_hwp(data: bytes) -> bool:
    # bytes 를 그대로 넘기면 짧은 값은 파일 이름으로 여긴다 — data= · BytesIO 로 넘긴다
    if len(data) < 512 or not olefile.isOleFile(data=data):
        return False
    try:
        with olefile.OleFileIO(io.BytesIO(data)) as ole:
            if not ole.exists("FileHeader"):
                return False
            head = ole.openstream("FileHeader").read(40)
            if not head.startswith(b"HWP Document File"):
                return False
            # 매크로 문서는 받지 않는다 (2026-12-08 보안 점검 F6). 한글 매크로(JScript)는 OLE 저장소 'Scripts'
            # (DefaultJScript · JScriptVersion 스트림)에 든다 — 이름이 Scripts 로 시작하는 항목이 하나라도 있으면 거부.
            # 덧붙여 FileHeader 의 속성 값(32바이트 서명 + 4바이트 버전 뒤, 36번째 바이트부터 4바이트)의
            # 비트 3 '스크립트 저장' 이 켜져 있어도 거부한다 (HWP 5.0 형식 — 비트 위치는 형식 문서 원문 대조 미확인)
            if any(e and e[0].lower() == "scripts" for e in ole.listdir(streams=True, storages=True)):
                return False
            if len(head) >= 40 and int.from_bytes(head[36:40], "little") & 0x08:
                return False
            return True
    except OSError:
        return False


def _image_kind(data: bytes) -> str | None:
    try:
        with Image.open(io.BytesIO(data)) as im:
            fmt = im.format
            im.verify()
    except Exception:  # noqa: BLE001 — pillow 는 형식마다 다른 예외를 낸다
        return None
    return {"PNG": "png", "JPEG": "jpeg", "GIF": "gif", "BMP": "bmp", "WEBP": "webp", "TIFF": "tiff"}.get(fmt or "")


def _is_text(data: bytes) -> bool:
    if b"\x00" in data:
        return False
    for enc in ("utf-8-sig", "cp949"):
        try:
            data.decode(enc)
            return True
        except UnicodeDecodeError:
            continue
    return False


_OLE_BODY = {"doc": ("worddocument",), "xls": ("workbook", "book"), "ppt": ("powerpoint document",)}
_OLE_MACRO = {"macros", "_vba_project_cur", "vba", "_vba_project"}


def _is_ole_office(data: bytes, kind: str) -> bool:
    """옛 오피스(doc · xls · ppt) — 본문 스트림이 있고 매크로가 없다"""
    if len(data) < 512 or not olefile.isOleFile(data=data):
        return False
    try:
        with olefile.OleFileIO(io.BytesIO(data)) as ole:
            entries = [[p.lower() for p in e] for e in ole.listdir(streams=True, storages=True)]
    except OSError:
        return False
    if any(_OLE_MACRO & set(e) for e in entries):
        return False
    if not any(len(e) == 1 and e[0] in _OLE_BODY[kind] for e in entries):
        return False
    if _has_macro(data):
        return False
    _check_embedded(data)
    return True


def _is_encrypted_ooxml(data: bytes, want: str) -> bool:
    """암호 건 docx · xlsx · pptx — 암호를 걸면 zip 이 OLE 상자(EncryptionInfo · EncryptedPackage)로 바뀐다.
    누구나 아는 기본 암호(Excel 'VelvetSweatshop' 등, oletools crypto.DEFAULT_PASSWORDS)로 잠근 것은 풀어서 안을 일반 문서처럼
    검사한다 — 매크로 든 xlsm 을 기본 암호로 잠그고 이름만 .xlsx 로 바꾸면 통과했다 (2026-12-18 확인).
    진짜 암호로 잠근 것은 안을 볼 수 없어도 받는다 (2026-12-18 요청자 결정 — 암호 건 doc · xls · ppt 와 같게)"""
    if len(data) < 512 or not olefile.isOleFile(data=data):
        return False
    try:
        with olefile.OleFileIO(io.BytesIO(data)) as ole:
            if not (ole.exists("EncryptionInfo") and ole.exists("EncryptedPackage")):
                return False
    except OSError:
        return False
    for pw in crypto.DEFAULT_PASSWORDS:
        try:
            office = msoffcrypto.OfficeFile(io.BytesIO(data))
            office.load_key(password=pw)
            out = io.BytesIO()
            office.decrypt(out)
        except Exception:  # noqa: BLE001 — 이 암호가 아니다 (또는 읽을 수 없는 상자)
            continue
        plain = out.getvalue()
        if _zip_kind(plain) != want:  # 매크로 문서 · 다른 형식이면 받지 않는다
            return False
        _check_embedded(plain)
        return True
    return not _has_macro(data)


def _check_embedded(data: bytes) -> None:
    """문서 안에 넣은 개체(OLE 'Package' — Ole10Native 스트림)를 꺼내 실행 파일 판정(attachments.check)을 한다.
    받은 사람이 문서 안의 개체를 두 번 누르면 그 파일이 실행된다 — 실행 파일 · 바로가기(.lnk)를 넣은 문서가 통과했다
    (2026-12-18 확인, oletools 시험 자료 sample_with_calc_embedded.doc · sample_with_lnk_file.ppt).
    개체 찾기는 oletools oleobj.find_ole 이 한다 — doc · xls 의 ObjectPool, ppt 본문 안의 압축된 개체, docx 등 zip 안의
    oleObject*.bin 을 모두 꺼낸다. 읽지 못하는 개체는 받지 않는다"""
    try:
        for ole in oleobj.find_ole("upload", data):
            if ole is None:
                continue
            try:
                for e in ole.listdir(streams=True, storages=False):
                    if e[-1].lower() != "\x01ole10native":
                        continue
                    native = oleobj.OleNativeStream(ole.openstream(e).read())
                    name = (native.filename or native.src_path or "").replace("\\", "/").rsplit("/", 1)[-1]
                    attachments.check(native.data or b"", name)
            finally:
                ole.close()
    except ApiError:
        raise
    except Exception:  # noqa: BLE001 — 망가진 개체 · 스트림: 판정하지 못하면 받지 않는다
        raise _reject() from None


def _has_macro(data: bytes) -> bool:
    """oletools 로 VBA · XLM 매크로를 찾는다. 읽지 못하면 매크로가 있다고 본다"""
    try:
        vp = olevba.VBA_Parser("upload", data=data)
    except Exception:  # noqa: BLE001 — oletools 가 망가진 파일에 여러 종류의 예외를 낸다
        return True
    try:
        return bool(vp.detect_macros())
    except Exception:  # noqa: BLE001
        return True
    finally:
        vp.close()


def _is_svg(data: bytes) -> bool:
    if not _is_text(data):
        return False
    head = data[:65536].decode("utf-8-sig", "replace").lstrip().lower()
    return head.startswith(("<?xml", "<svg", "<!--", "<!doctype svg")) and re.search(r"<svg[\s>]", head) is not None


def _is_ps(data: bytes) -> bool:
    return data.startswith(b"%!PS-Adobe")


_MAIL_HEADER = re.compile(rb"^[!-9;-~]+:", re.M)


def _is_eml(data: bytes) -> bool:
    """머리글이 있는 메일이고, 첨부마다 실행 파일이 아니다 (attachments.check)"""
    if not _MAIL_HEADER.match(data.lstrip()[:200]):
        return False
    try:
        msg = email.message_from_bytes(data, policy=email.policy.default)
        if not (msg["From"] or msg["Subject"]):
            return False
        parts = [p for p in msg.walk() if not p.is_multipart()]
    except (ValueError, IndexError, TypeError, LookupError):  # 머리글 값이 망가진 메일 — email 패키지가 읽다 멈춘다
        return False
    for part in parts:
        name = part.get_filename()
        if name or part.get_content_disposition() == "attachment":
            payload = part.get_payload(decode=True) or b""
            _check_attachment(payload, name or "")
    return True


def _is_msg(data: bytes) -> bool:
    """Outlook 메일(OLE) — 속성 스트림이 있고, 첨부마다 실행 파일이 아니다 (attachments.check)"""
    if len(data) < 512 or not olefile.isOleFile(data=data):
        return False
    try:
        with olefile.OleFileIO(io.BytesIO(data)) as ole:
            if not ole.exists("__properties_version1.0"):
                return False
            for e in ole.listdir(streams=False, storages=True):
                if len(e) != 1 or not e[0].lower().startswith("__attach_version1.0_"):
                    continue
                name = ""
                for tag in ("__substg1.0_3707001F", "__substg1.0_3704001F"):  # 긴 · 짧은 파일 이름 (UTF-16LE)
                    if ole.exists(f"{e[0]}/{tag}"):
                        name = ole.openstream(f"{e[0]}/{tag}").read(1024).decode("utf-16-le", "replace").rstrip("\x00")
                        break
                body = ole.openstream(f"{e[0]}/__substg1.0_37010102").read() if ole.exists(f"{e[0]}/__substg1.0_37010102") else b""
                _check_attachment(body, name)
            return True
    except OSError:
        return False


def _check_tar(data: bytes, mode: str) -> bool:
    """tar(.gz) — 항목 수 · 펼친 크기 상한 안이고, 항목마다 이름 · 앞부분이 실행 파일이 아니다"""
    total = count = 0
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode=mode) as tf:
            for m in tf:
                count += 1
                total += m.size
                if count > ZIP_MAX_ENTRIES or total > ZIP_MAX_UNPACKED:
                    return False
                if not m.isfile():
                    continue
                fh = tf.extractfile(m)
                _entry(fh.read(4) if fh else b"", m.name, fh.read if fh else bytes)
    except (tarfile.TarError, OSError, EOFError, zlib_error):
        return False
    return count > 0


def _is_gz(data: bytes, filename: str) -> bool:
    """.tgz · .tar.gz 는 tar 로 보고, 그 밖의 .gz 는 압축을 풀어 앞부분만 본다"""
    if not data.startswith(b"\x1f\x8b"):
        return False
    lower = filename.lower()
    if lower.endswith((".tgz", ".tar.gz")):
        return _check_tar(data, "r:gz")
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as g:
            head = g.read(512)
            if head[257:262] != b"ustar":
                _entry(head[:4], filename[: -len(".gz")] if lower.endswith(".gz") else filename,  # x.zip.gz 도 압축 안의 압축이다
                       lambda: head[4:] + g.read(ZIP_MAX_UNPACKED))
                return True
    except (OSError, EOFError, zlib_error):
        return False
    return _check_tar(data, "r:gz")  # 이름은 .gz 지만 안은 tar — tar 로 본다 (6차 F15)


class _HeadFactory(WriterFactory):
    """py7zr 가 푼 항목마다 앞 4바이트만 남긴다. 오피스 문서는 안을 봐야 해 전체를 남긴다"""

    def __init__(self):
        self.heads: dict[str, Py7zBytesIO] = {}

    def create(self, filename: str) -> Py7zBytesIO:
        self.heads[filename] = Py7zBytesIO(filename, ZIP_MAX_UNPACKED if _office_ext(filename) else 4)
        return self.heads[filename]


def _check_7z(data: bytes) -> bool:
    """7z — 항목 수 · 펼친 크기 상한 안이고, 항목마다 이름 · 앞부분이 실행 파일이 아니다"""
    if not data.startswith(b"7z\xbc\xaf\x27\x1c"):
        return False
    try:
        with py7zr.SevenZipFile(io.BytesIO(data), max_extract_size=ZIP_MAX_UNPACKED) as z:
            infos = z.list()
            if not infos or len(infos) > ZIP_MAX_ENTRIES or sum(i.uncompressed or 0 for i in infos) > ZIP_MAX_UNPACKED:
                return False
            for i in infos:
                _entry(b"", i.filename)
            if z.needs_password():
                return True  # 내용에 암호 — 이름만 본다 (암호 건 zip 과 같다)
            factory = _HeadFactory()
            z.extractall(factory=factory)
    except (py7zr.exceptions.ArchiveError, py7zr.exceptions.PasswordRequired, OSError, EOFError, ValueError, KeyError):
        return False
    for name, head in factory.heads.items():
        head.seek(0)
        _entry(head.read(4), name, head.read)
    return True


def detect(data: bytes, filename: str, groups: set[str] | None = None) -> tuple[str, str]:
    """(확장자, mime). 받지 않는 종류 · 확장자와 내용이 다르면 415. 검사는 따로 띄운 프로세스에서 한다 (CHECK_SECONDS · CHECK_MEMORY).
    오래 걸릴 수 있으니 async 처리기에서는 run_in_threadpool 로 부른다."""
    head = json.dumps({"filename": filename, "groups": None if groups is None else sorted(groups)}).encode() + b"\n"
    with _CHECK_SLOTS:
        proc = subprocess.Popen(_CHILD, cwd=_BACKEND, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL)
        try:
            watch = psutil.Process(proc.pid)
            feed = threading.Thread(target=_feed, args=(proc, head + data), daemon=True)
            feed.start()
            deadline = time.monotonic() + CHECK_SECONDS
            while proc.poll() is None:
                if time.monotonic() > deadline or _rss(watch) > CHECK_MEMORY:
                    raise _reject()
                time.sleep(0.05)
            out = proc.stdout.read() if proc.returncode == 0 else b""
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            proc.stdout.close()
    try:
        r = json.loads(out)
    except ValueError:
        raise _reject() from None
    if "code" in r:  # 검사 프로세스가 거절한 까닭 · 문구를 그대로 (문구는 번역 열쇠라 응답할 때 번역된다)
        raise ApiError(int(r.get("status") or 415), str(r["code"]), str(r.get("message") or ""))
    if "ext" not in r:
        raise _reject()
    return r["ext"], r["mime"]


def _feed(proc: subprocess.Popen, payload: bytes) -> None:
    try:
        proc.stdin.write(payload)
        proc.stdin.close()
    except OSError:
        pass  # 검사 프로세스가 먼저 끝났다 (끝낸 까닭은 detect 가 본다)


def _rss(p: psutil.Process) -> int:
    try:
        return p.memory_info().rss
    except psutil.Error:
        return 0


def detect_inline(data: bytes, filename: str, groups: set[str] | None = None) -> tuple[str, str]:
    """detect 의 실제 판정 — 이 프로세스에서 한다. 검사 프로세스(doc_check)와 시험만 부른다."""
    # 모든 종류에 먼저 실행 파일 판정 — 확장자를 바꾼 실행 파일 · 스크립트(#! 로 시작하는 .txt), zip 바탕 문서(docx 등) 안의 실행 파일 (2026-12-17)
    attachments.check(data, filename)
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    allowed = TYPES if groups is None else {e: v for g in groups for e, v in GROUPS.get(g, {}).items()}
    if ext not in allowed:
        raise _reject()
    want, mime = allowed[ext]
    if want == "pdf":
        ok = data.startswith(b"%PDF-")
    elif want in ("docx", "xlsx", "pptx", "hwpx", "odt", "ods", "odp"):
        ok = _zip_kind(data) == want or (want in ("docx", "xlsx", "pptx") and _is_encrypted_ooxml(data, want))
        if ok:
            _check_embedded(data)  # 문서 안에 넣은 개체의 실행 파일 (2026-12-18)
    elif want in _OLE_BODY:
        ok = _is_ole_office(data, want)
    elif want == "hwp":
        ok = _is_hwp(data)
    elif want in ("png", "jpeg", "gif", "bmp", "webp", "tiff"):
        ok = _image_kind(data) == want
    elif want == "svg":
        ok = _is_svg(data)
    elif want == "ai":
        ok = data.startswith(b"%PDF-") or _is_ps(data)
    elif want == "eps":
        ok = _is_ps(data) or data.startswith(b"\xc5\xd0\xd3\xc6")
    elif want == "psd":
        ok = data.startswith(b"8BPS")
    elif want == "eml":
        ok = _is_eml(data)
    elif want == "msg":
        ok = _is_msg(data)
    elif want == "zip":
        ok = _is_zip(data)
    elif want == "tar":
        ok = _check_tar(data, "r:")
    elif want == "gz":
        ok = _is_gz(data, filename)
    elif want == "7z":
        ok = _check_7z(data)
    else:
        ok = _is_text(data)
    if not ok:
        raise _reject()
    return ext, mime


def enabled_groups(conn) -> set[str]:
    """시스템 설정에서 켠 묶음 (doc_type_<묶음>, 기본 모두 켬)"""
    from .system_api import get_setting  # 순환 import 를 피한다
    return {g for g in GROUPS if get_setting(conn, f"doc_type_{g}") == "on"}
