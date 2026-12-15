#!/usr/bin/env bash
if [ -z "${BASH_VERSION:-}" ]; then
  if command -v bash >/dev/null 2>&1; then exec bash "$0" "$@"; fi
  echo "bash 가 필요하다." >&2
  exit 1
fi
set +o posix 2>/dev/null || true
# 설치 + 빌드. 인터넷이 되는 곳에서 실행한다.
#  - backend/.venv 를 파이썬 3.12 로 만들고 requirements.txt 를 설치
#  - frontend 를 standalone 으로 빌드하고 static · public 을 함께 넣는다
# 이미 설치돼 있으면 다시 설치하지 않는다 — 빌드는 코드만 다시 묶는다.
#   - 의존성 목록(requirements*.txt · package-lock.json) 해시를 설치 폴더 안 .deps-stamp 에 두고, 같으면 건너뛴다
#   - stamp 가 없어도 설치가 끝까지 된 흔적이 있으면(가상환경의 uvicorn · pip-licenses, node_modules/.package-lock.json — 설치 마지막에 생긴다) 그대로 인정하고 stamp 만 남긴다
#   - 다시 설치하는 때: 목록 파일이 바뀌었을 때 · 설치 폴더가 없거나 깨졌을 때 · WIKI_FORCE_INSTALL=1
# 설명: scripts/docs/03. build.html
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON="${WIKI_PYTHON:-python3.12}"
FORCE="${WIKI_FORCE_INSTALL:-0}"

# 파일들의 sha256 (Linux: sha256sum, macOS: shasum)
digest() {
  if command -v sha256sum >/dev/null 2>&1; then cat "$@" | sha256sum | cut -d' ' -f1
  else cat "$@" | shasum -a 256 | cut -d' ' -f1; fi
}
# 건너뛰면 0. stamp 가 같거나, stamp 가 없고 '설치 완료 흔적'(첫 인자 다음, 비우면 없음)이 있으면 stamp 를 남기고 건너뛴다
fresh() {
  local stamp="$1" done_mark="$2"; shift 2
  [ "$FORCE" = "1" ] && return 1
  if [ -f "$stamp" ]; then
    [ "$(digest "$@")" = "$(cat "$stamp")" ]
    return
  fi
  if [ -n "$done_mark" ] && [ -e "$done_mark" ]; then
    mark "$stamp" "$@"
    return 0
  fi
  return 1
}
mark() {
  local stamp="$1"; shift
  digest "$@" > "$stamp"
}

# 1) 백엔드 가상환경
if [ ! -x "$ROOT/backend/.venv/bin/python" ]; then
  "$PYTHON" -m venv "$ROOT/backend/.venv"
fi
if fresh "$ROOT/backend/.venv/.deps-stamp" "$ROOT/backend/.venv/bin/uvicorn" "$ROOT/backend/requirements.txt"; then
  echo "skip: backend/.venv (requirements.txt 그대로)"
else
  "$ROOT/backend/.venv/bin/python" -m pip install --quiet -r "$ROOT/backend/requirements.txt"
  mark "$ROOT/backend/.venv/.deps-stamp" "$ROOT/backend/requirements.txt"
fi

# 1-1) 빌드 도구 (라이선스 목록 · SBOM). 운영 가상환경과 나눈다 — 운영 쪽 목록에 도구가 섞이지 않게
if [ ! -x "$ROOT/backend/.venv-build/bin/python" ]; then
  "$PYTHON" -m venv "$ROOT/backend/.venv-build"
fi
if fresh "$ROOT/backend/.venv-build/.deps-stamp" "$ROOT/backend/.venv-build/bin/pip-licenses" "$ROOT/backend/requirements-build.txt"; then
  echo "skip: backend/.venv-build (requirements-build.txt 그대로)"
else
  "$ROOT/backend/.venv-build/bin/python" -m pip install --quiet -r "$ROOT/backend/requirements-build.txt"
  mark "$ROOT/backend/.venv-build/.deps-stamp" "$ROOT/backend/requirements-build.txt"
fi

# 2) 동기화 서버 패키지 (공동 편집, docs/design/03 §10). 프론트 빌드의 라이선스 목록이 이것도 읽는다
if fresh "$ROOT/collab/node_modules/.deps-stamp" "$ROOT/collab/node_modules/.package-lock.json" "$ROOT/collab/package-lock.json"; then
  echo "skip: collab/node_modules (package-lock.json 그대로)"
else
  (cd "$ROOT/collab" && npm ci --silent)
  mark "$ROOT/collab/node_modules/.deps-stamp" "$ROOT/collab/package-lock.json"
fi

# 3) 프론트 빌드
cd "$ROOT/frontend"
if fresh node_modules/.deps-stamp node_modules/.package-lock.json package-lock.json; then
  echo "skip: frontend/node_modules (package-lock.json 그대로)"
else
  npm ci --silent
  mark node_modules/.deps-stamp package-lock.json
fi
npm run build   # prebuild 가 scripts/oss-info.mjs 로 public/oss/ 를 새로 만든다
# standalone 은 static · public 을 자동으로 넣지 않는다 (Next.js output 문서)
if [ -d public ] && [ -n "$(ls -A public)" ]; then cp -r public .next/standalone/; fi
cp -r .next/static .next/standalone/.next/

echo "build ok: $ROOT/frontend/.next/standalone/server.js"
