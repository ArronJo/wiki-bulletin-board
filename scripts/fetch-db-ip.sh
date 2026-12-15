#!/usr/bin/env bash
# DB-IP IP to City Lite(IP 위치 데이터) 원본 파일을 받는다. 사용법은 인자 없이 실행하면 나온다. 설명: scripts/docs/10. fetch-db-ip.html
#
# - 인터넷이 되는 PC 에서 실행한다. 받기만 한다 — DB 에 넣는 일은 위키 화면 계정 메뉴 → IP 위치 데이터 → 업로드 (관리자)
# - 출처: https://db-ip.com/db/download/ip-to-city-lite — CC BY 4.0, 매월 1일께 새 판. 받는 것은 그 약관에 따른다
# - 기본 저장 위치: 위키 데이터 폴더의 sources/ip-location/. 망분리 반입용이면 --to 로 USB 등 다른 폴더
# - 받는 중 끊겨도 반쪽 파일이 남지 않게 .part 로 받고, 압축 검사를 통과하면 이름을 바꾼다
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="$ROOT/backend/.venv/bin/python"
BASE_URL="https://download.db-ip.com/free"
FETCHED=""
FETCHED_SHA=""   # 이번에 받은 바이트의 sha256 (3차 F15)

usage() {
  cat <<EOF2
사용법: $(basename "$0") <명령>

  fetch [YYYY-MM] [--to 폴더]  그 달 판을 받는다. 판을 안 정하면 이번 달, 아직 안 나왔으면 지난달
  list [--to 폴더]             받아 둔 파일 · 크기 · sha256
  help                         이 안내

기본 폴더는 위키 데이터 폴더의 sources/ip-location/ 이다. 끝나면 받은 파일의 위치를 찍는다.
받은 뒤: 위키 화면 계정 메뉴 → IP 위치 데이터 → 업로드 (관리자)
EOF2
}

fail() {
  echo "[fetch-db-ip] 오류: $1" >&2
  [ -n "${2:-}" ] && echo "[fetch-db-ip] 대안: $2" >&2
  exit 1
}

sha() { if command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1" | cut -d' ' -f1; else sha256sum "$1" | cut -d' ' -f1; fi; }

# 지난달 (GNU date · BSD date 모두)
last_month() { date -v-1m +%Y-%m 2>/dev/null || date -d "$(date +%Y-%m-15) -1 month" +%Y-%m; }

default_dir() {
  [ -x "$PY" ] || fail "위키 데이터 폴더를 알 수 없습니다 (백엔드 실행 환경 없음: $PY)" "--to 로 받을 폴더를 정하세요. 예: $ROOT/scripts/fetch-db-ip.sh fetch --to /Volumes/USB"
  local data
  data="$(cd "$ROOT/backend" && "$PY" -c 'from app.config import load_settings; print(load_settings().data_dir)')"
  echo "$data/sources/ip-location"
}

check_dir() {
  case "$1" in *"/Mobile Documents/"*) fail "iCloud 폴더에는 받지 않습니다: $1" "--to 로 iCloud 밖 폴더를 정하세요" ;; esac
}

# 받기. 성공 0, 그 판이 아직 없으면(404) 2, 그 밖의 실패 1
# 매번 이 계정만 쓰는 임시 폴더(mktemp -d)에 새로 받아 압축 검사를 한 뒤 옮긴다. sha256 은 이번에 받은 바이트로만 계산한다.
# 예전에는 대상 폴더에 같은 이름의 파일이 있으면 확인 없이 그 파일을 '받은 것' 으로 쓰고 그 sha256 을 찍었다 — USB 처럼
# 다른 사람도 쓸 수 있는 폴더에 심어 둔 파일이 국가별 차단 기준으로 들어갈 수 있었다 (보안 점검 3차 F15)
get() {
  local month="$1" dir="$2" name code tmp new
  name="dbip-city-lite-$month.csv.gz"
  FETCHED="$(cd "$dir" && pwd -P)/$name"   # 끝에 '다운로드 위치' 로 찍는다
  tmp="$(mktemp -d)" || fail "임시 폴더를 만들 수 없습니다" "TMPDIR 를 쓸 수 있는 폴더로 정하고 다시 실행하세요"
  echo "[fetch-db-ip] 받는 중: $BASE_URL/$name"
  code="$(curl -sSL -o "$tmp/$name" -w '%{http_code}' "$BASE_URL/$name" || echo 000)"
  if [ "$code" = "404" ]; then rm -rf "$tmp"; return 2; fi
  if [ "$code" != "200" ]; then
    rm -rf "$tmp"
    fail "받지 못했습니다 (HTTP $code): $BASE_URL/$name" "인터넷 연결 · 프록시를 확인하고 다시 실행하세요: $ROOT/scripts/fetch-db-ip.sh fetch $month"
  fi
  gzip -t "$tmp/$name" 2>/dev/null || { rm -rf "$tmp"; fail "받은 파일이 깨졌습니다: $name" "다시 실행하세요: $ROOT/scripts/fetch-db-ip.sh fetch $month"; }
  FETCHED_SHA="$(sha "$tmp/$name")"
  if [ -L "$dir/$name" ] || [ -L "$dir/$name.part" ]; then
    rm -rf "$tmp"
    fail "대상 이름이 다른 곳을 가리키는 링크입니다: $dir/$name" "링크를 지우거나 다른 폴더를 --to 로 정하세요"
  fi
  if [ -f "$dir/$name" ]; then
    if [ "$(sha "$dir/$name")" = "$FETCHED_SHA" ]; then
      echo "[fetch-db-ip] 같은 판이 이미 있습니다 — 방금 받은 것과 내용이 같습니다"
      rm -rf "$tmp"
      return 0
    fi
    echo "[fetch-db-ip] 주의: 폴더에 있던 같은 이름의 파일이 방금 받은 것과 다릅니다 — 방금 받은 것으로 바꿉니다" >&2
  fi
  rm -f "$dir/$name.part"
  cp "$tmp/$name" "$dir/$name.part" && mv -f "$dir/$name.part" "$dir/$name" \
    || { rm -rf "$tmp"; fail "받은 파일을 폴더에 옮기지 못했습니다: $dir" "쓸 수 있는 폴더를 --to 로 정하세요"; }
  rm -rf "$tmp"
  new="$(sha "$dir/$name")"
  [ "$new" = "$FETCHED_SHA" ] || fail "옮긴 파일이 받은 것과 다릅니다 — 옮기는 사이에 누가 바꿨을 수 있습니다: $dir/$name" "다른 사람이 쓸 수 없는 폴더를 --to 로 정해 다시 받으세요"
  echo "[fetch-db-ip] 받았습니다 ($(du -h "$dir/$name" | cut -f1))"
  return 0
}

