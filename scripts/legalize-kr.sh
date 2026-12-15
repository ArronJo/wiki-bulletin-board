#!/usr/bin/env bash
# 대한민국 법령 저장소(https://github.com/legalize-kr/legalize-kr)를 위키 스페이스로 넣는다. 설명: scripts/docs/07. legalize-kr.html
#
# - 순서: 이름 확인 → 저장소 받기(있으면 최신으로) → 위키 형식으로 변환 → DB 백업 → 새 스페이스로 넣기
# - 저장소는 데이터 폴더의 sources/legalize-kr 에 둔다 (다음 실행 때 바뀐 것만 받는다). 현재 내용만 받는다 (개정 이력 없음)
# - 넣는 일은 backend 의 `python -m app.cli import-space` 가 한다 — 화면 가져오기와 같은 검사 · 감사 로그
# - 같은 이름의 스페이스가 있으면 — 페이지가 없을 때(휴지통으로 비웠을 때)만 그 스페이스에 넣는다
# - load 는 옵션이 반드시 있어야 한다 — 전체 법령(약 5천 페이지)은 --all 로 분명히 골라야 넣는다 (2026-11-25 요청자 지시)
# - load --finance: 금융권 법령만 → '금융 법령 저장소' (scripts/lib/legalize-kr-finance.md §5-1 표 — 고쳐서 쓴다)
# - load --insurance: 보험업 법령 + 행정규칙 → '보험법 저장소' (scripts/lib/insurance-law.md). 행정규칙은 admrule-kr 의 금융위원회 폴더만 받는다
# - 서버는 떠 있어도 된다. 데이터 폴더를 바꿔 쓰면 서버를 띄울 때와 같은 WIKI_DATA_DIR 을 준다. 키 위치는 conf/keys.env 를 같이 읽는다
set -euo pipefail
umask 077   # 만드는 백업 · DB 사본을 이 계정만 읽게 (보안 점검 F39)

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="$ROOT/backend/.venv/bin/python"
REPO_URL="https://github.com/legalize-kr/legalize-kr.git"
SPACE_NAME="대한민국 법령 저장소"
ADM_REPO_URL="https://github.com/legalize-kr/admrule-kr.git"   # 행정규칙 (고시 · 세칙) — --insurance 일 때만
ADM_PATH="국무총리/금융위원회"                                  # 전체(약 840MB) 대신 이 폴더만 받는다 (sparse checkout)

usage() {
  cat <<EOF2
사용법: $(basename "$0") <명령>

  load <--all | --finance | --insurance>  저장소를 받아 스페이스로 넣는다 (옵션 필수)
         --all        전체 법령 (약 5천 페이지) → '대한민국 법령 저장소' (원본: ${REPO_URL%.git})
         --finance    금융권 법령만 → '금융 법령 저장소' (목록: scripts/lib/legalize-kr-finance.md §5-1)
         --insurance  보험업 법령 + 행정규칙(감독규정 · 세칙) → '보험법 저장소' (목록: scripts/lib/insurance-law.md)
  help   이 안내

넣는 사람은 최고 관리자다. 다른 관리자로 넣으려면 LEGALIZE_KR_AS=<아이디> 를 함께 준다.
EOF2
}

say() { echo "[legalize-kr] $*"; }
fail() {
  echo "[legalize-kr] 오류: $1" >&2
  [ -n "${2:-}" ] && echo "[legalize-kr] 대안: $2" >&2
  exit 1
}

