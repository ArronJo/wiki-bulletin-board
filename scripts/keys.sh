#!/usr/bin/env bash
if [ -z "${BASH_VERSION:-}" ]; then
  if command -v bash >/dev/null 2>&1; then exec bash "$0" "$@"; fi
  echo "bash 가 필요하다." >&2
  exit 1
fi
set +o posix 2>/dev/null || true
# 서버 키 — 만들기(create) · 암호 건 파일로 내보내기(export) · 들여오기(import). 사용법은 인자 없이 실행하면 나온다.
# 설명: scripts/docs/06. keys.html · Windows 는 scripts\keys.bat
#
# - 키는 모두 키 폴더 하나에 있다 (기본 ~/.config/wiki-bulletin-board/, conf/keys.env 의 WIKI_KEY_DIR). 위치는 backend/app/config.py 가 정한다
# - 실제 일: 만들기 backend/app/keygen.py · 내보내기/들여오기 backend/app/cli.py (암호화 backend/app/key_backup.py)
# - 안내 글(사용법 · 오류)은 scripts/lib/keys_usage.py 한 곳에 있다 — keys.bat 과 같은 글을 쓴다
# - 백업 암호는 화면에 보이지 않게 입력받는다. 인자로 받지 않는다 (ps 에 보인다)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/backend/.venv/bin/python"

[ -x "$PY" ] || { echo "운영 가상환경이 없습니다: $PY — 먼저 ./scripts/build.sh" >&2; exit 1; }
# 안내: usage(종료 0) · missing · unknown <명령> · nofile (stderr, 종료 1)
say() { WIKI_PROG=keys.sh "$PY" "$ROOT/scripts/lib/keys_usage.py" "$@"; }

abs() { case "$1" in /*) echo "$1" ;; *) echo "$PWD/$1" ;; esac; }

case "${1:-}" in
  create)
    shift
    cd "$ROOT/backend" && exec "$PY" -m app.keygen create "$@"
    ;;
  export)
    [ -n "${2:-}" ] || { say nofile; exit 1; }
    file="$(abs "$2")"
    cd "$ROOT/backend" && exec "$PY" -m app.cli keys-export "$file"
    ;;
  import)
    [ -n "${2:-}" ] || { say nofile; exit 1; }
    file="$(abs "$2")"; shift 2
    cd "$ROOT/backend" && exec "$PY" -m app.cli keys-import "$file" "$@"
    ;;
  help|-h|--help) say usage; exit 0 ;;
  "") say missing; exit 1 ;;
  *) say unknown "$1"; exit 1 ;;
esac
