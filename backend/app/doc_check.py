"""업로드 내용 검사 프로세스 (doc_types.detect 가 띄운다). 입력: 첫 줄 JSON {filename, groups}, 그 뒤 파일 내용. 출력: JSON 한 줄."""

from __future__ import annotations

import json
import sys

from . import doc_types
from .errors import ApiError


def main() -> None:
    head = json.loads(sys.stdin.buffer.readline())
    data = sys.stdin.buffer.read()
    groups = None if head["groups"] is None else set(head["groups"])
    try:
        ext, mime = doc_types.detect_inline(data, head["filename"], groups)
        out = {"ext": ext, "mime": mime}
    except ApiError as e:
        out = {"code": e.code, "status": e.status, "message": e.message}
    sys.stdout.write(json.dumps(out))


if __name__ == "__main__":
    main()