cmd_load() {
  local only=() with_adm=0
  case "$1" in
    --all) ;;
    --finance) only=(--only "$ROOT/scripts/lib/legalize-kr-finance.md"); SPACE_NAME="금융 법령 저장소" ;;
    --insurance) only=(--only "$ROOT/scripts/lib/insurance-law.md"); SPACE_NAME="보험법 저장소"; with_adm=1 ;;
  esac
  if [ ${#only[@]} -gt 0 ]; then
    [ -f "${only[1]}" ] || fail "목록 파일이 없습니다: ${only[1]}" "목록 파일을 되살리세요 (scripts/lib/ 폴더)"
  fi
  command -v git >/dev/null || fail "git 이 없습니다" "xcode-select --install"
  command -v node >/dev/null || fail "node 가 없습니다" "위키를 빌드한 PC 에서 실행하세요 (./scripts/build.sh 가 node 를 씁니다)"
  [ -x "$PY" ] || fail "백엔드 실행 환경이 없습니다: $PY" "./scripts/build.sh"
  [ -d "$ROOT/frontend/node_modules/@tiptap/markdown" ] && [ -d "$ROOT/frontend/node_modules/js-yaml" ] \
    || fail "변환에 쓰는 패키지(@tiptap/markdown · js-yaml)가 없습니다" "./scripts/build.sh"

  local data src out as_opt=()
  data="$(cd "$ROOT/backend" && "$PY" -c 'from app.config import load_settings; print(load_settings().data_dir)')"
  src="$data/sources/legalize-kr"
  out="$data/sources/legalize-kr-export"
  case "$data" in *"/Mobile Documents/"*) fail "데이터 폴더가 iCloud 안에 있습니다: $data" "WIKI_DATA_DIR 을 iCloud 밖 폴더로 정하세요" ;; esac
  [ -n "${LEGALIZE_KR_AS:-}" ] && as_opt=(--as "$LEGALIZE_KR_AS")

  say "[1/5] 넣을 수 있는지 확인"
  (cd "$ROOT/backend" && "$PY" -m app.cli import-space "$out" --name "$SPACE_NAME" ${as_opt[@]+"${as_opt[@]}"} --check) || exit 1

  say "[2/5] 저장소 받기: $src"
  mkdir -p "$(dirname "$src")"
  if [ -d "$src/.git" ]; then
    # 저장소가 force-push 로 이력을 다시 쓸 수 있다고 안내한다 (README) — 받은 것으로 맞춘다. 이 폴더는 이 스크립트만 쓴다
    git -C "$src" fetch -q --depth 1 origin main \
      || fail "저장소를 받지 못했습니다 ($REPO_URL)" "인터넷 연결을 확인하거나, 받을 수 있는 PC 에서 $src 를 복사해 온 뒤 다시 실행하세요"
    git -C "$src" reset -q --hard FETCH_HEAD
  else
    rm -rf "$src.part"
    git clone -q --depth 1 --single-branch --branch main "$REPO_URL" "$src.part" \
      || fail "저장소를 받지 못했습니다 ($REPO_URL)" "인터넷 연결을 확인하거나, 받을 수 있는 PC 에서 git clone --depth 1 $REPO_URL 한 폴더를 $src 로 복사한 뒤 다시 실행하세요"
    mv "$src.part" "$src"
  fi
  say "      $(git -C "$src" log -1 --format='%h %ad' --date=short)"
  if [ "$with_adm" = 1 ]; then
    local adm="$data/sources/admrule-kr"
    say "      행정규칙 저장소 ($ADM_PATH 만): $adm"
    if [ -d "$adm/.git" ]; then
      git -C "$adm" fetch -q --depth 1 --filter=blob:none origin main \
        || fail "행정규칙 저장소를 받지 못했습니다 ($ADM_REPO_URL)" "인터넷 연결을 확인하거나, 받을 수 있는 PC 에서 $adm 를 복사해 온 뒤 다시 실행하세요"
      git -C "$adm" reset -q --hard FETCH_HEAD
    else
      rm -rf "$adm.part"
      git clone -q --depth 1 --filter=blob:none --sparse --branch main "$ADM_REPO_URL" "$adm.part" \
        && git -C "$adm.part" sparse-checkout set "$ADM_PATH" \
        || fail "행정규칙 저장소를 받지 못했습니다 ($ADM_REPO_URL)" "인터넷 연결을 확인하고 다시 실행하세요"
      mv "$adm.part" "$adm"
    fi
    say "      $(git -C "$adm" log -1 --format='%h %ad' --date=short)"
    only+=(--admrule "$adm")
  fi

  say "[3/5] 위키 형식으로 변환: $out"
  rm -rf "$out"
  (cd "$ROOT/frontend" && node scripts/legalize-kr-convert.mjs "$src" "$out" "$SPACE_NAME" ${only[@]+"${only[@]}"}) \
    || fail "변환하지 못했습니다" "위 오류의 파일을 확인하세요. 저장소를 다시 받으려면: rm -rf '$src' 후 다시 실행"

  say "[4/5] 넣기 전 DB 백업"
  (cd "$ROOT/backend" && "$PY" -m app.cli backup) \
    || fail "백업하지 못했습니다" "백업 폴더의 남은 공간을 확인한 뒤 다시 실행하세요"

  say "[5/5] 새 스페이스로 넣기"
  (cd "$ROOT/backend" && "$PY" -m app.cli import-space "$out" --name "$SPACE_NAME" ${as_opt[@]+"${as_opt[@]}"}) || exit 1
  rm -rf "$out"
  say "끝. 위키에서 '$SPACE_NAME' 스페이스를 여세요"
}

case "${1:-}" in
  load)
    case "${2:-}" in
      --all|--finance|--insurance) ;;
      "") echo "[legalize-kr] 오류: 무엇을 넣을지 옵션이 없습니다" >&2
          echo "[legalize-kr] 대안: $0 load --finance   (또는 --insurance · --all)" >&2
          usage >&2; exit 1 ;;
      *) echo "[legalize-kr] 오류: 알 수 없는 옵션: $2" >&2
         echo "[legalize-kr] 대안: $0 load --finance   (또는 --insurance · --all)" >&2
         usage >&2; exit 1 ;;
    esac
    [ $# -le 2 ] || { echo "인자가 너무 많습니다." >&2; usage >&2; exit 1; }
    cmd_load "$2" ;;
  help|-h|--help) usage ;;
  "") usage >&2; exit 1 ;;
  *) echo "알 수 없는 명령: $1" >&2; usage >&2; exit 1 ;;
esac
