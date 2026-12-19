#!/usr/bin/env bash
# macOS(Apple Silicon)용 실행 폴더를 zip 으로 만든다. 받는 사람은 아무것도 설치하지 않는다. 설명: scripts/docs/04. dist.html
#
# - 이 PC에 설치된 Python · Node.js · nginx 를 함께 넣는다 (새로 내려받지 않는다)
#   Python 은 backend/.venv 가 쓰는 것을 그대로 넣는다 — uv 독립 빌드(python-build-standalone)여야 한다. 폴더째 옮겨도 돈다
# - 내 DB · 이미지 · 키 · 인증서는 넣지 않는다. 받는 사람은 빈 위키로 시작한다
# - 사용자 매뉴얼(docs/manual/dist — HTML · 위키 가져오기용 zip)을 '매뉴얼/' 에 함께 넣는다. 먼저 ./scripts/manual.sh build
# - 회사 설정은 예시 파일(conf/branding.env.example)만 넣는다. 회사 이름 · 로고 · 글꼴 파일은 넣지 않는다 (2026-11-26 요청자 지시)
# - 결과는 프로젝트의 dist/ 에 만든다 (.gitignore 제외). iCloud 로 이어진 폴더에는 만들지 않는다
# - 먼저 ./scripts/build.sh 로 빌드해 둔다
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NAME="wiki-macos-arm64"

usage() {
  cat <<EOF2
사용법: $(basename "$0") <명령>

  build   dist/ 에 실행 폴더와 zip 을 만든다 (먼저 ./scripts/build.sh)
  help    이 안내
EOF2
}

fail() { echo "$*" >&2; exit 1; }

cmd_build() {
  local out="$ROOT/dist"
  mkdir -p "$out"; out="$(cd "$out" && pwd -P)"
  case "$out" in *"/Mobile Documents/"*) fail "iCloud 폴더에는 만들지 않습니다: $out" ;; esac
  [ "$(uname -s)" = "Darwin" ] && [ "$(uname -m)" = "arm64" ] || fail "macOS Apple Silicon 에서만 만들 수 있습니다."
  [ -f "$ROOT/frontend/.next/standalone/server.js" ] || fail "빌드가 없습니다. 먼저 ./scripts/build.sh"
  [ -x "$ROOT/backend/.venv/bin/python" ] || fail "backend/.venv 가 없습니다. 먼저 ./scripts/build.sh"
  local manual_dir="$ROOT/docs/manual/dist"
  [ -f "$manual_dir/위키 사용자 매뉴얼.html" ] && [ -f "$manual_dir/위키 사용자 매뉴얼 (가져오기용).zip" ] \
    || fail "[dist] 오류: 사용자 매뉴얼이 없습니다 ($manual_dir)
