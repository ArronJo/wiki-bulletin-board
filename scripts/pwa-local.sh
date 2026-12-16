#!/usr/bin/env bash
# 내 PC 전용 PWA 모드로 위키를 띄운다. 사용법은 인자 없이 실행하면 나온다. 설명: scripts/docs/02. pwa-local.html
#
# 브라우저는 localhost(내 PC 자신)를 https 가 아니어도 '안전한 연결' 로 본다. 그래서 인증서 없이
# http://localhost 로 열면 서비스 워커가 등록되고 '앱 설치' 가 켜진다 (frontend/src/app/sw.ts · manifest.ts).
#
# - board-ctl.sh 를 그대로 쓰고 환경변수만 바꾼다: HTTPS 끔(WIKI_TLS=0), 주소는 127.0.0.1 로 고정
#   → 다른 PC 에서는 접속할 수 없다. 여러 사람이 쓰는 서버는 이 스크립트가 아니라 board-ctl.sh (HTTPS) 로 띄운다
# - 서버(포트 · 데이터 폴더)는 board-ctl.sh 와 같다. 둘 중 하나만 떠 있을 수 있다 — 바꿀 때는 stop 후 start
# - 앱 창은 화면일 뿐이다. 이 서버가 떠 있어야 앱이 열린다
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CTL="$ROOT/scripts/board-ctl.sh"
PORT="${WIKI_WEB_PORT:-3300}"
URL="http://localhost:$PORT/"

usage() {
  cat <<EOF2
사용법: $(basename "$0") <명령>

  start              내 PC 전용(http://localhost:$PORT)으로 띄운다. 다른 PC 에서는 접속할 수 없다
  stop               멈춘다
  restart            stop 후 start
  status             상태를 보인다 (종료코드: 0 돌고 있음 · 3 멈춤 · 1 이상)
  tail [줄수]        콘솔 출력을 따라 본다
  open               브라우저로 $URL 을 연다 — 주소창 오른쪽 '앱 설치' 로 설치한다
  help               이 안내

같은 서버를 board-ctl.sh(HTTPS, 여러 사람용)로 띄우던 중이면 먼저 board-ctl.sh stop 을 한다.
EOF2
}

# HTTPS 를 끄고 이 PC 에서만 열리게 한다. 주소를 바꾸는 값(WIKI_WEB_HOST)은 받지 않는다
export WIKI_TLS=0
export WIKI_WEB_HOST=127.0.0.1
export WIKI_LOCAL_PWA=1   # board-ctl.sh 가 'HTTPS 없음' 경고 대신 '이 PC 전용' 안내를 찍는다
# 로그인 쿠키에 Secure(HTTPS 에서만) 표시를 붙이지 않는다. 사파리(WebKit)는 http://localhost 에서 Secure 쿠키를 저장하지 않아
# 로그인이 되지 않는다(로그인은 성공하고 다음 요청이 401). 이 모드는 HTTPS 가 없고 127.0.0.1 에서만 듣으므로 쿠키가
# 네트워크로 나가지 않는다. HttpOnly · SameSite=Strict 는 그대로다. board-ctl.sh(HTTPS)는 Secure 를 붙인다.
# 한계: 쿠키는 포트를 가리지 않아, 같은 PC 의 다른 계정이 localhost 의 다른 포트에 띄운 서버를 열면 이 쿠키가 그쪽으로도 간다
# (보안 점검 5차 F5). 그래서 이 모드는 계정이 하나뿐인 PC 전용이다 — 여러 계정이 쓰는 PC 에서는 board-ctl.sh(HTTPS)로 띄운다
# (2026-12-16 요청자 결정: 그대로 둔다)
export WIKI_COOKIE_SECURE=0

case "${1:-}" in
  start|restart|stop|status|tail) exec "$CTL" "$@" ;;   # 웹 · PWA 주소는 board-ctl.sh 가 찍는다
  open)
    if command -v open >/dev/null 2>&1; then open "$URL"
    elif command -v xdg-open >/dev/null 2>&1; then xdg-open "$URL" >/dev/null 2>&1
    else echo "브라우저로 이 주소를 여세요: $URL"; fi
    ;;
  help|-h|--help) usage; exit 0 ;;
  "") usage; exit 1 ;;
  *) echo "알 수 없는 명령: $1" >&2; echo >&2; usage >&2; exit 1 ;;
esac
