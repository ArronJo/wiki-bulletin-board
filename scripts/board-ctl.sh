#!/usr/bin/env bash
# 위키 서버 제어. 사용법은 인자 없이 실행하면 나온다. 설명: scripts/docs/01. board-ctl.html
#
#   nginx   : ${WIKI_WEB_HOST:-127.0.0.1}:${WIKI_WEB_PORT:-3300} (브라우저가 접속하는 곳, HTTPS)
#   Next.js : 127.0.0.1:${WIKI_NEXT_PORT:-3310} (nginx 만 접속)
#   FastAPI : 127.0.0.1:${WIKI_API_PORT:-8300} (Next.js · 동기화 서버만 접속)
#   동기화  : 127.0.0.1:${WIKI_COLLAB_PORT:-8310} (공동 편집, nginx /collab 만 접속)
#
# - nginx 가 없으면 기동하지 않는다 — 없으면 감사 로그의 접속 IP 를 믿을 수 없다 (docs/design/03 §2-5)
# - 인증서가 없으면 자체 서명 인증서를 키 폴더에 만든다 — 기본 RSA-2048 + ML-DSA-87, 모드에 따라 하나만 (docs/design/03 §2-6 · 2-8)
# - 콘솔 출력(최초 등록 토큰 포함)은 데이터 폴더 run/console.log (권한 0600) 에 쓴다.
#   토큰을 앱 로그(logs/)에 남기지 않기 위해 logs/ 와 나눈다 (FR-79)
# - macOS 기본 bash 3.2 에서도 돈다
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SELF="$ROOT/scripts/$(basename "$0")"

# 서버 설정 파일 (conf/server.env, 예시: conf/server.env.example) — 접속 주소 · HTTPS · 인증서 모드를 한 번 적어 두면
# 기동할 때마다 읽는다. 환경변수로 준 값이 있으면 그것이 이긴다 (pwa-local.sh 는 이 PC 전용 값을 환경변수로 준다).
# bash 로 source 하지 않고 글자로만 읽는다 (scripts/lib/env_file.py — 보안 점검 L16 과 같은 파서)
SERVER_FILE="${WIKI_SERVER_FILE:-$ROOT/conf/server.env}"
SERVER_KEYS="WIKI_WEB_HOST WIKI_WEB_PORT WIKI_TLS WIKI_TLS_CERT_MODE WIKI_TLS_NAMES"
if [ -f "$SERVER_FILE" ]; then
  _py="$ROOT/backend/.venv/bin/python"; [ -x "$_py" ] || _py="$(command -v python3 || true)"
  if [ -z "$_py" ] || ! _server_vals="$("$_py" -I "$ROOT/scripts/lib/env_file.py" "$SERVER_FILE" $SERVER_KEYS 2>&1)"; then
    echo "[board-ctl] 오류: 서버 설정 파일을 읽지 못했습니다: $SERVER_FILE" >&2
    printf '%s\n' "${_server_vals:-python3 가 없습니다}" | sed 's/^/[board-ctl]   /' >&2
    echo "[board-ctl] 대안: 파일을 고치거나(형식: conf/server.env.example) 치우고 다시 실행하세요 — mv \"$SERVER_FILE\" \"$SERVER_FILE.off\"" >&2
    exit 1
  fi
  while IFS= read -r _line; do
    _k="${_line%%=*}"; _v="${_line#*=}"
    # 비어 있는 값은 적지 않은 것으로 본다. 이미 환경변수로 준 값은 덮어쓰지 않는다
    if [ -n "$_v" ] && [ -z "${!_k:-}" ]; then export "$_k=$_v"; fi
  done <<< "$_server_vals"
fi
API_PORT="${WIKI_API_PORT:-8300}"
WEB_PORT="${WIKI_WEB_PORT:-3300}"
WEB_HOST="${WIKI_WEB_HOST:-127.0.0.1}"
# 접속 주소 · 포트 · 인증서 이름은 nginx 설정과 sed 치환에 그대로 들어간다 — 따옴표 · ; · { } · | 같은 글자가 섞이면 설정 문법을
# 끼워 넣을 수 있었다 (보안 점검 3차 후속). 주소 · 이름에 쓰는 글자만 받는다
NAME_RE='^[][A-Za-z0-9.:-]+$'
if ! printf '%s' "$WEB_HOST" | grep -qE "$NAME_RE" || ! printf '%s' "${WIKI_WEB_PORT:-3300}" | grep -qE '^[0-9]{1,5}$'; then
  echo "[board-ctl] 오류: 접속 주소 · 포트에 쓸 수 없는 글자가 있습니다 (WIKI_WEB_HOST · WIKI_WEB_PORT)" >&2
  echo "[board-ctl] 대안: conf/server.env 나 환경변수에서 IP · 이름(영문 · 숫자 · . : - [ ])과 숫자 포트로 고친 뒤 다시 실행하세요" >&2
  exit 1
fi
for _n in $(printf '%s' "${WIKI_TLS_NAMES:-}" | tr ',' ' '); do
  printf '%s' "$_n" | grep -qE "$NAME_RE" || {
    echo "[board-ctl] 오류: WIKI_TLS_NAMES 에 쓸 수 없는 이름이 있습니다 (영문 · 숫자 · . : - [ ] 만)" >&2
    echo "[board-ctl] 대안: conf/server.env 의 WIKI_TLS_NAMES 를 쉼표로 나눈 이름 · IP 로 고친 뒤 다시 실행하세요" >&2
    exit 1
  }
done
NEXT_PORT="${WIKI_NEXT_PORT:-3310}"
COLLAB_PORT="${WIKI_COLLAB_PORT:-8310}"
NGINX="${WIKI_NGINX:-nginx}"
DATA_DIR="${WIKI_DATA_DIR:-$(dirname "$ROOT")/$(basename "$ROOT")-data}"
RUN_DIR="$DATA_DIR/run"
LOG_DIR="$DATA_DIR/logs"
PID_FILE="$RUN_DIR/board.pid"
CONSOLE="$RUN_DIR/console.log"
BODY_MAX="11m"   # lib/nginx.conf.template 의 client_max_body_size 설명 참고
IMPORT_BODY_MAX="520m"   # DB 가져오기 — backend/app/policy.py IMPORT_MAX_BYTES(512MB) + multipart 여유분
IP_UPLOAD_MAX="1030m"    # IP 위치 데이터 업로드 — backend/app/policy.py IP_LOCATION_UPLOAD_MAX_BYTES(1GB) + 여유분
TLS="${WIKI_TLS:-5}"   # HTTPS 키 교환 보안 수준 — 0(끔, 시험 전용 — 로그인 쿠키가 평문으로 다닌다) · 3 · 5. 수준마다 scripts/lib/nginx-tls-level<수준>.conf
# 0 · 3 · 5 가 아닌 값 (2026-12-18 요청자 결정): 1 은 예전 '켜기' 라 5 로, 2 · 4 는 한 단계 아래(0 · 3)로 보고 경고한다.
# 1 을 아래로 내리면 HTTPS 가 오류 없이 꺼져, 업데이트한 예전 설치본이 평문으로 떴다. 그 밖의 값은 기동하지 않는다
case "$TLS" in
  0|3|5) ;;
  1) echo "[board-ctl] 경고: WIKI_TLS=1 은 예전 값(HTTPS 켜기)입니다 — 보안 수준 5 로 봅니다. conf/server.env 의 WIKI_TLS 를 5 로 고치세요" >&2; TLS=5 ;;
  2) echo "[board-ctl] 경고: WIKI_TLS=2 — 보안 수준은 0 · 3 · 5 입니다. 한 단계 아래인 0(HTTPS 끔, 시험 전용)으로 봅니다. HTTPS 를 쓰려면 3 이나 5 로 고치세요" >&2; TLS=0 ;;
  4) echo "[board-ctl] 경고: WIKI_TLS=4 — 보안 수준은 0 · 3 · 5 입니다. 한 단계 아래인 3 으로 봅니다. conf/server.env 의 WIKI_TLS 를 3 이나 5 로 고치세요" >&2; TLS=3 ;;
  *) echo "[board-ctl] 오류: WIKI_TLS=$TLS — HTTPS 보안 수준은 0(끔) · 3 · 5 중 하나입니다" >&2
     echo "[board-ctl] 대안: conf/server.env 의 WIKI_TLS 를 5 로 고치세요 (수준 5 를 지원하지 않는 브라우저는 수준 3 으로 붙습니다)" >&2
     exit 1 ;;
