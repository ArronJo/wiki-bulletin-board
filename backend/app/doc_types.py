"""업무 문서 종류 판정 (타임라인 문서, 2026-12-02 요청자 지시) — 확장자가 아니라 내용으로 판정한다.

| 종류 | 확장자 | 내용 판정 (검증된 구현) |
|---|---|---|
| PDF | .pdf | 머리 `%PDF-` |
| Word · Excel · PowerPoint | .docx · .xlsx · .pptx | zipfile — `[Content_Types].xml` + 본문 부품(word/document.xml 등). 매크로(vbaProject.bin · macroEnabled)는 거부 |
| 한글 | .hwpx | zipfile — `mimetype` 이 `application/hwp+zip`. 스크립트(매크로) 폴더 `Scripts/` 가 있으면 거부 |
| 한글 | .hwp | olefile — OLE 문서의 `FileHeader` 가 `HWP Document File` 로 시작. 스크립트(매크로) 저장소 `Scripts` 가 있거나 FileHeader 속성의 '스크립트 저장' 비트가 켜져 있으면 거부 |
| 이미지 | .png · .jpg · .jpeg | pillow — 열어서 PNG · JPEG 인지 |
| 글자 | .txt · .csv · .md | NUL 이 없고 UTF-8(또는 CP949)로 읽힌다 |
| 압축 | .zip | zipfile 로 열리고, 항목 수 · 펼친 크기가 상한 안이다 |

모든 종류는 먼저 attachments.check (페이지 첨부와 같은 실행 파일 판정 — 내용 머리 · zip 안 항목)를 거친다 (2026-12-17).

- 확장자와 내용이 같은 종류여야 받는다 (.pdf 인데 내용이 zip 이면 거부).
- 압축(zip) 문서는 풀지 않고 목록만 본다. 한 파일 안의 항목 수 · 펼친 크기가 크면 거부한다 (압축 폭탄).
- 내려줄 때는 언제나 '내려받기'(attachment)로만 준다 — 브라우저가 열어서 실행하지 않게.
"""

from __future__ import annotations

import io
import zipfile

import olefile
from PIL import Image

from . import attachments
from .errors import ApiError

ZIP_MAX_ENTRIES = 5000
ZIP_MAX_UNPACKED = 500 * 1024 * 1024

# 확장자 → (종류, mime)
TYPES: dict[str, tuple[str, str]] = {
    "pdf": ("pdf", "application/pdf"),
    "docx": ("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "xlsx": ("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "pptx": ("pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
    "hwpx": ("hwpx", "application/hwp+zip"),
    "hwp": ("hwp", "application/x-hwp"),
    "png": ("png", "image/png"),
    "jpg": ("jpeg", "image/jpeg"),
    "jpeg": ("jpeg", "image/jpeg"),
    "txt": ("text", "text/plain; charset=utf-8"),
    "csv": ("text", "text/csv; charset=utf-8"),
    "md": ("text", "text/markdown; charset=utf-8"),
    "zip": ("zip", "application/zip"),
}
ACCEPT = ",".join(f".{e}" for e in TYPES)  # 화면 파일 고르기 칸에 그대로 쓴다

_OOXML_PART = {"docx": "word/document.xml", "xlsx": "xl/workbook.xml", "pptx": "ppt/presentation.xml"}


def _reject() -> ApiError:
    return ApiError(415, "UNSUPPORTED_FILE",
                    "PDF · Word · Excel · PowerPoint · 한글 · 텍스트 · PNG · JPEG · ZIP 파일만 올릴 수 있습니다. 매크로가 든 문서는 받지 않습니다.")


def _zip_kind(data: bytes) -> str | None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            infos = z.infolist()
            if len(infos) > ZIP_MAX_ENTRIES or sum(i.file_size for i in infos) > ZIP_MAX_UNPACKED:
                return None
            names = {i.filename for i in infos}
            if "mimetype" in names and z.getinfo("mimetype").file_size < 100:
                if z.read("mimetype").strip() == b"application/hwp+zip":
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
    """열리는 zip 이고, 항목 수 · 펼친 크기가 상한 안이다"""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            infos = z.infolist()
            if len(infos) > ZIP_MAX_ENTRIES or sum(i.file_size for i in infos) > ZIP_MAX_UNPACKED:
                return False
    except (zipfile.BadZipFile, OSError, RuntimeError):
        return False
    return True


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
    return {"PNG": "png", "JPEG": "jpeg"}.get(fmt or "")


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


def detect(data: bytes, filename: str) -> tuple[str, str]:
    """(확장자, mime). 받지 않는 종류 · 확장자와 내용이 다르면 415."""
    # 모든 종류에 먼저 실행 파일 판정 — 확장자를 바꾼 실행 파일 · 스크립트(#! 로 시작하는 .txt), zip 바탕 문서(docx 등) 안의 실행 파일 (2026-12-17)
    attachments.check(data, filename)
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in TYPES:
        raise _reject()
    want, mime = TYPES[ext]
    if want == "pdf":
        ok = data.startswith(b"%PDF-")
    elif want in ("docx", "xlsx", "pptx", "hwpx"):
        ok = _zip_kind(data) == want
    elif want == "hwp":
        ok = _is_hwp(data)
    elif want in ("png", "jpeg"):
        ok = _image_kind(data) == want
    elif want == "zip":
        ok = _is_zip(data)
    else:
        ok = _is_text(data)
    if not ok:
        raise _reject()
    return ext, mime