[dist] 대안: ./scripts/manual.sh build && ./scripts/dist.sh build"
  local py_home py_ver
  # 운영 가상환경이 실제로 쓰는 파이썬 (예: ~/.local/share/uv/python/cpython-3.12.16-macos-aarch64-none · 3.12)
  py_home="$("$ROOT/backend/.venv/bin/python" -I -c 'import sys;print(sys.base_prefix)')"
  py_ver="$("$ROOT/backend/.venv/bin/python" -I -c 'import sys;print("%d.%d" % sys.version_info[:2])')"
  [ -x "$py_home/bin/python$py_ver" ] && [ -d "$py_home/lib/python$py_ver" ] && [ -f "$py_home/BUILD" ] || {
    echo "backend/.venv 의 파이썬이 uv 독립 빌드가 아닙니다: $py_home" >&2
    echo "대안: rm -rf backend/.venv backend/.venv-build && WIKI_PYTHON=\"\$(uv python find 3.12)\" ./scripts/build.sh" >&2
    exit 1; }
  local node_bin nginx_bin node_home nginx_home stage
  node_bin="$(python3 -I -c 'import os,shutil;print(os.path.realpath(shutil.which("node")))')"
  nginx_bin="$(python3 -I -c 'import os,shutil;print(os.path.realpath(shutil.which("nginx")))')"
  node_home="$(dirname "$(dirname "$node_bin")")"; nginx_home="$(dirname "$(dirname "$nginx_bin")")"
  stage="$out/.$NAME.stage"
  rm -rf "$stage"; mkdir -p "$stage/app/backend/.venv/bin" "$stage/app/scripts" "$stage/app/frontend/.next" \
    "$stage/runtime/node" "$stage/runtime/nginx" "$stage/bin" "$stage/licenses"

  echo "[1/5] 위키 복사"
  rsync -a --exclude '__pycache__' --exclude '*.pyc' "$ROOT/backend/app" "$stage/app/backend/"
  rsync -a --exclude '__pycache__' --exclude '*.pyc' --exclude 'pip' --exclude 'pip-*' \
    "$ROOT/backend/.venv/lib/python$py_ver/site-packages/" "$stage/app/backend/site-packages/"
  rsync -a --exclude '.env*' "$ROOT/frontend/.next/standalone" "$stage/app/frontend/.next/"
  rsync -a --exclude '.deps-stamp' "$ROOT/collab/server.mjs" "$ROOT/collab/package.json" "$ROOT/collab/node_modules" "$stage/app/collab/" 2>/dev/null || {
    mkdir -p "$stage/app/collab"; rsync -a --exclude '.deps-stamp' "$ROOT/collab/server.mjs" "$ROOT/collab/package.json" "$ROOT/collab/node_modules" "$stage/app/collab/"; }
  mkdir -p "$stage/app/scripts/lib"
  cp "$ROOT/scripts/board-ctl.sh" "$ROOT/scripts/pwa-local.sh" \
     "$ROOT/scripts/keys.sh" "$ROOT/scripts/db-backup.sh" "$stage/app/scripts/"
  cp "$ROOT/scripts/lib/nginx.conf.template" "$ROOT/scripts/lib/nginx-tls.conf" "$ROOT/scripts/lib/nginx-tls-level"*.conf "$ROOT/scripts/lib/nginx-tls-classic.conf" "$stage/app/scripts/lib/"
  # 회사 설정은 예시만 — 받는 사람이 conf/branding.env 로 복사해 고친다 (board-ctl.sh BRAND_FILE)
  mkdir -p "$stage/app/conf" "$stage/매뉴얼"
  cp "$ROOT/conf/branding.env.example" "$stage/app/conf/"
  cp "$manual_dir/위키 사용자 매뉴얼.html" "$manual_dir/위키 사용자 매뉴얼 (가져오기용).zip" "$stage/매뉴얼/"
  # 빌드 기록에 남은 이 PC의 경로를 지운다
  grep -rlI -F "$ROOT" "$stage/app" 2>/dev/null | while IFS= read -r f; do
    LC_ALL=C sed -i '' "s|$ROOT|/opt/wiki|g" "$f"
  done

  echo "[2/5] 실행 환경 복사"
  # 실행에 필요 없는 것(시험 · IDLE · Tk · 헤더 · pip)은 뺀다. bin/ 에서는 python<버전> 하나만 넣는다
  rsync -a --exclude '__pycache__' --exclude '*.pyc' --include 'bin/' --include "bin/python$py_ver" --exclude 'bin/*' \
    --exclude "lib/python$py_ver/test" --exclude "lib/python$py_ver/idlelib" --exclude "lib/python$py_ver/tkinter" \
    --exclude "lib/python$py_ver/ensurepip" --exclude "lib/python$py_ver/site-packages/*" --exclude "lib/python$py_ver/config-*" \
    --exclude 'lib/tcl*' --exclude 'lib/tk*' --exclude 'lib/itcl*' --exclude 'lib/thread*' --exclude 'lib/libtcl*' --exclude 'lib/libtk*' \
    --exclude 'lib/pkgconfig' --exclude 'include' --exclude 'share' --exclude 'lib-dynload/_tkinter*' \
    "$py_home/" "$stage/runtime/python/"
  # uv 가 설치하며 빌드 설정 기록(_sysconfigdata*.py)에 이 PC의 설치 경로를 적는다. 실행에는 쓰지 않는 기록이라
  # 다른 PC 기준의 자리표시 경로로 바꾼다 — 그대로 두면 아래 [4/5] 검사가 '이 PC 경로' 로 막는다
  find "$stage/runtime/python/lib/python$py_ver" -maxdepth 1 -name '_sysconfigdata_*.py' -print0 | while IFS= read -r -d '' f; do
    LC_ALL=C sed -i '' "s|$py_home|/opt/wiki/runtime/python|g" "$f"
  done
  cp "$node_bin" "$stage/runtime/node/node"
  cp "$nginx_bin" "$stage/runtime/nginx/nginx"
  chmod u+w "$stage/runtime/node/node" "$stage/runtime/nginx/nginx"

  echo "[3/5] 다른 PC에서 돌도록 경로 고치기"
  python3 -I "$ROOT/scripts/lib/dist-macos-relocate.py" "$stage" "$py_home"

  cat > "$stage/app/backend/.venv/bin/python" <<W