esac
# 키 폴더 — 위치는 backend/app/config.py 하나가 정한다 (conf/keys.env 의 WIKI_KEY_DIR, 기본 ~/.config/wiki-bulletin-board/).
# 인증서도 여기 tls.crt · tls.key. 가상환경이 없어도 사용법은 나오게 비워 둘 수 있고, start 가 다시 확인한다
key_dir() { (cd "$ROOT/backend" && .venv/bin/python -m app.keygen keydir); }
KEY_DIR="$(key_dir 2>/dev/null || true)"
TLS_CERT="$KEY_DIR/tls.crt"
TLS_KEY="$KEY_DIR/tls.key"
# 양자내성(ML-DSA-87) 인증서 — RSA 인증서와 함께 건다. nginx 가 브라우저가 지원하는 쪽을 골라 내준다 (docs/design/03 §2-8)
TLS_PQ_CERT="$KEY_DIR/tls-mldsa-87.crt"
TLS_PQ_KEY="$KEY_DIR/tls-mldsa-87.key"
# 서버 인증서 모드 — both(RSA + ML-DSA, 기본) · mldsa(ML-DSA 만) · rsa(기관 인증서를 넣었을 때). 값 검사는 backend/app/config.py (03 §2-8)
TLS_CERT_MODE="$(printf '%s' "${WIKI_TLS_CERT_MODE:-both}" | tr '[:upper:]' '[:lower:]' | tr -d '_-')"
TLS_CERTS="$RUN_DIR/tls-certs.conf"   # nginx 에 거는 인증서 줄 — ensure_cert 가 모드대로 쓴다
TLS_CA="$RUN_DIR/tls-ca.pem"   # 상태 확인이 믿을 인증서 묶음 (모드가 거는 인증서 전부)
TLS_DAYS=825     # Apple 기기가 서버 인증서로 받아 주는 최대 유효 기간
START_WAIT=60    # start 가 응답을 기다리는 최대 초
STOP_WAIT=20     # stop 이 멈추기를 기다리는 최대 초
BRAND_FILE="${WIKI_BRANDING_FILE:-$ROOT/conf/branding.env}"   # 로그인 화면 회사 이름 · 로고 (FR-164). 없으면 지금 화면 그대로

usage() {
  cat <<EOF
사용법: $(basename "$0") <명령>

  start [dev] [mldsa|both|rsa]
                 서버를 백그라운드로 띄운다 (nginx · Next.js · FastAPI · 동기화)
                 dev: 개발 모드 — Next.js 를 빌드본 대신 'next dev' 로 (고친 코드가 빌드 없이 바로 반영).
                      운영에는 쓰지 않는다. 끝나면 stop 후 build.sh · start
                 mldsa|both|rsa: 서버 인증서 모드 — 이번 기동에만 WIKI_TLS_CERT_MODE 대신 쓴다 (없으면 그 변수, 기본 both).
                      nginx 의 OpenSSL 이 ML-DSA 를 모르면(3.5 미만) both 로 띄운다. 예) start dev both
  stop           서버를 멈춘다
  restart [dev] [mldsa|both|rsa]
                 stop 후 start (같은 인자)
  status         네 서버의 포트와 상태를 보인다 (종료코드: 0 돌고 있음 · 3 멈춤 · 1 일부만 돌거나 이상)
  tail [줄수]    콘솔 출력을 따라 본다 (기본 50줄. Ctrl+C 로 빠져나옴. 서버는 계속 돈다)
  help           이 안내

주소   : ${WEB_HOST}:${WEB_PORT}
데이터 : $DATA_DIR
키     : ${KEY_DIR:-(가상환경이 없어 모름 — 먼저 build.sh)}
콘솔   : $CONSOLE
설명   : docs/design/08. 실행.md
EOF
}

# ---------- 공통 ----------

