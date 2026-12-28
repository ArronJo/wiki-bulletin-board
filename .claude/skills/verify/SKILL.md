---
name: verify
description: 위키를 운영 데이터와 따로 떼어 띄우고, 바꾼 기능을 실제 접속 경로(nginx · /collab · 화면)에서 확인하는 절차. 변경을 검증할 때 읽는다.
---

# 위키 변경 검증 — 운영과 분리해 띄우기

## 1. 시험용 서버 (운영 3300 과 따로)

```bash
S=<세션 scratchpad>; mkdir -p $S/e2e/data $S/e2e/keys
cat > $S/e2e/env.sh <<EOF
export WIKI_SERVER_FILE=$S/e2e/none.env WIKI_DATA_DIR=$S/e2e/data WIKI_KEY_DIR=$S/e2e/keys WIKI_TLS=0 WIKI_WEB_HOST=127.0.0.1 WIKI_WEB_PORT=3400 WIKI_NEXT_PORT=3410 WIKI_API_PORT=8400 WIKI_COLLAB_PORT=8410
EOF
source $S/e2e/env.sh && WIKI_DEV=1 ./scripts/board-ctl.sh start --no-tail
```

- **`WIKI_DEV=1` 로 띄운다.** 빌드본 Next.js 는 백엔드 주소가 빌드 때 8300 으로 고정돼, 시험 서버의 `/api` 가 **운영 FastAPI 로 간다**.
- 첫 설정 토큰: `grep -oE "[A-Z0-9]{4}(-[A-Z0-9]{4}){2,}" $S/e2e/data/run/console.log | tail -1` (화면에 찍지 말고 파일로).
- 계정 · 페이지 준비는 API 로: 비밀번호 봉투는 `backend/tests/pwenv.py` `seal()` 로 만든다. 쿠키 정책에 `secure_protocols=("https","wss","http")` 를 줘야 http 에서 쿠키가 붙는다.
- 사용자 API 는 `/api/admin/users`, 개인 스페이스는 `POST /api/projects/personal` (본문 `{}`).

## 2. 확인 경로

| 바꾼 곳 | 닿는 곳 |
|---|---|
| `collab/server.mjs` | `ws://localhost:3400/collab` — `frontend` 의 `@hocuspocus/provider` 로 쿠키 · Origin 을 붙여 접속 |
| nginx 템플릿 | `127.0.0.1:3400` 에 소켓으로 직접 요청 (머리글 · 연결 수) |
| 기동 스크립트 | `board-ctl.sh start` 를 실제로 — 포트 가로채기는 기동 1초 뒤 파이썬으로 8400 을 잡아 본다 |
| 화면 | Playwright 로 `http://localhost:3400` 로그인 후 조작 |

## 3. 틀리기 쉬운 것

- 이 PC 전용 모드(`pwa-local.sh`)는 위 env.sh 에서 `unset WIKI_TLS WIKI_WEB_HOST` 하고 띄운다. 데이터 경로가 길면 소켓은 `/tmp/wiki-sock.*` 에 생기고(`run/sock-dir`), stop 이 지운다.
- 끝나면 `source $S/e2e/env.sh && ./scripts/board-ctl.sh stop`, `.playwright-mcp` 의 yml · log 를 지운다.
