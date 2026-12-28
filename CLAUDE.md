# 프로젝트 지침

## 1. 테스트 범위

| 언제 | 무엇을 돌린다 |
|---|---|
| 문구 · 화면 표시만 고쳤을 때 | 돌리지 않는다. 프론트는 고친 파일만 `tsc --noEmit` · `eslint` |
| 코드를 고쳤을 때 | **고친 부분의 테스트 파일만** (예: `pytest tests/test_users.py`) |
| 전체 테스트 | **사용자가 요청할 때만.** 기능 구현이 끝난 시점에 필요하면 먼저 묻는다 |

- 이유: 전체 백엔드 테스트는 WSL `/mnt/c` 에서 약 5분 걸린다. 문구 수정에도 전체를 돌려 작업이 수십 분씩 늘어졌다 (2026-11-20).
- 백엔드 테스트는 `backend/.venv-test` 로 돌린다. 운영용 `backend/.venv` 에 pytest 를 넣으면 `build.sh` 의 라이선스 목록 검사(`frontend/scripts/oss-info.mjs`)가 실패한다.

## 2. OS 별 동작

- **기본은 OS 와 상관없이 같은 동작이다.** OS 를 보고 분기하는 코드를 만들지 않는다.
- OS 마다 달라야 하는 특별한 경우에만 분기하고, 그때는 **Windows · macOS · Linux 를 모두** 다룬다. 한 OS 만 대응하고 끝내지 않는다.
  - 다룰 수 없는 OS 가 있으면 그 이유와 그 OS 에서의 결과를 코드 주석에 적는다.
- 예) 감사 로그 OS 판별 (User-Agent + `Sec-CH-UA-Platform-Version`, `backend/app/audit_api.py` `describe_ua`): Windows 10/11 구분만 하지 않고 macOS · Linux 값도 같은 규칙으로 처리한다 (2026-11-20 요청자 지시).

## 3. Windows 에서의 개발 프로세스

Windows · WSL 에서 띄우기 · 검사 · 빌드하는 절차(§3-1 순서 · §3-3 WSL 호출 방법)는 스킬 `.claude/skills/windows-wsl-dev/SKILL.md` 에 있다. 아래 §3-2 는 OS 와 상관없이 지킨다.

### 3-2. 패키지를 다시 설치하지 않는다

- `build.sh` 는 이미 설치된 파이썬 · npm 패키지를 건너뛴다 (`.deps-stamp` · 설치 완료 흔적, `docs/design/08. 실행.md` §1).
- `npm ci` · `pip install` · `WIKI_FORCE_INSTALL=1` 은 **사용자에게 먼저 묻는다.** 목록 파일(`requirements*.txt` · `package-lock.json`)을 바꿨을 때만 필요하다.
- 설치 명령을 **도중에 끊지 않는다.** `npm ci` 는 `node_modules` 를 먼저 지운다 — 끊으면 패키지가 깨져 화면이 500 을 낸다 (2026-11-21 실제 발생, frontend 재설치 199초).

## 4. 변경 기록 (CHANGELOG)

- 코드 · 설정 · 문서를 바꿔 커밋할 때 **같은 커밋에** `CHANGELOG.md` 를 고치고 GitHub(`origin`, 계정 ArronJo)에 push 한다 (2026-12-16 요청자 지시).
- 맨 위 날짜 절(`## YYYY-MM-DD`, 없으면 만든다) 아래 `### 추가 · 변경 · 수정 · 보안 · 삭제` 중 맞는 곳에 한 줄. 쓰는 사람에게 보이는 변화를 적는다 — 파일 이름은 찾아갈 때만.
- CHANGELOG 만 고치는 커밋은 따로 기록하지 않는다.

## 5. 지침 파일(CLAUDE.md · 스킬 · 메모리)은 평서문으로 쓴다

- 규칙은 평서문으로 적고 이유를 옆에 붙인다. "(필수)" · "절대" · "무조건" · "반드시" 같은 강조 표지는 붙이지 않는다.
- 강조는 실제로 덜 지켜진 규칙 하나에만, 그 사례와 함께 쓴다.
- 이유: 모든 규칙에 강조가 붙으면 표지가 정보를 주지 않고, 모델이 규칙을 과하게 적용한다 (2026-12-27 prompt-audit).