running_pid() {
  # PID 파일의 프로세스가 살아 있고 이 스크립트이면 그 PID
  [ -f "$PID_FILE" ] || return 1
  local pid
  pid="$(cat "$PID_FILE" 2>/dev/null || true)"
  [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null || return 1
  ps -p "$pid" -o command= 2>/dev/null | grep -q "board-ctl.sh _run" || return 1
  echo "$pid"
}

port_busy() {
  # 그 포트에 연결이 되면 누군가 쓰고 있다
  # WSL mirrored 네트워킹에서는 닫힌 127.0.0.1 포트가 RST 없이 SYN-SENT 로 매달린다 (포트마다 ~2분).
  # timeout 이 있으면 1초로 끊는다 — 시간 초과는 "아무도 안 듣는다" 로 본다. macOS 기본엔 timeout 이 없어 그대로 둔다
  if command -v timeout >/dev/null 2>&1; then
    timeout 1 bash -c 'exec 3<>"/dev/tcp/127.0.0.1/$0"' "$1" 2>/dev/null
  else
    (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null
  fi
}

# IPv6 루프백(::1)에서 그 포트를 누가 듣는가. 내 PC 전용 모드는 브라우저를 http://localhost 로 여는데, 브라우저는 ::1 을 먼저
# 시도한다 — 다른 계정이 [::1]:포트 를 먼저 잡으면 로그인 · 최초 등록 토큰을 가로챈다 (보안 점검 3차 F6 · F12)
port_busy6() {
  if command -v timeout >/dev/null 2>&1; then
    timeout 1 bash -c 'exec 3<>"/dev/tcp/::1/$0"' "$1" 2>/dev/null
  else
    (exec 3<>"/dev/tcp/::1/$1") 2>/dev/null
  fi
}

# 이 PC 에 IPv6 루프백이 있는가 (없으면 ::1 을 아무도 잡을 수 없어 막을 것도 없다)
has_ipv6_loopback() {
  "$ROOT/backend/.venv/bin/python" -I -c 'import socket
s = socket.socket(socket.AF_INET6)
try:
    s.bind(("::1", 0))
finally:
    s.close()' 2>/dev/null
}

local_pwa_mode() { [ "${WIKI_LOCAL_PWA:-0}" = "1" ] && [ "$WEB_HOST" = "127.0.0.1" ] && [ "$TLS" = "0" ]; }

# HTTPS 방식이 [::1] 도 함께 잡아야 하는가. 인증서에 localhost 가 들어 있어 https://localhost 도 이 서버 주소인데, 브라우저는
# localhost 를 ::1 로 먼저 연다 — IPv4 만 들으면 같은 PC 의 다른 계정이 [::1]:포트 를 먼저 잡아 가로챌 수 있었다 (6차 F36).
# 이 PC 의 모든 주소(0.0.0.0)로 들을 때도 [::1] 은 따로 잡아야 한다 (0.0.0.0 은 IPv6 를 받지 않는다)
guard_ipv6_loopback() { [ "$TLS" != "0" ] && { [ "$WEB_HOST" = "127.0.0.1" ] || [ "$WEB_HOST" = "0.0.0.0" ]; } && has_ipv6_loopback; }

busy_ports() {
  local p out=""
  for p in "$WEB_PORT" "$NEXT_PORT" "$API_PORT" "$COLLAB_PORT"; do
    if port_busy "$p"; then out="$out $p"; fi
  done
  if { local_pwa_mode || guard_ipv6_loopback; } && port_busy6 "$WEB_PORT"; then out="$out [::1]:$WEB_PORT"; fi
  echo "$out"
}

# 그 포트를 듣는 프로세스 번호 — lsof, 없으면 ss. 둘 다 없으면 2 로 끝낸다.
# 다른 계정의 프로세스는 권한이 없어 보이지 않는다 — 그래서 '듣는 프로세스가 안 보임' 도 내 것이 아닌 것으로 본다
port_owners() {
  local found=""
  if command -v lsof >/dev/null 2>&1; then
    found="$(lsof -nP -iTCP:"$1" -sTCP:LISTEN -t 2>/dev/null | sort -u)"
  fi
  # lsof 가 비면 ss 로 한 번 더 — WSL Ubuntu 24.04 의 lsof 4.95 는 이름을 바꾼 Next.js(next-server)를 찾지 못했다
  # (2026-12-19 실측: lsof 빈 값, 같은 순간 ss 는 pid 를 보였다). 둘 다 비면 지금처럼 '내 것이 아님' 이다
  if [ -n "$found" ]; then
    printf '%s\n' "$found"
  elif command -v ss >/dev/null 2>&1; then
    ss -Hltnp "sport = :$1" 2>/dev/null | grep -o 'pid=[0-9]*' | cut -d= -f2 | sort -u
  elif ! command -v lsof >/dev/null 2>&1; then
    return 2   # 둘 다 없다 — 확인할 수 없음 (lsof 만 있고 빈 값이면 위에서 빈 값 = 내 것이 아님)
  fi
}

# pid 가 root 자신이거나 그 자손인가 (next dev 는 자식 프로세스가 포트를 잡는다)
descends_from() {
  local pid="$1" i=0
  while [ -n "$pid" ] && [ "$pid" != "0" ] && [ "$pid" != "1" ] && [ $i -lt 10 ]; do
    [ "$pid" = "$2" ] && return 0
    pid="$(ps -o ppid= -p "$pid" 2>/dev/null | tr -d ' ')"
    i=$((i + 1))
  done
  return 1
}

# 방금 띄운 프로세스(pid)가 자기 포트를 잡을 때까지 기다린다. 그 포트를 다른 프로세스가 잡았으면 멈춘다.
# 예전에는 넷을 한꺼번에 띄워, FastAPI 가 8300 을 잡기 전(기동 처리에 몇 초) 같은 PC 의 다른 계정이 그 포트를 먼저 잡으면
# 동기화 서버 · Next.js · nginx 가 비밀값(collab.key) · 로그인 쿠키 · 프록시 표를 그쪽으로 보냈다 (보안 점검 3차 F4 · F13)
wait_owned() {  # wait_owned <이름> <포트> <pid>
  local name="$1" port="$2" pid="$3" i=0 owners rc o
  while [ $i -lt $((START_WAIT * 5)) ]; do
    if ! kill -0 "$pid" 2>/dev/null; then
      echo "오류: $name 이(가) 기동 중에 멈췄습니다 (포트 $port)." >&2
      echo "대안: 콘솔 출력을 확인하세요 — $(basename "$SELF") tail" >&2
      return 1
    fi
    if port_busy "$port"; then
      owners="$(port_owners "$port")"; rc=$?
      if [ $rc -eq 2 ]; then
        # 확인하지 못하면 멈춘다 — 그대로 띄우면 다른 계정이 잡은 포트로 collab.key · 쿠키가 갈 수 있었다 (보안 점검 4차 F7)
        echo "오류: lsof · ss 가 없어 포트 $port 를 $name 이(가) 잡았는지 확인하지 못해 기동을 멈춥니다." >&2
        echo "대안: lsof 를 설치한 뒤 다시 시작하세요 — sudo apt install lsof (또는 ss 가 든 iproute2)" >&2
        return 1
      fi
      for o in $owners; do descends_from "$o" "$pid" || owners="NOT-MINE"; done
      if [ -n "$owners" ] && [ "$owners" != "NOT-MINE" ]; then return 0; fi
      echo "오류: 포트 $port 를 $name 이(가) 아닌 다른 프로세스가 잡았습니다 — 그쪽으로 비밀값이 가지 않게 기동을 멈춥니다." >&2
      echo "대안: 같은 PC 의 다른 계정이 띄운 프로그램일 수 있습니다. 관리자 권한으로 확인하세요 — sudo lsof -nP -iTCP:$port -sTCP:LISTEN" >&2
      return 1
    fi
    sleep 0.2; i=$((i + 1))
  done
  echo "오류: ${START_WAIT}초 안에 $name 이(가) 포트 $port 를 열지 않았습니다." >&2
  echo "대안: 콘솔 출력을 확인하세요 — $(basename "$SELF") tail" >&2
  return 1
}

# 지금 떠 있는 서버가 어떤 방식(https · http, 주소)으로 떴는지는 그 기동이 만든 listen.conf 가 안다.
# status 를 기동 때와 다른 환경변수로 불러도(board-ctl.sh ↔ pwa-local.sh) 맞는 주소로 확인하게 한다
adopt_running_mode() {
  local conf="$RUN_DIR/listen.conf" h
  [ -f "$conf" ] || return 0
  TLS="$(sed -n 's/.*nginx-tls-level\([0-9]\)\.conf.*/\1/p' "$conf" | head -1)"; TLS="${TLS:-$(grep -qE " ssl( http2)?;" "$conf" && echo 5 || echo 0)}"   # 떠 있는 서버의 수준 (수준 줄이 없는 옛 설정의 https 는 5)
  if grep -q "^listen unix:" "$conf"; then   # 내 PC 전용 모드 — 입구(stream)가 127.0.0.1 에서 듣는다
    WEB_HOST="127.0.0.1"
    return 0
  fi
  h="$(sed -n 's/^listen \([^:]*\):.*/\1/p' "$conf" | head -1)"
  [ -n "$h" ] && WEB_HOST="$h"
  return 0
}

health_url() {
  local host="$WEB_HOST"
  [ "$host" = "0.0.0.0" ] && host="127.0.0.1"
  if [ "$TLS" != "0" ]; then echo "https://$host:$WEB_PORT/api/health"; else echo "http://$host:$WEB_PORT/api/health"; fi
}

tls_ca() { if [ -f "$TLS_CA" ]; then echo "$TLS_CA"; else echo "$TLS_CERT"; fi; }

# HTTPS 상태 확인은 파이썬(가상환경)으로 한다. macOS 기본 curl(LibreSSL 3.3.6)은 ML-DSA 를 몰라 mldsa 모드에서 접속하지 못한다
# (2026-12-07 재현: ML-DSA 인증서만 건 서버에 curl 000, 같은 PC 의 .venv 파이썬(OpenSSL 3.5.9)은 200)
tls_get() {  # tls_get <초> — 응답 본문을 찍는다. 실패하면 아무것도 찍지 않고 1
  "$ROOT/backend/.venv/bin/python" -I -c '
import ssl, sys, urllib.request
try:
    ctx = ssl.create_default_context(cafile=sys.argv[1])
    with urllib.request.urlopen(sys.argv[2], context=ctx, timeout=float(sys.argv[3])) as r:
        sys.stdout.write(r.read().decode("utf-8", "replace"))
except Exception:
    sys.exit(1)' "$(tls_ca)" "$(health_url)" "$1" 2>/dev/null
}

healthy() {
  if [ "$TLS" != "0" ]; then
    tls_get 2 >/dev/null
  else
    curl -sf --max-time 2 "$(health_url)" >/dev/null 2>&1
  fi
}

# ---------- start ----------

# CVE-2026-143945 — V8 JSON.parse use-after-free. 영향: Node 26 ~ 26.15.0, 27.0.0-alpha ~ alpha.0.3.0 (22 · 24 는 영향 없음).
# 잘못된 JSON 하나로 Next.js · 동기화 서버가 죽는다(DoS). 권고문: https://nodejs.org/en/blog/vulnerability/december-2026-json-parse-vulnerability
# scripts/lib/board_ctl_win.py 의 node_vulnerable 과 같은 규칙이다. 인자: 'v26.15.0' 형식. 영향이면 0, 아니거나 못 읽으면 1
node_vulnerable() {
  local v="${1#v}" base pre="" maj min pat a b c
  base="${v%%-*}"; [ "$base" != "$v" ] && pre="${v#*-}"
  IFS=. read -r maj min pat <<< "$base"
  case "$maj.$min.$pat" in *[!0-9.]*|.*|*..*|*.) return 1 ;; esac
  if [ "$maj" -eq 26 ]; then
    [ "$min" -lt 15 ] || { [ "$min" -eq 15 ] && [ "$pat" -eq 0 ]; }
    return
  fi
  if [ "$maj" -eq 27 ] && [ "$min" -eq 0 ] && [ "$pat" -eq 0 ]; then
    case "$pre" in alpha.*) ;; *) return 1 ;; esac
    IFS=. read -r a b c <<< "${pre#alpha.}"
    case "$a.$b.$c" in *[!0-9.]*|.*|*..*|*.) return 1 ;; esac
    [ "$a" -lt 0 ] || { [ "$a" -eq 0 ] && { [ "$b" -lt 3 ] || { [ "$b" -eq 3 ] && [ "$c" -eq 0 ]; }; }; }
    return
  fi
  return 1
}

node_version_ok() {
  local ver
  ver="$(node -v 2>/dev/null || true)"
  if node_vulnerable "$ver"; then
    echo "node $ver 는 CVE-2026-143945(JSON.parse 메모리 손상) 영향 버전이라 띄우지 않습니다." >&2
    echo "대안: Node.js 26.15.1 이상(또는 24 · 22 LTS)으로 올린 뒤 다시 시작하세요." >&2
    echo "권고문: https://nodejs.org/en/blog/vulnerability/december-2026-json-parse-vulnerability" >&2
    return 1
  fi
}

