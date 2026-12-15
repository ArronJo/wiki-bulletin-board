#!/usr/bin/env bash
# 위키 운영 명령 (백업 · 비밀번호 초기화 · 페퍼 키 · IP 차단 끄기 · 스페이스 넣기). 사용법은 인자 없이 실행하면 나온다. 설명: scripts/docs/08. wiki-admin.html
#
# - 어느 폴더에서 실행해도 된다. 프로젝트 위치는 이 파일의 위치로 찾는다
# - 실제 일은 backend/app/cli.py 가 한다. 이 스크립트는 인자를 확인하고 넘기기만 한다 (종료코드도 그대로)
# - DB 백업 파일 · 키 백업은 따로 있다: scripts/db-backup.sh · scripts/keys.sh
# - 데이터 폴더를 바꿔 쓰면 서버를 띄울 때와 같은 WIKI_DATA_DIR 을 함께 준다. 키 위치는 conf/keys.env 를 같이 읽는다
set -euo pipefail
umask 077   # 만드는 백업 · DB 사본을 이 계정만 읽게 (보안 점검 F39)

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="$ROOT/backend/.venv/bin/python"

usage() {
  cat <<EOF2
사용법: $(basename "$0") <명령>

  backup                       지금 바로 백업 (정기 백업과 같은 동작, 데이터 폴더 backups/)
  reset-password <아이디>      난수 임시 비밀번호 발급 + 잠금 해제 (비상 복구. 임시 비밀번호는 이 터미널에 한 번만 나온다)
  reset-all-passwords [--out <CSV>]
                               모든 계정 비밀번호 일괄 초기화 (비상 — 유출 대응). 모두 로그아웃되고, 임시 비밀번호 목록은
                               이 터미널에 한 번 나온다. --out 을 주면 그 CSV(권한 600)에도 쓴다 — 전달이 끝나면 지운다
  pepper-status                페퍼 키 버전과 버전별 사용자 수
  rotate-pepper                페퍼 키 새 버전 만들기 (서버를 다시 시작해야 적용)
  retire-pepper <버전>         아무도 안 쓰는 옛 페퍼 키 지우기
  rotate-audit-key             감사 로그 키 새 버전 만들기 (서버를 다시 시작하면 모든 감사 로그를 새 키로 다시 잇는다)
  retire-audit-key <버전>      지금 사슬이 쓰지 않는 옛 감사 로그 키 지우기 (그 키로 만든 옛 백업은 검증할 수 없게 된다)
  secret-key-status            비밀값 키 버전과 버전별 사용 수 (비밀값 · 업로드 파일 · 유출 안내 조회)
  rotate-secret-key            비밀값 키 새 버전 만들기 (서버를 다시 시작하면 비밀값 · 업로드 파일을 새 키로 옮긴다)
  retire-secret-key <버전>     아무것도 안 쓰는 옛 비밀값 키 지우기
  ip-block-off                 IP 차단 끄기 (비상 — 화면에 들어올 수 없을 때. 떠 있는 서버는 10초 안에 따른다)
  import-space <폴더> --name <이름> [--as <아이디>] [--check]
                               스페이스 내보내기 형식 폴더를 새 스페이스로 넣기
  help                         이 안내

어느 폴더에서 실행해도 된다. 예: $ROOT/scripts/$(basename "$0") backup
EOF2
}

fail() {
  echo "[wiki-admin] 오류: $1" >&2
  [ -n "${2:-}" ] && echo "[wiki-admin] 대안: $2" >&2
  exit 1
}

run_cli() {
  [ -x "$PY" ] || fail "백엔드 실행 환경이 없습니다: $PY" "$ROOT/scripts/build.sh"
  cd "$ROOT/backend" && exec "$PY" -m app.cli "$@"
}

cmd="${1:-}"
case "$cmd" in
  backup|pepper-status|rotate-pepper|ip-block-off|rotate-audit-key|secret-key-status|rotate-secret-key)
    [ $# -eq 1 ] || { echo "인자가 너무 많습니다." >&2; usage >&2; exit 1; }
    run_cli "$cmd" ;;
  reset-password)
    [ $# -eq 2 ] && [ -n "$2" ] || { echo "아이디 하나를 정하세요." >&2; usage >&2; exit 1; }
    run_cli reset-password "$2" ;;
  reset-all-passwords)
    case "$#:${2:-}" in
      1:) run_cli reset-all-passwords ;;
      3:--out) out="$3"; case "$out" in /*) ;; *) out="$PWD/$out" ;; esac   # backend 로 옮기기 전에 절대 경로로
               run_cli reset-all-passwords --out "$out" ;;
      *) echo "사용법: reset-all-passwords [--out <CSV>]" >&2; usage >&2; exit 1 ;;
    esac ;;
  retire-audit-key|retire-secret-key)
    [ $# -eq 2 ] || { echo "버전 하나를 정하세요." >&2; usage >&2; exit 1; }
    if [ "$cmd" = retire-secret-key ]; then hint="$ROOT/scripts/wiki-admin.sh secret-key-status 로 버전 번호를 확인하세요"
    else hint="서버 기동 로그의 'audit = … key v<번호>' 줄과 키 파일(키 폴더의 audit-hmac.key)의 버전 번호를 확인하세요"; fi
    case "$2" in ''|*[!0-9]*) fail "버전은 숫자여야 합니다: $2" "$hint" ;; esac
    run_cli "$cmd" "$2" ;;
  retire-pepper)
    [ $# -eq 2 ] || { echo "버전 하나를 정하세요." >&2; usage >&2; exit 1; }
    case "$2" in ''|*[!0-9]*) fail "버전은 숫자여야 합니다: $2" "$ROOT/scripts/wiki-admin.sh pepper-status 로 버전 번호를 확인하세요" ;; esac
    run_cli retire-pepper "$2" ;;
  import-space)
    [ $# -ge 2 ] || { echo "폴더를 정하세요." >&2; usage >&2; exit 1; }
    folder="$2"; shift 2
    case "$folder" in /*) ;; *) folder="$PWD/$folder" ;; esac   # backend 로 옮기기 전에 절대 경로로
    run_cli import-space "$folder" "$@" ;;
  help|-h|--help) usage ;;
  "") usage >&2; exit 1 ;;
  *) echo "알 수 없는 명령: $cmd" >&2; echo >&2; usage >&2; exit 1 ;;
esac