cmd_fetch() {
  local month="" dir=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --to) [ -n "${2:-}" ] || fail "--to 뒤에 폴더를 정하세요" "$ROOT/scripts/fetch-db-ip.sh fetch --to /Volumes/USB"; dir="$2"; shift 2 ;;
      [0-9][0-9][0-9][0-9]-[0-9][0-9]) [ -z "$month" ] || fail "판은 하나만 정합니다" ""; month="$1"; shift ;;
      *) fail "알 수 없는 인자: $1" "$ROOT/scripts/fetch-db-ip.sh fetch $(date +%Y-%m)" ;;
    esac
  done
  command -v curl >/dev/null || fail "curl 이 없습니다" "curl 을 설치하세요"
  [ -n "$dir" ] || dir="$(default_dir)"
  check_dir "$dir"
  mkdir -p "$dir" || fail "폴더를 만들 수 없습니다: $dir" "쓸 수 있는 폴더를 --to 로 정하세요"
  if [ -n "$month" ]; then
    get "$month" "$dir" && rc=0 || rc=$?
    [ "$rc" -eq 2 ] && fail "그 달 판이 없습니다: $month" "지난달 판: $ROOT/scripts/fetch-db-ip.sh fetch $(last_month)"
    [ "$rc" -eq 0 ] || exit 1
  else
    get "$(date +%Y-%m)" "$dir" && rc=0 || rc=$?
    if [ "$rc" -eq 2 ]; then
      echo "[fetch-db-ip] 이번 달 판이 아직 없습니다 — 지난달 판을 받습니다"
      get "$(last_month)" "$dir" && rc=0 || rc=$?
      [ "$rc" -eq 2 ] && fail "이번 달 · 지난달 판이 모두 없습니다" "https://db-ip.com/db/download/ip-to-city-lite 에서 지금 판 이름을 확인하세요"
    fi
    [ "$rc" -eq 0 ] || exit 1
  fi
  echo "[fetch-db-ip] sha256: $FETCHED_SHA   ← 이번에 받은 바이트의 값. 반입 · 업로드한 파일과 대조한다"
  echo "[fetch-db-ip] 다운로드 위치: $FETCHED"
  echo "[fetch-db-ip] 다음: 위키 화면 계정 메뉴 → IP 위치 데이터 → 업로드 (관리자) 에서 이 파일을 고른다"
}

cmd_list() {
  local dir=""
  if [ "${1:-}" = "--to" ]; then [ -n "${2:-}" ] || fail "--to 뒤에 폴더를 정하세요" ""; dir="$2"; fi
  [ -n "$dir" ] || dir="$(default_dir)"
  local found=0 f
  echo "[fetch-db-ip] 폴더: $(cd "$dir" 2>/dev/null && pwd -P || echo "$dir")"
  for f in "$dir"/dbip-city-lite-*.csv.gz; do
    [ -f "$f" ] || continue
    found=1
    echo "$(basename "$f")  $(du -h "$f" | cut -f1)  sha256 $(sha "$f")"
  done
  [ "$found" -eq 1 ] || { echo "[fetch-db-ip] 받아 둔 파일이 없습니다: $dir"; exit 3; }
}

case "${1:-}" in
  fetch) shift; cmd_fetch "$@" ;;
  list) shift; [ $# -le 2 ] || { echo "인자가 너무 많습니다." >&2; usage >&2; exit 1; }; cmd_list "$@" ;;
  help|-h|--help) usage ;;
  "") usage >&2; exit 1 ;;
  *) echo "알 수 없는 명령: $1" >&2; echo >&2; usage >&2; exit 1 ;;
esac