cmd_start() {
  local pid busy
  if [ -z "$KEY_DIR" ]; then   # 가상환경이 없거나 conf/keys.env 가 잘못됐다 — 까닭을 보여 준다
    if [ -x "$ROOT/backend/.venv/bin/python" ]; then   # 설정 오류 — 위 '설정 오류:' 줄이 까닭과 고칠 값을 알려 준다
      key_dir >/dev/null || true
      echo "대안: 위 '설정 오류' 의 값을 conf/*.env 나 환경변수에서 고친 뒤 다시 시작하세요." >&2
    else
      echo "키 폴더를 정하지 못했습니다 — 가상환경이 없습니다." >&2
      echo "대안: ./scripts/build.sh" >&2
    fi
    return 1
  fi
  if pid="$(running_pid)"; then
    echo "이미 돌고 있습니다 (PID $pid). 다시 띄우려면: $(basename "$0") restart" >&2
    return 1
  fi
  busy="$(busy_ports)"
  if [ -n "$busy" ]; then
    echo "포트가 이미 쓰이고 있어 띄우지 않습니다:$busy" >&2
    echo "다른 프로그램이거나, 이 스크립트 밖에서 띄운 위키 서버일 수 있습니다." >&2
    command -v lsof >/dev/null 2>&1 && for p in $busy; do lsof -nP -iTCP:"$p" -sTCP:LISTEN 2>/dev/null | sed 1d; done >&2
    return 1
  fi
  if [ "${WIKI_DEV:-0}" = "1" ]; then
    [ -x "$ROOT/frontend/node_modules/.bin/next" ] || { echo "frontend 패키지가 없습니다. 먼저 scripts/build.sh 를 실행하세요." >&2; return 1; }
  else
    [ -f "$ROOT/frontend/.next/standalone/server.js" ] || { echo "frontend 빌드가 없습니다. 먼저 scripts/build.sh 를 실행하세요." >&2; return 1; }
    # 빌드본이 /api 를 넘기는 주소가 이 API 포트와 같은가 — 다르면 다른 위키로 요청이 간다 (scripts/lib/built_api.py)
    "$ROOT/backend/.venv/bin/python" -I "$ROOT/scripts/lib/built_api.py" "$ROOT" "$API_PORT" sh || return 1
  fi
  [ -d "$ROOT/collab/node_modules/@hocuspocus/server" ] || { echo "동기화 서버 패키지가 없습니다. 먼저 scripts/build.sh 를 실행하세요." >&2; return 1; }
  command -v "$NGINX" >/dev/null 2>&1 || { echo "nginx 를 찾을 수 없습니다. 설치하거나 WIKI_NGINX 로 경로를 지정하세요." >&2; return 1; }
  command -v node >/dev/null 2>&1 || { echo "node 를 찾을 수 없습니다. https://nodejs.org/ 에서 설치하세요." >&2; return 1; }
  node_version_ok || return 1

  # 이 서버가 만드는 폴더 · 파일(DB · 로그 · 백업 · 소켓)은 띄운 계정만 읽는다 — 같은 서버의 다른 계정이 DB 를 읽지 못하게.
  # 여기서 띄우는 프로세스(FastAPI · Next.js · 동기화 · nginx)가 모두 물려받는다. 이미 있는 폴더는 FastAPI 가 기동 때 0700 으로 고친다
  umask 077
  if [ "${WIKI_DEV:-0}" = "1" ] && [ "$WEB_HOST" != "127.0.0.1" ]; then
    echo "주의: 개발 모드(next dev)를 $WEB_HOST 에 엽니다 — 개발용 기능(HMR · 소스맵)이 그 망에 보입니다. 운영은 dev 없이 띄우세요." >&2
  fi
  mkdir -p "$RUN_DIR" "$LOG_DIR"
  chmod 700 "$RUN_DIR" "$LOG_DIR" 2>/dev/null || true
  ( umask 077 && : > "$CONSOLE" )   # 매번 새로 쓴다 — 지난 토큰이 쌓이지 않게
  # 새 세션으로 띄운다 — 띄운 터미널 · 셸이 닫히거나 강제 종료돼도 서버가 함께 죽지 않게.
  # setsid 가 없는 macOS 에서는 백엔드 파이썬의 os.setsid 로 같은 일을 한다
  if command -v setsid >/dev/null 2>&1; then
    nohup setsid "$SELF" _run >> "$CONSOLE" 2>&1 < /dev/null &
  else
    nohup "$ROOT/backend/.venv/bin/python" -c \
      'import os, sys; os.setsid(); os.execv(sys.argv[1], sys.argv[1:])' "$SELF" _run >> "$CONSOLE" 2>&1 < /dev/null &
  fi
  echo $! > "$PID_FILE"

  local i=0
  while [ $i -lt $START_WAIT ]; do
    if ! running_pid >/dev/null; then
      echo "기동에 실패했습니다. 콘솔 출력 마지막 부분:" >&2
      tail -n 30 "$CONSOLE" >&2
      rm -f "$PID_FILE"
      return 1
    fi
    if healthy; then break; fi
    sleep 1; i=$((i + 1))
  done
  if [ $i -ge $START_WAIT ]; then
    echo "${START_WAIT}초 안에 응답이 없습니다. '$(basename "$0") tail' 로 확인하세요." >&2
    return 1
  fi
  grep -E "^(nginx = |자체 서명 인증서|인증서를 키 폴더로|서버 인증서 = |경고: |대안: |.*INFO wiki audit = )" "$CONSOLE" || true
  # 최초 설정 전이면 토큰 안내를 보여 준다 (토큰은 콘솔에만 있다)
  if grep -q "최초 등록 토큰" "$CONSOLE"; then
    sed -n '/==== 최초 등록 토큰 ====/,/^=*$/p' "$CONSOLE"
  fi
  echo "시작했습니다 (PID $(cat "$PID_FILE")) · $(health_url | sed 's|/api/health$|/|')"
  print_instances | tee -a "$CONSOLE"
  print_urls | tee -a "$CONSOLE"   # 콘솔 출력(tail)에도 남긴다
}

# 떠 있는 프로그램 4개와 그 프로세스 — 리슨 포트로 찾는다 (PID 파일은 서버가 죽어도 남는다).
# nginx 는 master 1 + worker 1 이라 프로세스가 2개다 (lib/nginx.conf.template 의 worker_processes 1)
print_instances() {
  adopt_running_mode
  if ! command -v lsof >/dev/null 2>&1; then
    echo "  인스턴스: lsof 가 없어 프로세스를 찾지 못했습니다." >&2
    echo "  대안: lsof 를 설치하거나(sudo apt install lsof) 'ss -ltnp' 로 포트 $WEB_PORT · $NEXT_PORT · $API_PORT · $COLLAB_PORT 를 확인하세요." >&2
    return 0
  fi
  local spec no name host port pids pid role list total=0 lines=""
  # 이름 칸은 미리 채워 둔다 — printf 의 폭은 바이트로 세서 한글 이름이 어긋난다
  for spec in "1/4|nginx              |$WEB_HOST|$WEB_PORT" "2/4|Next.js            |127.0.0.1|$NEXT_PORT" \
              "3/4|FastAPI            |127.0.0.1|$API_PORT" "4/4|동기화 (Hocuspocus)|127.0.0.1|$COLLAB_PORT"; do
    IFS='|' read -r no name host port <<< "$spec"
    pids="$(lsof -nP -iTCP:"$port" -sTCP:LISTEN -t 2>/dev/null | sort -un || true)"
    list=""
    for pid in $pids; do
      total=$((total + 1))
      role="$(ps -p "$pid" -o command= 2>/dev/null | sed -n 's/^nginx: \([a-z]*\) process.*/\1/p')"
      list="${list:+$list · }$pid${role:+ ($role)}"
    done
    lines="$lines$(printf '    %s  %s %-16s %s' "$no" "$name" "$host:$port" "${list:-없음 (포트가 닫혀 있다)}")
"
  done
  echo "  인스턴스: 프로그램 4개 · 프로세스 ${total}개 (관리 프로세스 board-ctl PID $(running_pid || echo '?') 는 별도)"
  echo "    번호 프로그램            주소             PID"
  printf '%s' "$lines"
}

# 접속 주소 안내 — 웹(브라우저) · PWA(설치형 앱). start · status 가 찍는다
print_urls() {
  adopt_running_mode
  local web pwa app="" tls="$TLS" host="$WEB_HOST"
  if [ "$tls" != "0" ]; then
    web="https://$host:$WEB_PORT/"
    pwa="$web 에서 '앱 설치' — 브라우저가 인증서를 신뢰할 때만. 자체 서명이면 안 된다 (이 PC 전용 앱: scripts/pwa-local.sh)"
  elif [ "$host" = "127.0.0.1" ] && grep -q "^listen unix:" "$RUN_DIR/listen.conf" 2>/dev/null; then   # 내 PC 전용 모드
    web="http://localhost:$WEB_PORT/  (이 PC 에서만. 127.0.0.1 이 아니라 localhost 로 연다)"
    pwa="http://localhost:$WEB_PORT/ 에서 크롬 · 엣지 주소창 오른쪽 '앱 설치'"
  elif [ "$host" = "127.0.0.1" ]; then
    # 시험용 http 방식은 127.0.0.1 로만 안내한다 — localhost 로 열면 브라우저가 [::1] 을 먼저 시도하는데 이 방식은 [::1] 을
    # 막지 않아, 다른 계정이 [::1]:포트 를 잡고 로그인 · 최초 등록 토큰을 받을 수 있었다 (보안 점검 5차 F13)
    web="http://127.0.0.1:$WEB_PORT/  (시험 전용 — localhost 가 아니라 127.0.0.1 로 연다)"
    pwa="설치 안 됨 — 이 PC 전용 앱은 scripts/pwa-local.sh 로 띄운다"
  else
    web="http://$host:$WEB_PORT/"
    pwa="설치 안 됨 — https 가 아니다 (이 PC 전용 앱: scripts/pwa-local.sh)"
  fi
  for d in "$HOME/Applications/Chrome Apps.localized" "$HOME/Applications/Chrome Apps"; do
    [ -d "$d/위키.app" ] && app="$d/위키.app" && break
  done
  echo "  웹     : $web"
  echo "  PWA    : $pwa"
  if [ -n "$app" ]; then
    # 설치한 앱은 http://localhost 에 묶여 있다 (scripts/pwa-local.sh 로 띄웠을 때만 열린다)
    if [ "$tls" = "0" ] && [ "$host" = "127.0.0.1" ]; then
      echo "  앱     : $app (더블클릭으로 실행)"
    else
      echo "  앱     : $app — http://localhost 용이라 지금 방식에서는 열리지 않는다"
    fi
  fi
  return 0
}

# ---------- stop ----------