#!/bin/bash
# 배포본의 Python 을 위키 패키지와 함께 실행한다
B="\$(cd "\$(dirname "\${BASH_SOURCE[0]}")/../.." && pwd)"
R="\$(cd "\$B/../../runtime/python" && pwd)"
export PYTHONHOME="\$R" PYTHONPATH="\$B/site-packages" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
exec "\$R/bin/python$py_ver" "\$@"
W
  cat > "$stage/app/backend/.venv/bin/uvicorn" <<'W'
#!/bin/bash
exec "$(dirname "${BASH_SOURCE[0]}")/python" -m uvicorn "$@"
W
  chmod +x "$stage/app/backend/.venv/bin/python" "$stage/app/backend/.venv/bin/uvicorn"

  cat > "$stage/bin/wiki-ctl.sh" <<'W'
#!/bin/bash
# 배포본 위키 제어. 인자 없이 실행하면 사용법이 나온다
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# API 주소가 빌드에 8300 으로 고정돼 있다. 포트를 바꾸면 화면이 같은 PC의 다른 위키 API 에 붙으므로 바꾸지 못하게 한다
unset WIKI_WEB_PORT WIKI_NEXT_PORT WIKI_API_PORT WIKI_COLLAB_PORT WIKI_BACKEND_URL
HOME_DIR="$HOME/.wiki-bulletin-board"   # nginx 설정에 들어가므로 공백이 없는 곳에 둔다
export WIKI_DATA_DIR="$HOME_DIR/data"
export WIKI_KEY_DIR="$HOME_DIR/keys"
export WIKI_NGINX="$HERE/runtime/nginx/nginx"
export PATH="$HERE/runtime/node:/usr/bin:/bin:/usr/sbin:/sbin"
CTL="$HERE/app/scripts/pwa-local.sh"
URL="http://localhost:${WIKI_WEB_PORT:-3300}/"

usage() {
  cat <<EOF2
사용법: $(basename "$0") <명령>

  start [--no-open]  위키를 띄우고 브라우저를 연다 (이 PC 에서만 접속)
  stop               멈춘다
  restart            다시 띄운다
  status             상태 (종료코드: 0 돌고 있음 · 3 멈춤 · 1 이상)
  tail [줄수]        콘솔 출력을 따라 본다
  help               이 안내

데이터와 키: $HOME_DIR
EOF2
}

check_os() {
  [ "$(uname -m)" = "arm64" ] || { echo "이 배포본은 Apple Silicon Mac 전용입니다." >&2; exit 1; }
  local major; major="$(sw_vers -productVersion | cut -d. -f1)"
  [ "$major" -ge 26 ] || { echo "macOS 26 이상이 필요합니다 (지금: $(sw_vers -productVersion))." >&2; exit 1; }
}

show_setup() {
  local status token
  status="$(curl -s --max-time 3 "${URL}api/setup/status" || true)"
  case "$status" in *'"needs_setup":true'*) ;; *) return 0 ;; esac
  curl -s --max-time 3 -X POST -H "Origin: ${URL%/}" "${URL}api/setup/token" >/dev/null || true
  sleep 1
  token="$(sed -n 's/.*토큰[[:space:]]*:[[:space:]]*\([A-Z0-9-]*\).*/\1/p' "$WIKI_DATA_DIR/run/console.log" 2>/dev/null | tail -1)"
  echo
  echo "처음 실행입니다. 브라우저 화면에 아래 등록 토큰을 넣고 관리자 계정을 만드세요."
  echo "  등록 토큰: ${token:-확인 실패 — $WIKI_DATA_DIR/run/console.log}"
  echo "  토큰은 5분 동안 유효합니다."
}

case "${1:-}" in
  start)
    check_os
    mkdir -p "$HOME_DIR"; chmod 700 "$HOME_DIR"
    "$CTL" start --no-tail
    show_setup
    [ "${2:-}" = "--no-open" ] || open "$URL"
    ;;
  stop|status) exec "$CTL" "$1" ;;
  restart) check_os; "$CTL" restart --no-tail ;;
  tail) exec "$CTL" tail "${2:-}" ;;
  help|-h|--help) usage ;;
  "") usage; exit 1 ;;
  *) echo "알 수 없는 명령: $1" >&2; echo >&2; usage >&2; exit 1 ;;
esac
W
  chmod +x "$stage/bin/wiki-ctl.sh"
  printf '%s\n' '#!/bin/bash' 'cd "$(dirname "$0")"' './bin/wiki-ctl.sh start' 'echo' 'read -r -p "이 창은 닫아도 위키는 계속 돕니다. Enter 를 누르면 닫습니다." _' > "$stage/시작.command"
  printf '%s\n' '#!/bin/bash' 'cd "$(dirname "$0")"' './bin/wiki-ctl.sh stop' 'echo' 'read -r -p "Enter 를 누르면 닫습니다." _' > "$stage/중지.command"
  chmod +x "$stage/시작.command" "$stage/중지.command"
  cat > "$stage/사용법.txt" <<'W'
