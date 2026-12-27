#!/usr/bin/env bash
# 최초 등록 토큰 보기 — primary-owner 를 처음 등록할 때 쓴다. 인자 없이 실행한다 (어느 폴더에서든).
#
# - 토큰은 서버 콘솔 출력(<데이터 폴더>/run/console.log)에만 있다. 그 위치를 이 순서로 찾는다
#     1. WIKI_DATA_DIR 을 줬으면 그 폴더
#     2. 떠 있는 서버(board-ctl.sh _run)가 실제로 쓰고 있는 콘솔 파일
#     3. 기본 위치 — 소스 폴더 옆 <소스 폴더 이름>-data (board-ctl.sh 와 같은 규칙)
# - 토큰 세 줄만 표준 출력으로, 안내 · 오류는 표준 오류로 낸다
# - 종료코드: 0 쓸 수 있는 토큰을 보였다 · 1 없다(이미 등록함 · 만료 · 폐기 · 콘솔 없음)
if [ -z "${BASH_VERSION:-}" ]; then
  if command -v bash >/dev/null 2>&1; then exec bash "$0" "$@"; fi
  echo "bash 가 필요하다." >&2
  exit 1
fi
set +o posix 2>/dev/null || true
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CTL="$ROOT/scripts/board-ctl.sh"

fail() {
  echo "[show-token] 오류: $1" >&2
  [ -n "${2:-}" ] && echo "[show-token] 대안: $2" >&2
  exit 1
}

case "${1:-}" in
  "") ;;
  help|-h|--help) sed -n '2,9s/^# \{0,1\}//p' "${BASH_SOURCE[0]}"; exit 0 ;;
  *) fail "인자를 받지 않습니다: $1" "$0 --help" ;;
esac

# 떠 있는 서버의 표준 출력이 가리키는 파일 — board-ctl.sh start 가 콘솔 파일로 돌려 둔다.
# Linux · WSL 은 /proc, macOS 는 lsof 로 본다. 둘 다 없으면 빈 값이고 기본 위치를 쓴다
running_consoles() {
  local pid path
  for pid in $(ps -A -o pid= -o command= 2>/dev/null | awk -v s="$CTL _run" 'index($0, s) && !/awk/ {print $1}'); do
    path=""
    if [ -d /proc/self/fd ]; then
      path="$(readlink "/proc/$pid/fd/1" 2>/dev/null || true)"
    elif command -v lsof >/dev/null 2>&1; then
      path="$(lsof -a -p "$pid" -d 1 -Fn 2>/dev/null | sed -n 's/^n//p' | head -n 1 || true)"
    fi
    case "$path" in */run/console.log) printf '%s\n' "$path" ;; esac
  done | sort -u
}

DEFAULT="$(dirname "$ROOT")/$(basename "$ROOT")-data/run/console.log"
if [ -n "${WIKI_DATA_DIR:-}" ]; then
  CONSOLE="${WIKI_DATA_DIR%/}/run/console.log"
else
  found="$(running_consoles || true)"
  if [ -z "$found" ] || printf '%s\n' "$found" | grep -qxF "$DEFAULT"; then
    CONSOLE="$DEFAULT"
  elif [ "$(printf '%s\n' "$found" | wc -l)" -eq 1 ]; then
    CONSOLE="$found"
  else
    printf '%s\n' "$found" | sed 's/^/  /' >&2
    fail "떠 있는 서버가 여럿입니다 (위 목록)" "WIKI_DATA_DIR=<run 의 윗 폴더> $0"
  fi
fi
[ -f "$CONSOLE" ] || fail "콘솔 출력이 없습니다: $CONSOLE" "$CTL start (데이터 폴더를 바꿔 쓰면 WIKI_DATA_DIR 도 함께)"
[ -r "$CONSOLE" ] || fail "콘솔 출력을 읽을 권한이 없습니다: $CONSOLE" "서버를 띄운 계정으로 실행하세요"
echo "콘솔: $CONSOLE" >&2

# 토큰이 아직 쓸 수 있는지는 DB 가 안다 (읽기 전용): done 등록 끝남 · active 유효한 토큰 있음 · none 없음 · 빈 값 모름
DB="$(dirname "$(dirname "$CONSOLE")")/db/wiki.sqlite3"
PY="$ROOT/backend/.venv/bin/python"; [ -x "$PY" ] || PY="$(command -v python3 || true)"
state=""
if [ -n "$PY" ] && [ -f "$DB" ]; then
  state="$("$PY" -I - "$DB" 2>/dev/null <<'PY' || true
import pathlib, sqlite3, sys
from datetime import datetime, timezone
c = sqlite3.connect(pathlib.Path(sys.argv[1]).resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
if c.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
    print("done")
else:
    n = c.execute("SELECT COUNT(*) FROM setup_tokens WHERE used_at IS NULL AND revoked_at IS NULL AND expires_at > ?", (now,)).fetchone()[0]
    print("active" if n else "none")
PY
)"
fi

[ "$state" != "done" ] || fail "이미 최초 등록이 끝났습니다 — 토큰이 더 나오지 않습니다" \
  "비밀번호를 잊었으면 $ROOT/scripts/wiki-admin.sh reset-password <아이디>"

# 마지막에 찍힌 토큰 (화면에서 다시 발급하면 한 콘솔에 여러 번 찍힌다)
block="$(grep -A 2 '==== 최초 등록 토큰 ====' "$CONSOLE" | tail -n 3 || true)"
REISSUE="$CTL restart 후 다시 실행하세요"
if [ -z "$block" ]; then
  # 유효한 토큰이 남아 있는 동안 서버를 다시 띄우면 콘솔만 새로 써지고 토큰은 다시 찍히지 않는다
  [ "$state" != "active" ] || fail "전에 발급한 토큰이 아직 유효해 콘솔에 다시 찍히지 않았습니다" "5분 뒤 $REISSUE"
  fail "콘솔에 토큰이 없습니다" "$REISSUE"
fi
expires="$(printf '%s\n' "$block" | sed -n 's/.*만료(UTC): *//p')"
if [ "$state" = "none" ] || [[ "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$expires" ]]; then
  fail "토큰이 만료됐거나 폐기됐습니다 (만료 UTC $expires)" "$REISSUE"
fi
printf '%s\n' "$block"