cmd_stop() {
  local pid i=0
  if ! pid="$(running_pid)"; then
    rm -f "$PID_FILE"
    local busy; busy="$(busy_ports)"
    if [ -n "$busy" ]; then
      echo "이 스크립트로 띄운 서버가 없는데 포트가 쓰이고 있습니다:$busy — 직접 확인하세요." >&2
      return 1
    fi
    echo "돌고 있는 서버가 없습니다."
    return 0
  fi
  kill -TERM "$pid" 2>/dev/null || true   # _run 의 cleanup 이 nginx · Next.js · FastAPI 를 함께 멈춘다
  while kill -0 "$pid" 2>/dev/null && [ $i -lt $STOP_WAIT ]; do sleep 1; i=$((i + 1)); done
  if kill -0 "$pid" 2>/dev/null; then
    echo "${STOP_WAIT}초 안에 멈추지 않았습니다 (PID $pid)." >&2
    return 1
  fi
  rm -f "$PID_FILE"
  drop_sock_dir   # 내 PC 전용 모드가 /tmp 에 만든 짧은 소켓 폴더
  i=0
  while [ -n "$(busy_ports)" ] && [ $i -lt 5 ]; do sleep 1; i=$((i + 1)); done
  if [ -n "$(busy_ports)" ]; then
    echo "멈췄지만 포트가 아직 쓰이고 있습니다:$(busy_ports)" >&2
    return 1
  fi
  echo "멈췄습니다."
}

# ---------- tail ----------

cmd_tail() {
  local lines="${1:-50}"
  case "$lines" in ''|*[!0-9]*) echo "줄수는 숫자여야 합니다: $lines" >&2; return 1 ;; esac
  [ -f "$CONSOLE" ] || { echo "콘솔 출력이 없습니다: $CONSOLE" >&2; return 1; }
  running_pid >/dev/null || echo "(서버가 돌고 있지 않습니다. 마지막 출력입니다)" >&2
  exec tail -n "$lines" -F "$CONSOLE"
}

# ---------- status ----------
# 프로세스는 PID 파일보다 리슨 포트로 본다 — PID 파일은 서버가 죽어도 남는다

cmd_status() {
  local up=0 total=0 name port pid health
  adopt_running_mode
  for spec in "nginx:$WEB_PORT" "Next.js:$NEXT_PORT" "FastAPI:$API_PORT" "동기화:$COLLAB_PORT"; do
    name="${spec%%:*}"; port="${spec##*:}"; total=$((total + 1))
    if port_busy "$port"; then
      up=$((up + 1)); printf '  %-6s 열림  %s\n' "$port" "$name"
    else
      printf '  %-6s 닫힘  %s\n' "$port" "$name"
    fi
  done
  if pid="$(running_pid)"; then echo "  관리 프로세스 PID $pid"; fi
  if [ "$up" -eq 0 ]; then
    echo "멈춤"
    return 3
  fi
  if [ "$TLS" != "0" ]; then
    health="$(tls_get 3 || true)"
  else
    health="$(curl -s --max-time 3 "$(health_url)" 2>/dev/null || true)"
  fi
  echo "  상태   ${health:-(응답 없음)}"
  if [ "$up" -eq "$total" ] && printf '%s' "$health" | grep -q '"status":"ok"'; then
    echo "돌고 있음 · $(health_url | sed 's|/api/health$|/|')"
    print_urls
    return 0
  fi
  echo "이상 — 일부만 열려 있거나 상태가 ok 가 아닙니다. 콘솔: $CONSOLE" >&2
  return 1
}

# ---------- _run (내부용 — start 가 백그라운드로 부른다) ----------

tls_names() {
  # 자체 서명 인증서에 넣을 이름 (SAN). 이 이름 · 주소로 접속해야 브라우저가 인증서를 맞다고 본다
  local ips
  ips="$( (hostname -I 2>/dev/null || ifconfig 2>/dev/null | awk '/inet /{print $2}') | tr ' ' '\n' | grep -E '^[0-9.]+$' || true)"
  local host
  host="$(hostname)"
  # PC 이름은 DHCP · 역방향 DNS 가 정할 수도 있다 — 이름에 쓰는 글자가 아니면 넣지 않는다 (nginx 설정에 들어간다, 3차 후속)
  printf '%s' "$host" | grep -qE "$NAME_RE" || host=localhost
  { echo "DNS:localhost"; echo "IP:127.0.0.1"; echo "DNS:$host"
    for ip in $ips; do echo "IP:$ip"; done
    for n in $(echo "${WIKI_TLS_NAMES:-}" | tr ',' ' '); do
      if echo "$n" | grep -qE '^[0-9.]+$'; then echo "IP:$n"; else echo "DNS:$n"; fi
    done; } | sort -u | paste -sd, -
}

# 인증서가 없으면 자체 서명 인증서를 만든다 (HTTPS 모드 · 내 PC 전용 모드의 https 돌려보내기가 쓴다)
ensure_cert() {
    # 키 폴더에 없으면 옛 위치(데이터 폴더 tls/)에서 옮기거나 새로 만든다 — 코드는 backend/app/keygen.py ensure_tls
    (cd "$ROOT/backend" && .venv/bin/python -m app.keygen ensure-tls "$TLS_DAYS" "$(tls_names)") || exit 1
    local lines="" ca=""
    if [ "$TLS_CERT_MODE" != "mldsa" ]; then
      [ -f "$TLS_CERT" ] && [ -f "$TLS_KEY" ] || { echo "인증서 · 키 중 하나가 없습니다: $TLS_CERT · $TLS_KEY" >&2; exit 1; }
      lines="ssl_certificate $TLS_CERT;
ssl_certificate_key $TLS_KEY;"; ca="$TLS_CERT"
    fi
    if [ "$TLS_CERT_MODE" != "rsa" ]; then
      [ -f "$TLS_PQ_CERT" ] && [ -f "$TLS_PQ_KEY" ] || { echo "인증서 · 키 중 하나가 없습니다: $TLS_PQ_CERT · $TLS_PQ_KEY" >&2; exit 1; }
      lines="${lines:+$lines
}ssl_certificate $TLS_PQ_CERT;
ssl_certificate_key $TLS_PQ_KEY;"; ca="$ca $TLS_PQ_CERT"
    fi
    printf '%s\n' "$lines" > "$TLS_CERTS"
    # shellcheck disable=SC2086 — 경로에 공백이 없다 (키 폴더 경로에 공백이 있으면 아래 cat 이 실패해 기동이 멈춘다)
    cat $ca > "$TLS_CA"
    case "$TLS_CERT_MODE" in
      both)  echo "서버 인증서 = both — RSA-2048 + ML-DSA-87 (브라우저가 지원하는 쪽을 준다)" ;;
      rsa)   echo "서버 인증서 = rsa — RSA-2048 만" ;;
      mldsa) echo "서버 인증서 = mldsa — ML-DSA-87 만"
             echo "경고: ML-DSA 를 지원하지 않는 브라우저 · 클라이언트는 경고 화면 없이 접속에 실패합니다 (WIKI_TLS_CERT_MODE=both 면 RSA 로 받는다)" ;;
    esac
}

# 내 PC 전용 모드 (pwa-local.sh) — http://localhost 로 연다. 그런데 사파리는 주소를 https:// 로 골라 접속할 때가 있다
# (같은 포트가 예전에 HTTPS 였던 기록 등). 그대로 두면 https 연결이 http 포트에서 깨져 페이지가 안 열린다 (2026-11-24 실측).
# 그래서 포트 입구(stream)에서 첫 바이트로 https · http 를 나눈다:
#   http  → 위키 서버 (unix 소켓 http.sock)
#   https → 자체 서명 인증서로 받고 http://localhost:포트 같은 주소로 302 (영구 리다이렉트는 쓰지 않는다). 인증서 경고가 한 번 뜬다
# 안쪽은 unix 소켓이라 새 포트를 열지 않는다. 실제 접속 주소는 PROXY protocol 로 넘겨 감사 로그의 IP 가 그대로다
# 지난 기동이 만든 짧은 소켓 폴더를 지운다. mktemp 가 만든 꼴(/tmp/wiki-sock.<영문 · 숫자>)과 정확히 같고, 링크가 아닌
# 이 계정의 폴더일 때만. 예전에는 접두어만 봐서 /tmp/wiki-sock.x/../../<다른 폴더> 같은 기록이면 그 폴더를 지웠다 (2026-12-11 검증)
drop_sock_dir() {
  local d
  [ -f "$RUN_DIR/sock-dir" ] || return 0
  d="$(head -1 "$RUN_DIR/sock-dir")"
  if printf '%s' "$d" | grep -qE '^/tmp/wiki-sock\.[A-Za-z0-9]{6,16}$' && [ ! -L "$d" ] && [ -d "$d" ] && [ -O "$d" ]; then
    rm -rf "$d"
  fi
  rm -f "$RUN_DIR/sock-dir"
}

