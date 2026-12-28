---
name: windows-wsl-dev
description: Windows(C:\Dev) 에 소스를 두고 WSL Ubuntu-24.04 의 /mnt/c 에서 띄우기 · 검사 · 빌드하는 절차와 Git Bash 에서 wsl.exe 를 부르는 방법. Windows 나 WSL 에서 이 위키를 띄우거나 시험 · 빌드할 때 읽는다.
---

# Windows 에서의 개발 프로세스 (절 번호는 `CLAUDE.md` §3 을 잇는다)

소스는 Windows(`C:\Dev\...`)에 두고, 실행 · 검사 · 빌드는 **WSL Ubuntu-24.04 의 `/mnt/c/...`** 에서 한다 (2026-11-21 요청자 지시).

## 3-1. 순서

| 단계 | 할 일 | 실측 (2026-11-21, `/mnt/c`) |
|---|---|---|
| 1. 띄우기 | `./scripts/board-ctl.sh start dev` — Next.js 를 `next dev` 로 | 기동 약 30초 |
| 2. 고치기 · 확인 | 파일 저장 → 브라우저 새로고침. **빌드 · 재기동하지 않는다** | 반영 약 1초 |
| 3. 검사 | 고친 파일만 `tsc --noEmit` · `eslint`, 고친 부분의 테스트 파일만 (`CLAUDE.md` §1) | — |
| 4. 마무리 | 기능이 끝났을 때 한 번: `stop` → `./scripts/build.sh` → `start` | 빌드 108초 |

- 수정 한 건마다 `build.sh` + 재기동을 돌리지 않는다. 이유: 매번 전체 빌드(당시 `npm ci` 2회 포함)를 돌려 건마다 15분 넘게 걸렸다 (2026-11-21).
- `next dev` 가 `/mnt/c` 의 변경을 보는 것은 `next.config.ts` 의 `watchOptions.pollIntervalMs`(개발 모드만) 덕분이다. 없으면 Windows 쪽에서 고친 파일을 못 알아챈다.

## 3-3. WSL 호출 방법 (Claude Code 의 Git Bash 에서)

| 할 일 | 방법 | 이유 |
|---|---|---|
| WSL 에서 명령 실행 | 명령을 scratchpad 의 `.sh` 파일로 쓰고 `wsl.exe -d Ubuntu-24.04 -- bash /mnt/c/.../x.sh` | `wsl.exe` 명령줄의 `$변수` 는 미리 펼쳐져 사라진다 |
| 앞에 붙일 환경변수 | `WSL_UTF8=1 MSYS2_ARG_CONV_EXCL='*'` | 없으면 출력이 UTF-16 으로 깨지고, `/mnt/...` 경로가 변환돼 `ERROR_PATH_NOT_FOUND` |
| `tsc` · `eslint` · `npm` · `pytest` | WSL 에서 | `frontend/node_modules` 는 WSL(Linux)용이라 Windows 의 `npx` 로는 돌지 않는다 |
| 백그라운드 작업 멈추기 | Windows 쪽 작업을 멈춰도 WSL 안 프로세스는 남을 수 있다 — `ps` 로 확인 | — |
