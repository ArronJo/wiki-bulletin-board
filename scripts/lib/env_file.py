"""branding.env 같은 설정 파일을 명령 실행 없이 글자로만 읽는다 (2026-12-07 보안 점검 L16).

bash 로 `source` 하면 파일을 고칠 수 있는 사람이 서버 계정 권한으로 명령을 실행할 수 있다.
그래서 bash 문법의 좁은 부분만 받는다: `[export ]이름=값`, '…', "…", `#` 주석.
`$` · 백틱(`) 펼치기와 명령 실행은 받지 않는다 — 들어 있으면 오류로 멈춘다.

쓰는 곳: scripts/board-ctl.sh (아래 명령행), scripts/lib/board_ctl_win.py (parse_env_file 직접 호출).

명령행: python3 -I scripts/lib/env_file.py <파일> <이름>...
  고른 이름만 `이름=값` 한 줄씩 찍는다 (없는 이름은 빈 값). 읽지 못하면 까닭을 stderr 로 찍고 종료코드 2.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path


def parse_env_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for no, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = re.fullmatch(r"(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)", line)
        if not m:
            raise ValueError(f"{no}번째 줄을 읽지 못했습니다 (이름=값 형식이 아님): {raw}")
        k, v = m.group(1), m.group(2).strip()
        if v[:1] in ("'", '"'):
            q = v[0]
            end = v.find(q, 1)
            if end < 0:
                raise ValueError(f"{no}번째 줄의 따옴표가 닫히지 않았습니다: {raw}")
            rest = v[end + 1:].strip()
            if rest and not rest.startswith("#"):
                raise ValueError(f"{no}번째 줄의 따옴표 뒤에 다른 글자가 있습니다: {raw}")
            v = v[1:end]
            if q == '"' and ("$" in v or "`" in v):
                raise ValueError(f"{no}번째 줄: $ · ` 펼치기는 받지 않습니다 (값을 그대로 적으세요): {raw}")
        else:
            v = re.sub(r"\s+#.*$", "", v)
            if any(c in v for c in " $`;&|<>()"):
                raise ValueError(f"{no}번째 줄: 공백 · $ · ` · ; · & · | · < · > · 괄호가 있으면 작은따옴표로 묶으세요: {raw}")
        out[k] = v
    return out


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("사용법: env_file.py <파일> <이름>...", file=sys.stderr)
        return 1
    try:
        values = parse_env_file(Path(argv[0]))
    except (OSError, ValueError, UnicodeDecodeError) as e:
        print(e, file=sys.stderr)
        return 2
    for k in argv[1:]:
        print(f"{k}={values.get(k, '')}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