prepare_local_split() {
  ensure_cert
  # https 로 잘못 온 브라우저를 http 로 돌려보내는 서버는 브라우저가 읽을 수 있는 RSA 인증서가 있어야 한다 — 브라우저는
  # ML-DSA 인증서를 받지 못한다. 인증서 모드(mldsa · both · rsa)와 상관없이 RSA 쌍을 갖춘다. 예전에는 기본값 mldsa 에서
  # RSA 파일이 없어 이 모드가 기동하지 못했다 (2026-12-11 검증에서 발견)
  (cd "$ROOT/backend" && WIKI_TLS_CERT_MODE=rsa .venv/bin/python -m app.keygen ensure-tls "$TLS_DAYS" "$(tls_names)") || exit 1
  local sock_dir="$RUN_DIR" http_sock tls_sock
  # macOS 의 unix 소켓 경로 길이 상한(104바이트). 데이터 폴더 경로가 길면(배포본은 홈 폴더 아래라 홈 경로가 길면 넘는다)
  # 이 계정만 쓰는 짧은 임시 폴더(mktemp -d — 0700)에 소켓을 둔다. 그 위치는 run/sock-dir 에 적고 stop 이 지운다 (2026-12-11 검증)
  drop_sock_dir
  if [ "${#RUN_DIR}" -ge 90 ]; then
    sock_dir="$(mktemp -d /tmp/wiki-sock.XXXXXX)" || { echo "오류: 소켓 폴더를 만들 수 없습니다 (/tmp)" >&2; echo "대안: WIKI_DATA_DIR 을 짧은 경로로 정하세요" >&2; exit 1; }
    printf '%s\n' "$sock_dir" > "$RUN_DIR/sock-dir"
  fi
  http_sock="$sock_dir/http.sock"; tls_sock="$sock_dir/https.sock"
  rm -f "$http_sock" "$tls_sock"   # 지난번에 남은 소켓이 있으면 nginx 가 자리를 잡지 못한다
  printf '%s\n' "listen unix:$http_sock proxy_protocol;" "set_real_ip_from unix:;" "real_ip_header proxy_protocol;" > "$RUN_DIR/listen.conf"
  cat > "$RUN_DIR/stream.conf" <<EOF2
stream {
    map \$ssl_preread_protocol \$wiki_upstream {
        ""      unix:$http_sock;
        default unix:$tls_sock;
    }
    server {
        listen $WEB_HOST:$WEB_PORT;
$(if has_ipv6_loopback; then echo "        listen [::1]:$WEB_PORT;   # 브라우저는 localhost 를 ::1 로 먼저 연다 — 다른 계정이 먼저 잡지 못하게 (보안 점검 3차 F6 · F12)"; fi)
        ssl_preread on;
        proxy_protocol on;
        proxy_pass \$wiki_upstream;
    }
}
EOF2
  cat > "$RUN_DIR/http-extra.conf" <<EOF2
server {
    listen unix:$tls_sock ssl proxy_protocol;
    ssl_certificate $TLS_CERT;
    ssl_certificate_key $TLS_KEY;
    include $TLS_CERTS;
    include $ROOT/scripts/lib/nginx-tls.conf;  # 프로토콜 · 암호 묶음 · 키 교환 (CNSA 2.0)
    set_real_ip_from unix:;
    real_ip_header proxy_protocol;
    # https 로 온 접속 → 같은 경로의 http 로. 주소는 고정 (Host 헤더를 믿지 않는다). 302 — 브라우저에 박히지 않는다
    return 302 http://localhost:$WEB_PORT\$request_uri;
}
EOF2
}

# http 방식(인증서 없음)에서는 브라우저가 보낸 주소 이름(Host)이 이 서버의 이름일 때만 받는다 (2026-12-07 보안 점검 F37).
# 다른 사이트가 자기 이름을 127.0.0.1 로 바꿔(DNS 리바인딩) 이 PC 의 브라우저로 로그인 · 최초 등록 API 를 두드리는 것을 막는다.
# https 방식은 인증서 이름이 맞지 않아 그 공격이 성립하지 않으므로 검사하지 않는다 (이름 · IP 로 접속하는 다른 PC 를 막지 않게)
write_host_check() {
  local n re=""
  set -f   # [::1] 을 파일 이름 패턴으로 펼치지 않게
  for n in $1; do
    [ -n "$n" ] || continue
    n="$(printf '%s' "$n" | tr 'A-Z' 'a-z' | sed -e 's/[].[\\]/\\&/g')"
    re="${re:+$re|}$n"
  done
  set +f
  printf '%s\n' "if (\$host !~ \"^($re)\$\") { return 421; }   # 이 서버 이름이 아니다 (보안 점검 F37)" > "$RUN_DIR/host-check.conf"
}

# nginx 설정 검사가 ML-DSA 인증서 때문에 실패하는가 (오류 글에 그 인증서 · 키 경로가 나온다)
pq_cert_fails() {
  local out
  out="$("$NGINX" -t -q -e "$LOG_DIR/nginx-error.log" -c "$RUN_DIR/nginx.conf" -p "$RUN_DIR" 2>&1)" && return 1
  printf '%s' "$out" | grep -qF -e "$TLS_PQ_CERT" -e "$TLS_PQ_KEY"
}

render_nginx_conf() {   # $1 = /api/tls 의 sigalg 자리에 넣을 값 ($ssl_sigalg 또는 빈 값), $2 = server_pq (true · false, 없으면 true)
  sed -e "s|@WEB_HOST@|$WEB_HOST|g" -e "s|@WEB_PORT@|$WEB_PORT|g" -e "s|@NEXT_PORT@|$NEXT_PORT|g" -e "s|@COLLAB_PORT@|$COLLAB_PORT|g" \
      -e "s|@RUN_DIR@|$RUN_DIR|g" -e "s|@LOG_DIR@|$LOG_DIR|g" -e "s|@BODY_MAX@|$BODY_MAX|g" -e "s|@IMPORT_BODY_MAX@|$IMPORT_BODY_MAX|g" -e "s|@IP_UPLOAD_MAX@|$IP_UPLOAD_MAX|g" -e "s|@API_PORT@|$API_PORT|g" -e "s|@WORKERS@|$WORKERS|g" -e "s|@TLS_LEVEL@|$TLS|g" \
      -e "s|@SSL_SIGALG@|$1|g" -e "s|@SERVER_PQ@|${2:-true}|g" \
      "$ROOT/scripts/lib/nginx.conf.template" > "$RUN_DIR/nginx.conf"
}

# 오래된 nginx 견디기 (2026-12-19 요청자 결정) — 배포판 nginx(Ubuntu 24.04: 1.24.0 · OpenSSL 3.0.13 실측)는
#  - $ssl_sigalg 변수를 모른다 → /api/tls 의 sigalg 를 빈 값으로 (로그인 화면의 RSA 경고만 빠진다)
#  - ML-KEM 키 교환 그룹을 모른다(OpenSSL 3.5 미만) → 양자내성 아닌 그룹만 건다 (/api/tls 의 server_pq=false — 로그인 화면이 서버 쪽 까닭으로 알린다)
# 설정 검사(nginx -t) 오류 글로 판정한다 — 버전 번호로 짐작하지 않는다. 그 밖의 오류는 건드리지 않고 맨 아래 nginx -t 가 찍는다
old_nginx() {
  local out i fixed_sig="" fixed_kx=""
  for i in 1 2; do
    out="$("$NGINX" -t -q -e "$LOG_DIR/nginx-error.log" -c "$RUN_DIR/nginx.conf" -p "$RUN_DIR" 2>&1)" && return 0
    if [ -z "$fixed_sig" ] && printf '%s' "$out" | grep -qF 'unknown "ssl_sigalg" variable'; then
      fixed_sig=1
      if [ -n "$fixed_kx" ]; then render_nginx_conf "" false; else render_nginx_conf ""; fi
      echo "경고: nginx 가 \$ssl_sigalg 를 몰라 로그인 화면이 서버 인증서 서명(RSA 경고)을 보이지 못합니다 — $("$NGINX" -v 2>&1)" >&2
    elif [ "$TLS" != "0" ] && [ -z "$fixed_kx" ] && printf '%s' "$out" | grep -qF 'SSL_CTX_set1_curves_list'; then
      sed -i.bak "s|nginx-tls-level$TLS\.conf;.*|nginx-tls-classic.conf;  # 키 교환 — nginx 가 양자내성 그룹을 몰라 nginx-tls-level$TLS.conf 대신 건다|" "$RUN_DIR/listen.conf" && rm -f "$RUN_DIR/listen.conf.bak"
      fixed_kx=1
      # 로그인 화면이 서버 쪽 까닭으로 알리게 /api/tls 의 server_pq 를 false 로
      if [ -n "$fixed_sig" ]; then render_nginx_conf "" false; else render_nginx_conf '$ssl_sigalg' false; fi
      echo "경고: nginx 의 OpenSSL 이 양자내성 키 교환(ML-KEM)을 몰라 WIKI_TLS=$TLS 대신 양자내성이 아닌 키 교환(X25519 · P-384)으로 엽니다 — $("$NGINX" -V 2>&1 | grep -o 'OpenSSL [0-9.]*' | tail -1)" >&2
      echo "대안: OpenSSL 3.5 이상으로 빌드된 nginx 로 바꾼 뒤 다시 시작하세요 (확인: nginx -V · docs/11. 서버 인증서 모드.md)" >&2
    else
      return 0
    fi
  done
}

