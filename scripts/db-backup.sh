#!/usr/bin/env bash
# DB · 이미지 백업 (암호 건 파일 하나). 사용법은 인자 없이 실행하면 나온다. 설명: scripts/docs/05. db-backup.html
#
# - export 는 서버가 떠 있어도 된다. import 는 서버를 멈춘 뒤에 한다
# - 백업 암호는 화면에 보이지 않게 입력받는다. 인자로 받지 않는다 (ps 에 보인다)
# - 키는 들어 있지 않다. 키는 scripts/keys.sh 로 따로 백업한다
# - 실제 일은 backend/app/cli.py (db-export · db-import) 가 한다. 암호화: backend/app/db_backup.py
set -euo pipefail
umask 077   # 만드는 백업 · DB 사본을 이 계정만 읽게 (보안 점검 F39)

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="$ROOT/backend/.venv/bin/python"

usage() {
  cat <<EOF2
사용법: $(basename "$0") <명령>

  export <백업파일>   DB · 이미지를 암호 건 파일 하나로 내보낸다 (소스 · 데이터 폴더 안은 안 된다)
  import <백업파일>   그 파일로 되살린다. 서버를 먼저 멈춘다. 지금 데이터는 *.before-restore-<시각> 으로 남긴다
  help                이 안내

데이터 폴더를 바꿔 쓰고 있으면 서버를 띄울 때와 같은 WIKI_DATA_DIR 을 함께 준다. 키 위치는 conf/keys.env 를 같이 읽는다.
EOF2
}

abs() { case "$1" in /*) echo "$1" ;; *) echo "$PWD/$1" ;; esac; }

case "${1:-}" in
  export|import)
    [ -n "${2:-}" ] || { echo "백업파일을 정하세요." >&2; usage >&2; exit 1; }
    [ $# -eq 2 ] || { echo "인자가 너무 많습니다." >&2; usage >&2; exit 1; }
    file="$(abs "$2")"
    cd "$ROOT/backend" && exec "$PY" -m app.cli "db-$1" "$file"
    ;;
  help|-h|--help) usage; exit 0 ;;
  "") usage; exit 1 ;;
  *) echo "알 수 없는 명령: $1" >&2; echo >&2; usage >&2; exit 1 ;;
esac
