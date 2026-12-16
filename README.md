# 위키 게시판 (wiki-bulletin-board)

## 1. 소개

컨플루언스를 단순화한 자체 호스팅 위키 게시판. [Claude Code](https://claude.com/claude-code) 로 만들었다 ([§12](#12-만든-방법)).

![위키 소개 영상](docs/manual/video/intro.webp)

```mermaid
flowchart LR
    B[브라우저] -->|HTTPS| N[nginx]
    N -->|화면 · API| F["Next.js<br/>frontend/"]
    N -->|/collab 공동 편집| C["동기화 서버<br/>collab/ · Hocuspocus"]
    F -->|API| A["FastAPI<br/>backend/"]
    C -->|초안 저장| A
    A --> D[("SQLite<br/>db/wiki.sqlite3")]
    A --> U[("이미지<br/>uploads/")]
```

저장소는 SQLite 파일 하나와 이미지 디스크 저장뿐이다 (외부 DB 서버 불필요).

| 특징 | 내용 | 자세히 |
|---|---|---|
| 컴플라이언스 | 비밀번호 규칙 · 실패 잠금 · 자동 로그아웃 · 장기 미사용 잠금 · 위변조 검출 감사 로그 · IP 차단 · 망분리(실행 중 외부 요청 없음) · KCMVP 교체 경계 · SBOM | [docs/08](docs/08.%20컴플라이언스.md) |
| 유출 대비 | 비밀번호 · 세션 · 비밀값 · 감사 키를 DB 와 다른 곳에 둬, DB 나 백업이 새어도 비밀번호를 대입할 수 없다. 유출 종류별 대응 절차 | [docs/07](docs/07.%20보안과%20유출%20대비.md) |

> 특정 법령 · 인증 준수를 보증하지 않는다. 도입하는 기관이 자체 규정과 대조해야 한다.

## 2. 주요 기능

- **스페이스** — 공개 · 개인(나만의 스페이스) · 별표 · zip 내보내기/가져오기
- **페이지** — 트리 · 리치 에디터 · 동시 편집 · 버전 이력 · 댓글 · 검색 · 내보내기(HTML · Word · PDF · Markdown) · 휴지통
- **관리** — 사용자 관리 · 감사 로그 · 데이터 관리 · 시스템 설정(IP 차단 등)

메뉴 구조(IA): [docs/01](docs/01.%20정보%20구조.md) · 기능 전체: [docs/02](docs/02.%20기능.md) · 역할과 권한: [docs/03](docs/03.%20역할과%20권한.md)

## 3. 문서

| 문서 | 대상 | 위치 |
|---|---|---|
| README 보충 (설치 · 실행 · 운영 · 보안 · 문제 해결) | 모두 | [docs/00. 목차.md](docs/00.%20목차.md) |
| 설계 (요구사항 · 아키텍처 · API · 화면 정의) | 개발자 | [docs/design/00. 목차.md](docs/design/00.%20목차.md) |
| 사용자 매뉴얼 | 사용자 | [docs/manual/00. 목차.md](docs/manual/00.%20목차.md) |
| 스크립트별 설명 | 운영자 | [scripts/docs/00. 목차.md](scripts/docs/00.%20목차.md) |

## 4. 요구 사항

| 항목 | 요구 |
|---|---|
| OS | Linux · macOS · Windows (네이티브 또는 [WSL](https://learn.microsoft.com/windows/wsl/)) |
| [Python](https://www.python.org/) | 3.12 이상 |
| [Node.js](https://nodejs.org/) | 20.9 이상 |
| DB | [SQLite](https://www.sqlite.org/) 3.34 이상 — 파이썬 내장, 별도 설치 없음 |
| [nginx](https://nginx.org/) | PATH 또는 `WIKI_NGINX` |

전체 조건 · Windows 주의점(경로 길이 등): [docs/04 §1](docs/04.%20설치와%20빌드.md#1-요구-사항)

## 5. 소스 가져오기

```bash
git clone https://github.com/<계정>/wiki-bulletin-board.git
cd wiki-bulletin-board
```

## 6. 빌드

```bash
./scripts/build.sh          # Linux · macOS · WSL
```

```bat
scripts\build.bat           :: Windows 네이티브 (cmd)
```

기대 결과: 마지막 줄 `build ok: …/frontend/.next/standalone/server.js`

하는 일 · 다시 빌드 · API 포트 변경: [docs/04 §3](docs/04.%20설치와%20빌드.md#3-빌드)

## 7. 키

서버가 쓰는 키는 모두 **키 폴더** 한 곳에 고정 이름으로 둔다.

> [!IMPORTANT]
> **키 폴더를 정하지 않으면 서버가 첫 기동 때 기본 폴더 `~/.config/wiki-bulletin-board/` (실행 계정의 홈 폴더)에 키를 자동으로 만든다.**
> 서버에 맞는 곳에 두려면 **첫 기동 전에** `conf/keys.env` 의 `WIKI_KEY_DIR` 를 정한다 (7-1). 나중에 바꾸면 키 파일을 직접 옮겨야 한다.

### 7-1. 키 폴더 정하기

기본은 `~/.config/wiki-bulletin-board/` (실행하는 계정의 홈 폴더). 서버에 맞는 곳으로 바꾸려면:

```bash
cp conf/keys.env.example conf/keys.env     # 열어서 WIKI_KEY_DIR=/srv/wiki-keys 처럼 적는다 (Windows 예: D:/wiki-keys)
```

소스 · 데이터 · 백업 폴더 안은 안 된다 — DB 와 함께 새어 나가지 않게.

### 7-2. 키 만들기 (선택)

건너뛰어도 된다 — 서버가 첫 기동 때 키 폴더에 없는 키를 모두 만든다. 서버를 띄우기 전에 키를 미리 만들어 두려면:

```bash
./scripts/keys.sh create all               # Windows: scripts\keys.bat create all
```

`scripts/keys/` 에 아래 파일이 생긴다 (저장소에는 올라가지 않는다). **7-1 의 키 폴더로 옮긴 뒤** `scripts/keys/` 는 지운다.

| 파일 | 역할 | 잃으면 |
|---|---|---|
| `audit-hmac.key` | 감사 로그에 기록마다 HMAC 서명을 이어 붙여, 고치거나 지우면 드러나게 한다 | 되살릴 수 없다 |
| `password-pepper.keys` | 비밀번호 해시에 섞는 서버 비밀값 — DB 가 새어도 비밀번호를 대입해 볼 수 없다 | 아무도 로그인하지 못한다 |
| `secret-store.key` | DB 에 넣는 비밀값(지도 API 키 등)을 AES-256-GCM 으로 암호화한다 | 그 값을 열 수 없다 |
| `collab.key` | FastAPI 와 동기화 서버(공동 편집)가 서로를 확인하는 내부 비밀값 | 다시 만든다 |
| `tls.crt` · `tls.key` | HTTPS 인증서와 개인키 — RSA-2048 (자체 서명, §8) | 다시 만든다 |
| `tls-mldsa.crt` · `tls-mldsa.key` | HTTPS 인증서와 개인키 — 양자내성 ML-DSA-65 (자체 서명, §8) | 다시 만든다 |

키를 미리 만들지 않으면 서버가 첫 기동 때 키 폴더에 스스로 만든다.

### 7-3. 키 보관

잃으면 안 되는 위의 3개는 DB 백업에 들어가지 않는다. 키 폴더에 넣은 뒤 백업 파일 하나로 서버 밖(USB 등)에 보관한다.

```bash
./scripts/keys.sh export /Volumes/USB/wiki-keys.json      # 백업 암호를 두 번 묻는다. 다른 PC 에서는 keys.sh import
```

자세히: [scripts/docs/06. keys.html](scripts/docs/06.%20keys.html)

## 8. TLS (HTTPS 인증서)

브라우저는 nginx 와 HTTPS 로만 통신한다. 인증서는 키 폴더의 `tls-mldsa.crt` · `tls-mldsa.key`(양자내성 ML-DSA-65)다 — 기본 모드는 이것만 걸어, ML-DSA 를 지원하는 최신 브라우저만 접속할 수 있다. `both` 모드는 `tls.crt` · `tls.key`(RSA-2048)도 함께 걸고 브라우저가 지원하는 쪽을 준다.

| 경우 | 할 일 |
|---|---|
| 자체 서명 (기본) | 할 일 없음 — 없으면 첫 기동 때 만든다. 브라우저에 인증서 경고가 뜬다 |
| 다른 PC 에서 접속 | 인증서에 서버 이름 · 주소를 넣는다: `tls.crt` · `tls.key` · `tls-mldsa.crt` · `tls-mldsa.key` 를 지우고 `WIKI_TLS_NAMES=wiki.example,10.0.0.5` 로 기동 (새로 만들 때만 반영) |
| 기관 인증서 | `tls.crt` 에 서버 인증서 + 중간 인증서를 이어 붙인 파일, `tls.key` 에 개인키를 넣고 `WIKI_TLS_CERT_MODE=rsa` 로 다시 시작 (양자내성 자체 서명 인증서를 걸지 않는다) — [nginx: 인증서 체인](https://nginx.org/en/docs/http/configuring_https_servers.html#chains) |
| 인증서 모드 | `WIKI_TLS_CERT_MODE` — `mldsa`(기본, ML-DSA 만 — 지원하지 않는 브라우저는 접속 실패. `ML-DSA` 로 적어도 된다) · `both`(RSA + ML-DSA) · `rsa`(RSA 만) |
| HTTPS 끄기 | `WIKI_TLS=0` — 시험 전용 (로그인 쿠키가 평문으로 다닌다) |

## 9. 실행

```bash
./scripts/board-ctl.sh start     # 백그라운드 기동 (Windows: scripts\board-ctl.bat start)
./scripts/board-ctl.sh status    # 상태
./scripts/board-ctl.sh stop      # 정지
```

1. 브라우저로 `https://127.0.0.1:3300/` 을 연다 (자체 서명이면 인증서 경고는 넘긴다).
2. 콘솔에 찍힌 **최초 등록 토큰**으로 소유자 계정을 만든다.
3. 7-2 를 건너뛰어 서버가 키를 만들었으면 지금 7-3 으로 보관한다.

| 인스턴스 | 주소 (기본값) |
|---|---|
| 웹서버 — [nginx](https://nginx.org/) | `https://127.0.0.1:3300` (브라우저는 이 주소만 연다) |
| FE — [Next.js](https://nextjs.org/) | `127.0.0.1:3310` |
| BE — [FastAPI](https://fastapi.tiangolo.com/) | `127.0.0.1:8300` |
| 동기화 서버 — [Hocuspocus](https://tiptap.dev/docs/hocuspocus/getting-started/overview) | `127.0.0.1:8310` |

명령 전체 · 요청 경로: [docs/05](docs/05.%20실행.md) · 최초 설정 · 백업 · 키 보관: [docs/06](docs/06.%20운영.md) · 오류: [docs/10](docs/10.%20문제%20해결.md)

## 10. SBOM · 오픈소스 목록

빌드할 때 FE · BE 의 오픈소스 라이선스 목록 · SBOM(CycloneDX) · CBOM 을 `frontend/public/oss/` 에 함께 만든다. 실행 중 `도움말` 에서 볼 수 있다 — [docs/09](docs/09.%20SBOM과%20오픈소스.md)

## 11. 라이선스

```text
Copyright (C) 2026 Aaron Jo (mcharima5@gmail.com)

Licensed under the MIT License (the "License").
You may obtain a copy of the License in the LICENSE file of this repository,
or at

      https://opensource.org/license/mit

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
```

전문: [LICENSE](LICENSE)

## 12. 만든 방법

이 프로젝트는 [Claude Code](https://claude.com/claude-code)(Anthropic 의 AI 코딩 도구)로 만들었다. 요구사항 · 설계 결정 · 검토는 사람이 하고, 코드 · 시험 · 문서 작성은 Claude Code 가 했다.

| 저장소에 남은 것 | 뜻 |
|---|---|
| `CLAUDE.md` | Claude Code 가 이 저장소에서 따르는 작업 지침 |
| `.claude/skills/` | 시험 서버로 검증하기 · Windows(WSL) 개발 절차 |
| 커밋의 `Co-Authored-By: Claude …` 줄 | 그 커밋을 Claude Code 와 함께 만들었다는 표시 |