# http2 지시어를 모르는 nginx(1.25.1 미만 — Ubuntu 24.04 의 1.24.0 실측) → listen 의 http2 로. HTTP/2 모듈이 없는 빌드면 HTTP/1.1.
# 다른 검사(pq_cert_fails · old_nginx)보다 먼저 한다 — nginx -t 는 첫 오류만 찍어, 이 오류가 남아 있으면 인증서 오류를 가린다
old_nginx_http2() {
  local out
  out="$("$NGINX" -t -q -e "$LOG_DIR/nginx-error.log" -c "$RUN_DIR/nginx.conf" -p "$RUN_DIR" 2>&1)" && return 0
  printf '%s' "$out" | grep -qF 'unknown directive "http2"' || return 0
  out="$("$NGINX" -V 2>&1 || true)"   # grep -q 가 파이프를 먼저 닫아 pipefail 로 틀리게 판정되지 않게 변수에 받는다
  if printf '%s' "$out" | grep -qF 'http_v2_module'; then
    sed -i.bak -e '/^http2 on;/d' -e 's/^\(listen [^;]* ssl\);/\1 http2;/' "$RUN_DIR/listen.conf"
  else
    sed -i.bak -e '/^http2 on;/d' "$RUN_DIR/listen.conf"
    echo "경고: nginx 에 HTTP/2 모듈이 없어 HTTP/1.1 로 엽니다 — 먼 거리에서 첫 화면이 느려진다" >&2
  fi
  rm -f "$RUN_DIR/listen.conf.bak"
}

prepare_nginx() {
  local scheme
  : > "$RUN_DIR/stream.conf"; : > "$RUN_DIR/http-extra.conf"   # 내 PC 전용 모드에서만 아래가 채운다
  # nginx 일꾼 수 — 여러 사람이 접속하는 방식은 CPU 수만큼(보안 점검 3차 F1), 이 PC 전용 모드는 한 사람이 쓰므로 2개
  WORKERS=auto
  local_pwa_mode && WORKERS=2
  : > "$TLS_CERTS"   # 인증서를 쓰는 방식이면 ensure_cert 가 채운다
  : > "$RUN_DIR/host-check.conf"   # http 방식에서만 아래가 채운다
  # nginx 를 거쳤다는 표 (X-Wiki-Proxy) — 기동마다 새로 만든다. FastAPI 는 이 표가 맞을 때만 X-Forwarded-For 를 믿는다.
  # 같은 PC 의 다른 프로그램이 Next.js · FastAPI 포트에 바로 붙어 IP 를 위조하지 못하게 (2026-12-07 보안 점검 F38)
  ( umask 077 && "$ROOT/backend/.venv/bin/python" -I -c 'import secrets; print(secrets.token_hex(32))' > "$RUN_DIR/proxy-token" ) || exit 1
  ( umask 077 && printf 'proxy_set_header X-Wiki-Proxy %s;\n' "$(cat "$RUN_DIR/proxy-token")" > "$RUN_DIR/proxy-token.conf" )
  export WIKI_PROXY_TOKEN_FILE="$RUN_DIR/proxy-token"
  if [ "$TLS" != "0" ]; then
    ensure_cert
    scheme="https"
    printf '%s\n' "listen $WEB_HOST:$WEB_PORT ssl;" \
      "$(if guard_ipv6_loopback; then echo "listen [::1]:$WEB_PORT ssl;  # 인증서에 localhost 가 있다 — 다른 계정이 ::1 을 먼저 잡지 못하게 (6차 F36)"; fi)" \
      "include $TLS_CERTS;  # 서버 인증서 — 모드(WIKI_TLS_CERT_MODE)대로 (03 §2-8)" \
      "include $ROOT/scripts/lib/nginx-tls.conf;  # 프로토콜 · 암호 묶음 (CNSA 2.0)" \
      "include $ROOT/scripts/lib/nginx-tls-level$TLS.conf;  # 키 교환 — 보안 수준 WIKI_TLS" \
      "http2 on;  # HTTP/2 — 연결 하나로 여러 요청. 2027-01-01 Chrome 실측: RTT 50ms 에서 첫 화면 482 → 377ms. 1.25.1 미만 nginx 는 old_nginx_http2 가 listen 의 http2 로 바꾼다" \
      "error_page 497 =307 https://\$host:\$server_port\$request_uri;  # http 로 오면 https 로 (임시 리다이렉트)" \
      > "$RUN_DIR/listen.conf"
  else
    scheme="http"
    if local_pwa_mode; then
      echo "HTTPS 없이 이 PC 에서만 엽니다 (scripts/pwa-local.sh — 내 PC 전용 PWA)."
      prepare_local_split
      write_host_check "localhost 127.0.0.1 [::1]"
    else
      echo "경고: WIKI_TLS=0 — HTTPS 없이 엽니다. 시험 전용입니다." >&2
      printf '%s\n' "listen $WEB_HOST:$WEB_PORT;" > "$RUN_DIR/listen.conf"
      write_host_check "localhost 127.0.0.1 [::1] $WEB_HOST $(tls_names | tr ',' '\n' | sed 's/^[A-Z]*://' | tr '\n' ' ')"
    fi
  fi
  local sigalg='$ssl_sigalg'   # 모르는 nginx 면 아래 old_nginx 가 빈 값으로 다시 쓴다
  render_nginx_conf "$sigalg"
  old_nginx_http2
  # both 모드에서 nginx 의 OpenSSL 이 ML-DSA 인증서를 읽지 못하면 RSA 만 걸고 크게 알린다 — 기동은 막지 않는다.
  # mldsa 모드는 내려갈 곳이 없으므로 아래 nginx -t 가 실패해 기동이 멈춘다.
  # 'ML-DSA 를 읽지 못했다' 는 nginx 오류에 ML-DSA 인증서 경로가 나올 때만 말한다 — 예전에는 다른 까닭(다른 인증서 파일 없음 ·
  # 설정 오류)의 실패도 모두 이 문구로 찍어 실제 원인을 가렸다. 그 밖의 실패는 맨 아래 nginx -t 가 원래 오류를 찍는다
  if [ "$TLS_CERT_MODE" = "both" ] && [ -s "$TLS_CERTS" ] && pq_cert_fails; then
    printf '%s\n' "ssl_certificate $TLS_CERT;" "ssl_certificate_key $TLS_KEY;" > "$TLS_CERTS"
    cat "$TLS_CERT" > "$TLS_CA"
    echo "경고: nginx 가 양자내성(ML-DSA-87) 인증서를 읽지 못해 RSA 인증서만 겁니다 — $("$NGINX" -V 2>&1 | grep -o 'OpenSSL [0-9.]*' | tail -1)" >&2
    echo "대안: ML-DSA 를 지원하는 OpenSSL 로 빌드된 nginx 로 바꾼 뒤 다시 시작하세요 (확인: nginx -V · docs/design/03. 아키텍처.md §2-8)" >&2
    echo "대안: 키 파일이 깨졌으면 지우고 다시 시작하면 새로 만듭니다 — rm \"$TLS_PQ_CERT\" \"$TLS_PQ_KEY\" (그 인증서를 신뢰 등록한 PC 는 다시 등록해야 한다)" >&2
  fi
  old_nginx
  if [ "$TLS_CERT_MODE" = "mldsa" ] && pq_cert_fails; then
    echo "오류: mldsa 모드인데 nginx 가 ML-DSA-87 인증서를 읽지 못했습니다 — $("$NGINX" -V 2>&1 | grep -o 'OpenSSL [0-9.]*' | tail -1)" >&2
    echo "대안: WIKI_TLS_CERT_MODE=both 로 기동하거나(RSA 로 받는다), 키 파일이 깨졌으면 rm \"$TLS_PQ_CERT\" \"$TLS_PQ_KEY\" 후 다시 시작" >&2
    exit 1
  fi
  "$NGINX" -t -q -e "$LOG_DIR/nginx-error.log" -c "$RUN_DIR/nginx.conf" -p "$RUN_DIR"
  echo "nginx = $("$NGINX" -v 2>&1) · $scheme://$WEB_HOST:$WEB_PORT → Next.js 127.0.0.1:$NEXT_PORT"
}

