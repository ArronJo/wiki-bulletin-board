"""업로드 파일(이미지 · 첨부 파일 · 타임라인 문서)을 디스크에 암호문으로 읽고 쓰는 한 곳 (2026-12-04 요청자 지시).

암호 구현은 secret_store.FileBox (KCMVP 교체 경계). 여기는 파일에 쓰고 읽는 일만 한다.

| 하는 일 | 함수 |
|---|---|
| 기동 때 키를 받는다 | install — main.py 가 secret_store.prepare 다음에 부른다 |
| 암호문으로 쓴다 | write — image_store.write 가 부른다. 임시 파일에 쓴 뒤 이름을 바꿔 반쯤 쓴 파일이 남지 않게 |
| 풀어서 읽는다 | read — 화면에 보여 주기 · 내려받기 · 내보내기 |
| 예전 평문 파일을 암호문으로 | seal_existing — 기동 때 한 번. 여러 번 돌려도 결과가 같다 |
| 조각 받기(Range) | range_response — 풀어 둔 내용에서 요청한 조각만 돌려준다 |

키가 설치되지 않았으면 읽기 · 쓰기를 거절한다 — 평문으로 조용히 돌아가지 않는다.
한계: 암호문으로 바꾸기 전 평문이 있던 디스크 자리 · 그 전에 만든 백업에는 평문이 남는다 (docs/07 §3).
"""

from __future__ import annotations

import logging
import os
import re
import secrets
from pathlib import Path

from fastapi import Request, Response

from .errors import ApiError
from . import secret_store
from .secret_store import FileBox, FileSealError

log = logging.getLogger("wiki.file_store")

_box: FileBox | None = None


class FileStoreError(RuntimeError):
    """키가 설치되지 않았다 (기동 순서 오류)."""


def install(box: FileBox) -> None:
    global _box
    _box = box


def _need() -> FileBox:
    if _box is None:
        raise FileStoreError("파일 암호화 키가 설치되지 않았습니다 (file_store.install).")
    return _box


def _atomic(path: Path, data: bytes) -> None:
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def write(path: Path, data: bytes) -> None:
    _atomic(path, _need().seal(data))


def read(path: Path) -> bytes:
    """풀어 읽는다. 없으면 FileNotFoundError, 열 수 없으면 FileSealError."""
    return _need().open(path.read_bytes())


def seal_existing(uploads: Path) -> int:
    """uploads 아래의 평문 파일 · 옛 판 · 옛 키로 암호화된 파일을 지금 판 · 지금 키로 바꾼다. 바꾼 수.
    옛 판은 열어서 다시 쓴다 (알고리즘 교체 — secret_store.FILE_SUITES). 모르는 판은 건드리지 않는다 (열 때 거절된다)"""
    box = _need()
    n = 0
    if not uploads.exists():
        return 0
    for f in uploads.rglob("*"):
        if not f.is_file() or f.is_symlink() or f.name.startswith("."):
            continue
        with f.open("rb") as fh:
            head = fh.read(box.head_size())
        if box.is_current(head):
            continue
        data = f.read_bytes()
        if box.is_sealed(head):
            data = box.open(data)  # 옛 판 · 옛 키 → 지금 판 · 지금 키
        elif secret_store.file_slot(head) is not None:
            log.error("모르는 판 · 키로 암호화된 업로드 파일 — 그대로 둔다: %s", f.name)
            continue
        _atomic(f, box.seal(data))
        n += 1
    return n


def disposition(name: str, kind: str = "attachment") -> str:
    """Content-Disposition — FileResponse(filename=) 와 같은 규칙 (한글 이름은 RFC 5987 filename*)."""
    from urllib.parse import quote
    q = quote(name)
    return f"{kind}; filename*=utf-8''{q}" if q != name else f'{kind}; filename="{name}"'


_RANGE = re.compile(r"bytes=(\d*)-(\d*)$")


def range_response(request: Request, data: bytes, media_type: str, headers: dict) -> Response:
    """Range 요청(한 조각)이면 206, 아니면 200 전체. 파일 응답(FileResponse)과 같은 머리글을 붙인다."""
    size = len(data)
    base = {**headers, "Accept-Ranges": "bytes"}
    raw = request.headers.get("range")
    if not raw:
        return Response(data, media_type=media_type, headers={**base, "Content-Length": str(size)})
    m = _RANGE.match(raw.strip())
    if not m or (m.group(1) == "" and m.group(2) == ""):
        raise ApiError(416, "RANGE_NOT_SATISFIABLE", "요청한 범위를 줄 수 없습니다.")
    if m.group(1) == "":  # 끝에서 N 바이트
        start, end = max(0, size - int(m.group(2))), size - 1
    else:
        start = int(m.group(1))
        end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
    if start >= size or start > end:
        return Response(status_code=416, headers={**base, "Content-Range": f"bytes */{size}"})
    part = data[start:end + 1]
    return Response(part, status_code=206, media_type=media_type,
                    headers={**base, "Content-Range": f"bytes {start}-{end}/{size}", "Content-Length": str(len(part))})


__all__ = ["FileSealError", "FileStoreError", "install", "read", "write", "seal_existing", "range_response"]
