"""첨부 파일 판정 (2026-12-17 요청자 지시) — 실행 파일을 막는다. 직접 올리는 첨부는 그 위에 형식 · 내용 검사(doc_types.detect)를 더 한다.

| 보는 것 | 막는 것 |
|---|---|
| 올린 파일 이름의 확장자 | policy.ATTACHMENT_BLOCKED_EXTS (끝의 점 · 공백은 떼고 본다 — Windows 는 `a.exe.` 를 `a.exe` 로 연다) |
| 내용의 머리 | Windows 실행 파일(`MZ`), ELF, Mach-O, Java class, 스크립트(`#!`) — 확장자를 바꿔 올려도 막는다 |
| zip 안의 항목 이름 | 위 확장자 · 위 머리를 가진 항목. 풀지 않고 목록과 각 항목 앞 몇 바이트만 본다. 항목 수 상한 (압축 폭탄) |

- 여기서는 다른 압축(7z · rar 등) · 암호를 건 zip 의 안을 보지 않는다 — 받는다. 직접 올리는 7z 는 doc_types.detect 가 안의 목록을 본다 (rar 는 직접 올리기에서 받지 않는다). 내려받기 전용이라 위키 안에서 열리지 않는다.
- 판정은 이 파일 한 곳이다. 직접 올리기(images_api) · 스페이스 가져오기(project_io)가 같이 쓴다.
"""
from __future__ import annotations

import io
import zipfile

from .errors import ApiError
from .policy import ATTACHMENT_BLOCKED_EXTS

ZIP_MAX_ENTRIES = 5000
# 실행 파일 머리 (파일 앞 바이트)
_MAGIC = (
    b"MZ",                      # Windows PE (exe · dll · scr …)
    b"\x7fELF",                 # Linux 실행 파일
    b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe",  # Mach-O (macOS)
    b"\xca\xfe\xba\xbe",        # Mach-O 묶음 · Java class
    b"#!",                      # 스크립트 (sh · python 등 첫 줄로 실행 방법을 적은 것)
)


def _blocked_name(name: str) -> bool:
    base = name.replace("\\", "/").rsplit("/", 1)[-1].rstrip(" .").lower()
    return "." in base and base.rsplit(".", 1)[-1] in ATTACHMENT_BLOCKED_EXTS


def _blocked_head(head: bytes) -> bool:
    return any(head.startswith(m) for m in _MAGIC)


def _refuse() -> ApiError:
    return ApiError(415, "EXECUTABLE_NOT_ALLOWED", "실행 파일은 올릴 수 없습니다.")


def check(data: bytes, filename: str | None) -> None:
    """실행 파일이면 415. zip 이면 안의 항목도 본다."""
    if _blocked_name(filename or "") or _blocked_head(data[:4]):
        raise _refuse()
    if not zipfile.is_zipfile(io.BytesIO(data)):
        return
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            infos = z.infolist()
            if len(infos) > ZIP_MAX_ENTRIES:
                raise ApiError(415, "ARCHIVE_TOO_MANY_ENTRIES", "압축 파일 안의 항목이 너무 많습니다.")
            for info in infos:
                if info.is_dir():
                    continue
                if _blocked_name(info.filename):
                    raise _refuse()
                if info.flag_bits & 0x1:  # 암호를 건 항목 — 안을 볼 수 없다
                    continue
                try:
                    with z.open(info) as fh:
                        head = fh.read(4)
                except (zipfile.BadZipFile, NotImplementedError, RuntimeError, OSError, EOFError):
                    continue  # 지원하지 않는 압축 방식 등 — 내용은 못 보지만 이름은 위에서 봤다
                if _blocked_head(head):
                    raise _refuse()
    except zipfile.BadZipFile:
        return  # zip 머리만 닮은 파일 — 그냥 파일로 받는다 (위에서 머리는 이미 봤다)