# 로그인 화면 회사 이름 · 로고 (FR-164) — branding.env 를 글자로만 읽어(명령 실행 없음) WIKI_BRAND_NAME · WIKI_BRAND_LOGO · WIKI_BRAND_FAVICON · WIKI_BRAND_FONT 만 넘긴다.
# 다른 값(WIKI_DATA_DIR 등)은 이 파일로 바꿀 수 없다. 그림 · 글꼴의 상대 경로는 branding.env 가 있는 폴더 기준.
# 값 검사(길이 · 파일 · 형식 · 크기)는 FastAPI 가 기동할 때 한다 (backend/app/branding.py) — 틀리면 기동이 멈춘다.
load_branding() {
  if [ ! -f "$BRAND_FILE" ]; then
    echo "branding = 없음 (기본 로그인 화면) · $BRAND_FILE"
    return 0
  fi
  local out line k v dir
  # bash 로 source 하지 않는다 — 파일을 고칠 수 있는 사람이 이 계정 권한으로 명령을 실행하게 된다 (2026-12-07 보안 점검 L16).
  # 글자로만 읽는 파서(scripts/lib/env_file.py, Windows 기동 스크립트와 같은 것)로 네 값만 받는다
  if ! out="$("$ROOT/backend/.venv/bin/python" -I "$ROOT/scripts/lib/env_file.py" "$BRAND_FILE" \
      WIKI_BRAND_NAME WIKI_BRAND_LOGO WIKI_BRAND_FAVICON WIKI_BRAND_FONT 2>&1)"; then
    echo "[board-ctl] 오류: 회사 이름 · 로고 설정 파일을 읽지 못했습니다: $BRAND_FILE" >&2
    echo "$out" | sed 's/^/[board-ctl]   /' >&2
    echo "[board-ctl] 대안: 파일을 고치거나(형식: conf/branding.env.example) 치우고 다시 시작하세요 — mv \"$BRAND_FILE\" \"$BRAND_FILE.off\"" >&2
    exit 1
  fi
  dir="$(cd "$(dirname "$BRAND_FILE")" && pwd)"
  while IFS= read -r line; do
    k="${line%%=*}"; v="${line#*=}"
    case "$k" in WIKI_BRAND_NAME|WIKI_BRAND_LOGO|WIKI_BRAND_FAVICON|WIKI_BRAND_FONT) ;; *) continue ;; esac
    if [ "$k" != WIKI_BRAND_NAME ] && [ -n "$v" ]; then
      case "$v" in /*|"~"*) ;; *) v="$dir/$v" ;; esac
    fi
    export "$k=$v"
  done <<< "$out"
  echo "branding = $BRAND_FILE (이름 ${WIKI_BRAND_NAME:-없음} · 로고 ${WIKI_BRAND_LOGO:-없음} · 파비콘 ${WIKI_BRAND_FAVICON:-없음} · 글꼴 ${WIKI_BRAND_FONT:-없음})"
}

cmd_run() {
  mkdir -p "$RUN_DIR" "$LOG_DIR"
  prepare_nginx
  load_branding

  local API_PID="" WEB_PID="" NGX_PID="" COL_PID=""
  cleanup() {
    [ -n "$NGX_PID" ] && kill "$NGX_PID" 2>/dev/null || true
    [ -n "$COL_PID" ] && kill "$COL_PID" 2>/dev/null || true
    [ -n "$WEB_PID" ] && kill "$WEB_PID" 2>/dev/null || true
    # FastAPI 는 동기화 서버가 끝난 뒤에 끈다 — 동기화 서버는 끝날 때 초안을 FastAPI 에 맡기는데, 먼저 끄면 포트가 비어
    # 그 사이 다른 계정이 잡은 포트로 collab.key · 초안이 갈 수 있었다 (보안 점검 4차 F4)
    [ -n "$COL_PID" ] && wait "$COL_PID" 2>/dev/null || true
    [ -n "$API_PID" ] && kill "$API_PID" 2>/dev/null || true
    wait 2>/dev/null || true
  }
  trap 'cleanup; exit 0' INT TERM
  trap cleanup EXIT

  (cd "$ROOT/backend" && exec .venv/bin/uvicorn app.main:create_app --factory --no-proxy-headers \
    --host 127.0.0.1 --port "$API_PORT") &
  API_PID=$!
  # 뒤에 띄우는 것들이 이 포트로 비밀값 · 쿠키를 보낸다 — FastAPI 가 포트를 잡은 것을 확인한 뒤에 띄운다 (보안 점검 3차 F4 · F13)
  wait_owned FastAPI "$API_PORT" "$API_PID" || exit 1
  if [ "${WIKI_DEV:-0}" = "1" ]; then
    # 개발 모드. /mnt/c (WSL 에서 Windows 디스크) 처럼 파일 변경 알림이 오지 않는 곳도 있어 폴링으로 본다
    # next.config.ts 의 rewrites 는 개발 모드에서 실행할 때 읽는다 — API 포트를 바꿨으면 그 주소를 넘겨야 한다
    # (빌드본은 빌드 때 고정 — docs/04 §3-3). 넘기지 않으면 기본 8300 으로 가서 ECONNREFUSED (2026-11-29 실측)
    echo "Next.js = 개발 모드 (next dev, 빌드 없이 반영)"
    (cd "$ROOT/frontend" && WATCHPACK_POLLING=true CHOKIDAR_USEPOLLING=1 WIKI_BACKEND_URL="http://127.0.0.1:$API_PORT" \
      exec node_modules/.bin/next dev --port "$NEXT_PORT" --hostname 127.0.0.1) &
  else
    (cd "$ROOT/frontend/.next/standalone" && PORT="$NEXT_PORT" HOSTNAME=127.0.0.1 exec node server.js) &
  fi
  WEB_PID=$!
  (cd "$ROOT/collab" && WIKI_KEY_DIR="$KEY_DIR" WIKI_API_PORT="$API_PORT" WIKI_COLLAB_PORT="$COLLAB_PORT" \
    exec node server.mjs) &
  COL_PID=$!
  # nginx 가 이 두 포트로 로그인 쿠키 · 프록시 표를 보낸다 — 각자 자기 포트를 잡은 뒤에 nginx 를 띄운다 (3차 F13)
  wait_owned Next.js "$NEXT_PORT" "$WEB_PID" || exit 1
  wait_owned 동기화 "$COLLAB_PORT" "$COL_PID" || exit 1
  "$NGINX" -e "$LOG_DIR/nginx-error.log" -c "$RUN_DIR/nginx.conf" -p "$RUN_DIR" -g "daemon off;" &
  NGX_PID=$!

  # 하나라도 끝나면 나머지도 멈춘다 (bash 3.2 에는 wait -n 이 없어 돌며 확인). 0.05초마다 본다 — 죽은 프로그램의 포트가 비면
  # 같은 PC 의 다른 계정이 그 포트를 잡을 수 있고, 알아채기 전까지 nginx · Next.js 가 그쪽으로 로그인 쿠키를 계속 보냈다.
  # 예전에는 1초마다 봐서 그 틈이 1초였다 (보안 점검 5차 F4). 알아채면 cleanup 이 nginx 부터 끈다
  while kill -0 "$API_PID" 2>/dev/null && kill -0 "$WEB_PID" 2>/dev/null && kill -0 "$NGX_PID" 2>/dev/null \
        && kill -0 "$COL_PID" 2>/dev/null; do
    sleep 0.05
  done
  local gone=""
  kill -0 "$API_PID" 2>/dev/null || gone="$gone FastAPI"
  kill -0 "$WEB_PID" 2>/dev/null || gone="$gone Next.js"
  kill -0 "$NGX_PID" 2>/dev/null || gone="$gone nginx"
  kill -0 "$COL_PID" 2>/dev/null || gone="$gone 동기화"
  echo "$(date '+%F %T') 서버 하나가 멈춰 나머지도 멈춥니다. 멈춘 것:$gone" >&2
  exit 1
}

# ---------- 진입 ----------

# start · restart 뒤의 인자 (순서 무관): dev(개발 모드) · mldsa|both|rsa(서버 인증서 모드, 2026-12-07 요청자 지시 — 개발 모드에서도
# 환경변수 없이 고르게). 그 밖의 값은 오류. 인증서 모드는 _run(따로 뜨는 프로세스)과 FastAPI 가 같이 보도록 환경변수로도 넘긴다
start_mode() {
  local a
  for a in ${1+"$@"}; do   # bash 3.2 는 인자가 없을 때 "$@" 를 set -u 오류로 본다
    case "$a" in
      # start 는 원래 로그를 따라 보지 않고 끝난다 — 예전 명령(dist.sh · 비상 CLI 안내 · 문서)의 --no-tail 을 그대로 받는다
      --no-tail) ;;
      dev) export WIKI_DEV=1 ;;
      mldsa|both|rsa) export WIKI_TLS_CERT_MODE="$a"; TLS_CERT_MODE="$a" ;;
      *)   echo "알 수 없는 방식: $a (start · restart 뒤에는 dev 와 인증서 모드 mldsa · both · rsa 만 올 수 있습니다)" >&2; echo >&2; usage >&2; exit 1 ;;
    esac
  done
}

case "${1:-}" in
  start)   shift; start_mode ${1+"$@"}; cmd_start ;;
  stop)    cmd_stop ;;
  restart) shift; start_mode ${1+"$@"}; cmd_stop && cmd_start ;;
  status)  cmd_status ;;
  tail)    cmd_tail "${2:-}" ;;
  help|-h|--help) usage; exit 0 ;;
  _run)    cmd_run ;;
  "")      usage; exit 1 ;;
  *)       echo "알 수 없는 명령: $1" >&2; echo >&2; usage >&2; exit 1 ;;
esac
