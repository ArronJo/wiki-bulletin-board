"""키 묶음 파일 — 한 파일에 키 여러 버전을 둔다 (2026-12-09 요청자 지시 — 감사 로그 키 · 비밀값 키 교체).

| 형식 | 뜻 |
|---|---|
| `<버전> <키 16진수>` 한 줄에 하나 | 키 묶음. `#` 줄은 주석 (비밀번호 페퍼 키 passwords.py 와 같은 꼴) |
| 16진수 한 줄만 | 예전 형식 — 1번 키로 읽는다. 키를 바꾸기 전까지는 파일을 고치지 않는다 |

가장 큰 버전이 '지금 키' 다. 새 버전을 더할 때는 임시 파일(600)에 다 쓴 뒤 제자리로 옮긴다 — 쓰다 멈춰도 반쪽 파일이 남지 않게.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

_LINE = re.compile(r"^([1-9][0-9]{0,3})\s+([0-9a-fA-F]+)$")


class KeyringError(RuntimeError):
    """키 파일을 읽을 수 없다 (형식 · 길이)."""


def parse(text: str, key_bytes: int, where: str) -> dict[int, bytes]:
    lines = [x.strip() for x in text.splitlines() if x.strip() and not x.strip().startswith("#")]
    if len(lines) == 1 and " " not in lines[0]:  # 예전 형식 — 키 하나
        lines = [f"1 {lines[0]}"]
    keys: dict[int, bytes] = {}
    for line in lines:
        m = _LINE.match(line)
        try:
            key = bytes.fromhex(m.group(2)) if m else b""
        except ValueError:
            key = b""
        if not m or len(key) != key_bytes or int(m.group(1)) in keys:
            raise KeyringError(f"키 파일 형식이 맞지 않습니다: {where}")
        keys[int(m.group(1))] = key
    if not keys:
        raise KeyringError(f"키 파일에 키가 없습니다: {where}")
    return keys


def read(path: Path, key_bytes: int) -> dict[int, bytes]:
    return parse(path.read_text(encoding="utf-8"), key_bytes, str(path))


def write(path: Path, keys: dict[int, bytes], comment: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    tmp = path.with_name(path.name + ".new")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    # newline: 어느 OS 에서나 \n — 키 파일 바이트가 OS 마다 다르면 keys import 가 "다른 키" 로 본다
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(f"# {comment}\n")
        for ver in sorted(keys):
            f.write(f"{ver} {keys[ver].hex()}\n")
    os.replace(tmp, path)


def add_version(path: Path, key_bytes: int, new_key: bytes, comment: str) -> tuple[int, int]:
    """새 버전을 더한다 (옛 버전은 남긴다). (옛 지금 버전, 새 지금 버전)."""
    keys = read(path, key_bytes)
    old = max(keys)
    keys[old + 1] = new_key
    write(path, keys, comment)
    return old, old + 1