위키 실행 방법 (macOS 26 이상, Apple Silicon)

1. 처음 한 번: 터미널 앱에서 아래를 입력하고, 끝에 이 폴더를 끌어다 놓은 뒤 Enter
   (인터넷으로 받은 파일의 차단 표시를 없앤다)

   xattr -dr com.apple.quarantine

2. 시작.command 를 더블클릭한다
3. 처음이면 터미널에 나온 등록 토큰을 브라우저 화면에 넣고 관리자 계정을 만든다
4. 끝낼 때는 중지.command 를 더블클릭한다

주소: http://localhost:3300 (이 Mac 에서만 접속)

주의: 이 Mac 을 다른 사용자 계정과 함께 쓰면 이 실행 방법을 쓰지 않는다. 로그인 쿠키가 이 Mac 의 다른 포트로도
가서, 다른 계정이 띄운 프로그램이 위키 로그인을 가로챌 수 있다. 여러 계정이 쓰는 컴퓨터에서는 HTTPS 방식
(원본의 scripts/board-ctl.sh)으로 띄운다.

사용자 매뉴얼: 매뉴얼/위키 사용자 매뉴얼.html (브라우저로 연다)
위키 안에 매뉴얼 넣기: 관리 → 데이터 관리 → 가져오기 → 매뉴얼/위키 사용자 매뉴얼 (가져오기용).zip → 새 스페이스
회사 이름 · 로고: app/conf/branding.env.example 를 같은 폴더의 branding.env 로 복사해 고친 뒤 중지 → 시작
데이터와 키: 홈 폴더의 .wiki-bulletin-board
이 폴더를 지워도 데이터는 남는다. 새 버전은 압축을 풀어 같은 방법으로 실행한다.
W

  echo "[4/5] 라이선스 · 안전 검사"
  cp "$py_home/lib/python$py_ver/LICENSE.txt" "$stage/licenses/python.txt"
  cp "$node_home/LICENSE" "$stage/licenses/node.txt"
  cp "$nginx_home/LICENSE" "$stage/licenses/nginx.txt" 2>/dev/null || true
  cp /opt/homebrew/opt/openssl@4/LICENSE.txt "$stage/licenses/openssl.txt" 2>/dev/null || true
  cp /opt/homebrew/opt/pcre2/LICENCE.md "$stage/licenses/pcre2.txt" 2>/dev/null || true
  python3 -I - "$stage" "$HOME" <<'P'
import os, re, sys
root, home = sys.argv[1], sys.argv[2].encode()
deny = re.compile(r"(\.sqlite3(-wal|-shm)?|audit-hmac\.key|password-pepper\.keys|secret-store\.key|collab\.key|\.env|\.pem|wiki\.key|\.wikidb)$")
secret = re.compile(rb"AIza[0-9A-Za-z_-]{30,}|-----BEGIN [A-Z ]*PRIVATE KEY")
bad, leak = [], []
for d, _, fs in os.walk(root):
    for f in fs:
        p = os.path.join(d, f); r = os.path.relpath(p, root)
        if os.path.islink(p): continue
        if deny.search(f): bad.append(r)
        b = open(p, "rb").read()
        if r.startswith("app/") and secret.search(b) and "/site-packages/" not in r and "/node_modules/" not in r: bad.append(r)
        if home in b: leak.append(r)
if bad or leak:
    print("넣으면 안 되는 내용:", bad[:10], "이 PC 경로:", leak[:10], file=sys.stderr); raise SystemExit(1)
print("DB · 키 · 비밀값 · 이 PC 경로 없음")
P

  echo "[5/5] 압축"
  local zip="$out/$NAME-$(date +%y%m%d).zip" final="$out/$NAME"
  rm -rf "$final" "$zip"; mv "$stage" "$final"
  ditto -c -k --keepParent "$final" "$zip"
  chmod 600 "$zip"
  echo "만들었습니다: $zip ($(du -h "$zip" | cut -f1), 풀면 $(du -sh "$final" | cut -f1))"
}

case "${1:-}" in
  build) cmd_build ;;
  help|-h|--help) usage ;;
  "") usage; exit 1 ;;
  *) echo "알 수 없는 명령: $1" >&2; echo >&2; usage >&2; exit 1 ;;
esac
