#!/usr/bin/env bash
# 사용자 매뉴얼을 만든다. 설명: docs/manual/00. 목차.md
#
# - 원본은 docs/manual/src/*.md (장마다 한 파일) 와 docs/manual/images/ 한 벌이다
#   영어판은 docs/manual/src-en/ 와 docs/manual/images-en/ (그림 파일 이름은 한글판과 같다)
# - build 가 docs/manual/dist/ 에 언어마다 두 가지를 만든다
#     위키 사용자 매뉴얼 (가져오기용).zip — 위키 '관리 ▾ → 데이터 관리 → 가져오기' 로 새 스페이스('사용자 매뉴얼')에 넣는다
#     위키 사용자 매뉴얼.html           — 배포 · 인쇄용 한 파일 (그림 포함, 외부 요청 없음)
#     Wiki User Manual (for import).zip · Wiki User Manual.html — 영어판 (스페이스 'User Manual (English)')
# - 변환은 frontend/scripts/manual-build.mjs (@tiptap/markdown — 위키 MD 업로드와 같은 패키지)
# - 서버는 떠 있지 않아도 된다. 위키 DB 를 건드리지 않는다
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/docs/manual/dist"

usage() {
  cat <<EOF2
사용법: $(basename "$0") <명령>

  build   docs/manual/src (한글) · src-en (영어) 로 위키 가져오기용 zip 과 배포용 HTML 을 만든다 → docs/manual/dist/
  help    이 안내
EOF2
}

fail() {
  echo "[manual] 오류: $1" >&2
  [ -n "${2:-}" ] && echo "[manual] 대안: $2" >&2
  exit 1
}

cmd_build() {
  command -v node >/dev/null 2>&1 || fail "node 가 없습니다" "Node.js 를 설치한 뒤 다시 실행하세요 (빌드와 같은 버전 — ./scripts/build.sh 가 쓰는 node)"
  [ -d "$ROOT/frontend/node_modules/@tiptap/markdown" ] \
    || fail "frontend 패키지가 설치되지 않았습니다 (frontend/node_modules/@tiptap/markdown 없음)" "./scripts/build.sh  (패키지를 설치하고 빌드한다)"
  [ -d "$ROOT/docs/manual/src" ] || fail "원본 폴더가 없습니다: $ROOT/docs/manual/src" "docs/manual/src/ 에 장(章)별 .md 를 두세요"
  [ -d "$ROOT/docs/manual/src-en" ] || fail "영어판 원본 폴더가 없습니다: $ROOT/docs/manual/src-en" "docs/manual/src-en/ 에 장(章)별 .md 를 두세요 (한글판 src/ 와 같은 순서)"
  rm -rf "$OUT"
  # 변환기가 frontend 의 패키지를 찾도록 frontend 에서 실행한다. 언어마다 한 번씩
  local lang
  for lang in ko en; do
    (cd "$ROOT/frontend" && node scripts/manual-build.mjs "$ROOT/docs/manual" "$OUT" "$lang") \
      || fail "$lang 판을 만들지 못했습니다 (위 [manual] 오류 참고)" "위 대안대로 고친 뒤 다시: ./scripts/manual.sh build"
  done
  echo "[manual] 끝 — 위키에 넣기: 관리 ▾ → 데이터 관리 → 가져오기 → '$OUT/위키 사용자 매뉴얼 (가져오기용).zip' (영어판 '$OUT/Wiki User Manual (for import).zip') → 새 스페이스"
}

case "${1:-}" in
  build) cmd_build ;;
  help|-h|--help) usage ;;
  "") usage; exit 1 ;;
  *) echo "[manual] 오류: 알 수 없는 명령: $1" >&2; usage; exit 1 ;;
esac
