# 위키 게시판 (wiki-bulletin-board)

[![License: MIT](https://img.shields.io/github/license/ArronJo/wiki-bulletin-board)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Node.js](https://img.shields.io/badge/node-20.9%2B-339933?logo=nodedotjs&logoColor=white)](https://nodejs.org/)
[![Last commit](https://img.shields.io/github/last-commit/ArronJo/wiki-bulletin-board)](https://github.com/ArronJo/wiki-bulletin-board/commits/main)
[![Stars](https://img.shields.io/github/stars/ArronJo/wiki-bulletin-board?style=flat)](https://github.com/ArronJo/wiki-bulletin-board/stargazers)

**한국어** | [English](README.en.md)

## 1. 소개

컨플루언스를 단순화한 자체 호스팅 위키 게시판. [Claude Code](https://claude.com/claude-code) 로 만들었다.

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

| 파일 | 알고리즘 | 역할 | 잃으면 |
|---|---|---|---|
| `audit-hmac.key` | HMAC-SHA256 (256비트 키) | 감사 로그에 기록마다 서명을 이어 붙여, 고치거나 지우면 드러나게 한다 | 되살릴 수 없다 |
| `password-pepper.keys` | HMAC-SHA256 → Argon2id | 비밀번호를 해시하기 전에 섞는 서버 비밀값 — DB 가 새어도 비밀번호를 대입해 볼 수 없다 | 아무도 로그인하지 못한다 |
| `secret-store.key` | AES-256-GCM | DB 에 넣는 비밀값(지도 API 키 등)을 암호화한다 | 그 값을 열 수 없다 |
| `collab.key` | HMAC-SHA256 | FastAPI 와 동기화 서버(공동 편집)가 내부 요청마다 서명한다. 기동마다 새로 만든다 | 다시 만든다 |
| `tls.crt` · `tls.key` | RSA-2048 · SHA-256 서명 | HTTPS 인증서와 개인키 (자체 서명, §8) | 다시 만든다 |
| `tls-mldsa-87.crt` · `tls-mldsa-87.key` | ML-DSA-87 (FIPS 204, 양자내성) | HTTPS 인증서와 개인키 (자체 서명, §8) | 다시 만든다 |

키를 미리 만들지 않으면 서버가 첫 기동 때 키 폴더에 스스로 만든다.

### 7-3. 키 보관

잃으면 안 되는 위의 3개는 DB 백업에 들어가지 않는다. 키 폴더에 넣은 뒤 백업 파일 하나로 서버 밖(USB 등)에 보관한다.

```bash
./scripts/keys.sh export /Volumes/USB/wiki-keys.json      # 백업 암호를 두 번 묻는다. 다른 PC 에서는 keys.sh import
```

자세히: [scripts/docs/06. keys.html](scripts/docs/06.%20keys.html)

## 8. TLS (HTTPS 인증서)

브라우저는 nginx 와 HTTPS 로만 통신한다. 인증서는 키 폴더의 `tls-mldsa-87.crt` · `tls-mldsa-87.key`(양자내성 ML-DSA-87)와 `tls.crt` · `tls.key`(RSA-2048)다 — 기본 모드(`both`)는 둘 다 걸고, 브라우저가 ML-DSA 를 지원하면 ML-DSA, 아니면 RSA 를 준다. 키 교환 · 암호 묶음은 §12 를 따른다 (`scripts/lib/nginx-tls.conf`). 로그인 비밀번호는 따로 ML-KEM-1024 봉투로 보낸다.

| 경우 | 할 일 |
|---|---|
| 자체 서명 (기본) | 할 일 없음 — 없으면 첫 기동 때 만든다. 브라우저에 인증서 경고가 뜬다 |
| 다른 PC 에서 접속 | 인증서에 서버 이름 · 주소를 넣는다: `tls.crt` · `tls.key` · `tls-mldsa-87.crt` · `tls-mldsa-87.key` 를 지우고 `WIKI_TLS_NAMES=wiki.example,10.0.0.5` 로 기동 (새로 만들 때만 반영) |
| 기관 인증서 | `tls.crt` 에 서버 인증서 + 중간 인증서를 이어 붙인 파일, `tls.key` 에 개인키를 넣고 `WIKI_TLS_CERT_MODE=rsa` 로 다시 시작 (양자내성 자체 서명 인증서를 걸지 않는다) — [nginx: 인증서 체인](https://nginx.org/en/docs/http/configuring_https_servers.html#chains) |
| 인증서 모드 | `WIKI_TLS_CERT_MODE` — `both`(기본, RSA + ML-DSA) · `mldsa`(ML-DSA 만 — 지원하지 않는 브라우저는 접속 실패. `ML-DSA` 로 적어도 된다) · `rsa`(RSA 만) |
| HTTPS 보안 수준 | `WIKI_TLS` — `5`(기본, 키 교환 ML-KEM-1024 를 먼저 고르고 지원하지 않는 브라우저는 수준 3 · 고전 방식으로 붙는다) · `3`(ML-KEM-768 을 먼저) · `0`(끔 — 시험 전용, 로그인 쿠키가 평문으로 다닌다). 이번 접속에서 실제로 쓴 수준은 로그인 화면에 나온다 |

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

## 12. 암호 알고리즘

양자 컴퓨터로도 풀기 어렵게 만든 NIST 표준 알고리즘(양자내성)과, 미국 NSA 가 국가안보 시스템에 쓰도록 정한 알고리즘 묶음(CNSA 2.0)을 쓴다. 전체 목록은 실행 중 `도움말` 의 CBOM(암호 자산 목록, §10)에 있다.

### 12-1. 쓰는 곳

| 쓰는 곳 | 알고리즘 | NIST 표준 | CNSA 2.0 |
|---|---|---|---|
| 로그인 · 가입 · 비밀번호 변경 봉투 (HTTPS 와 별도로 한 번 더 암호화) | ML-KEM-1024 → HKDF-SHA384 → AES-256-GCM | FIPS 203 · SP 800-56C · FIPS 197 · SP 800-38D | 맞음 |
| 서버 인증서 (양자내성) | ML-DSA-87 | FIPS 204 | 맞음 |
| HTTPS 암호 묶음 | TLS 1.3 `TLS_AES_256_GCM_SHA384` 만 · TLS 1.2 ECDHE + AES-256-GCM + SHA-384 만 | FIPS 197 · SP 800-38D | 맞음 |
| HTTPS 키 교환 | SecP384r1MLKEM1024 를 먼저 고른다 (`WIKI_TLS=5`, 기본) | FIPS 203 | 맞음 |
| 감사 로그 사슬 · 비밀번호 페퍼 · 내부 요청 서명 | HMAC-SHA384 | FIPS 198-1 · FIPS 180-4 | 맞음 |
| DB 비밀값 · 업로드 파일 암호화 | AES-256-GCM (파일 키는 HKDF-SHA384 로 뽑는다) | FIPS 197 · SP 800-38D · SP 800-56C | 맞음 |

CNSA 2.0 이 정한 알고리즘은 ML-KEM-1024 · ML-DSA-87 · AES-256 · SHA-384(또는 SHA-512)다. 매개변수 단계는 NIST 보안 수준 5(가장 높음)다.

### 12-2. CNSA 2.0 과 다른 곳

아래는 CNSA 2.0 알고리즘이 아니다. 그래서 이 위키 전체를 "CNSA 2.0 준수" 라고 할 수는 없다.

| 무엇 | 왜 남겼나 |
|---|---|
| HTTPS 키 교환을 X25519MLKEM768(보안 수준 3) · X25519 · P-384 로도 받는다 | SecP384r1MLKEM1024 를 지원하지 않는 브라우저가 있다. Chrome 159 는 이것만 받게 한 서버에 접속하지 못했다 (측정 2026-12-17). 실제로 붙은 수준은 로그인 화면의 'HTTPS 보안 수준' 에 나온다 |
| RSA-2048 인증서를 함께 건다 (기본 `both`) | ML-DSA 를 지원하지 않는 브라우저용이다. `WIKI_TLS_CERT_MODE=mldsa` 면 걸지 않는다 (§8). RSA 인증서로 접속하면 로그인 화면이 경고한다. NIST IR 8547 §4.1.1 은 RSA 를 포함한 양자 취약 서명을 키 크기와 상관없이 2030년 뒤 비권장, 2035년 뒤 금지로 정했다 ("deprecate all quantum-vulnerable digital signature algorithms after 2030 and disallow their use … after 2035"). RSA-3072 로 올려도 이 시점은 같다 |
| 비밀번호 해시는 Argon2id 다 | NIST · CNSA 표준이 아니다. 페퍼(HMAC-SHA384)를 섞은 뒤 Argon2id 로 해시한다. NIST 승인 PBKDF2 는 메모리를 쓰지 않아 GPU 대입 공격에 더 약해 바꾸지 않는다 (2026-12-17 결정) |
| 파일 무결성 · 세션 식별 등에 SHA-256 을 쓴다 | 비밀 키 없이 쓰는 확인용 해시다. CNSA 2.0 은 SHA-384 이상을 요구한다. 원상 기준 보안 수준 5 (NIST IR 8547 Table 8) 라 바꾸지 않는다 (2026-12-17 결정) |
| 키 백업 파일의 키 유도는 scrypt 다 | NIST · CNSA 표준이 아니다. 비밀번호 해시와 같은 까닭으로 PBKDF2 로 바꾸지 않는다 (2026-12-17 결정) |
| 2026-12-17 전에 만든 값은 SHA-256 방식으로 확인한다 | 옛 비밀번호 해시는 로그인할 때, 감사 로그 · 업로드 파일은 기동할 때 새 방식으로 바꾼다. 유출 안내 조회 해시는 식별값을 저장하지 않아 바꿀 수 없다 |

### 12-3. 출처

| 출처 | 확인한 내용 |
|---|---|
| [NIST FIPS 203](https://csrc.nist.gov/pubs/fips/203/final) | ML-KEM — "ML-KEM-512, ML-KEM-768, and ML-KEM-1024" (뒤로 갈수록 강하다) |
| [NIST FIPS 204](https://csrc.nist.gov/pubs/fips/204/final) | ML-DSA 표준 |
| [RFC 9881](https://www.rfc-editor.org/rfc/rfc9881.html) §3 · Table 2 | ML-DSA 세 단계가 NIST 보안 수준 2 · 3 · 5 |
| [NIST FIPS 197](https://csrc.nist.gov/pubs/fips/197/final) · [SP 800-38D](https://csrc.nist.gov/pubs/sp/800/38/d/final) | AES · GCM |
| [NIST FIPS 180-4](https://csrc.nist.gov/pubs/fips/180-4/upd1/final) · [FIPS 198-1](https://csrc.nist.gov/pubs/fips/198-1/final) · [SP 800-56C Rev. 2](https://csrc.nist.gov/pubs/sp/800/56/c/r2/final) | SHA-384 · HMAC · HKDF |
| [NIST IR 8547](https://csrc.nist.gov/pubs/ir/8547/final) | 양자내성 전환 지침 — CBOM 의 보안 수준 판정 근거. RSA 시점은 [정식판 PDF](https://nvlpubs.nist.gov/nistpubs/ir/2026/NIST.IR.8547.pdf) 15쪽 §4.1.1 · Table 2 (2026-12-17 원문 대조) |
| [CNSA 2.0 TLS 1.3 프로필 (IETF 초안 -06)](https://www.ietf.org/archive/id/draft-becker-cnsa2-tls-profile-06.html) §3 · §7 · §8 | "ML-DSA-87 ... for signing, and ML-KEM-1024 ... for key establishment", `TLS_AES_256_GCM_SHA384` 만, HKDF 는 SHA-384 |
| [CNSA 2.0 인증서 프로필 (IETF 초안 -05)](https://www.ietf.org/archive/id/draft-jenkins-cnsa2-pkix-profile-05.txt) §3 · §4 | "SHA-384 (preferred, or alternatively SHA-512), AES-256", 그 밖의 해시는 SHA-384 · SHA-512 만 |
| NSA 권고 PP-26-4956 (2026-12) Table I — [원래 주소](https://media.defense.gov/2026/Dec/01/2004039413/-1/-1/0/CSA_Immediate_Actions_Push_Toward_PQC.PDF) · [아카이브 사본](https://web.archive.org/web/20261205150110/https://media.defense.gov/2026/Dec/01/2004039413/-1/-1/0/CSA_Immediate_Actions_Push_Toward_PQC.PDF) | "ML-KEM-1024 for all classification levels" · "ML-DSA-87 for all classification levels" · AES "Use 256-bit keys" · "Use SHA-384 or SHA-512". 대상: "approved for national security systems (NSS)" |
| NSA CNSA 2.0 FAQ — [원래 주소](https://media.defense.gov/2022/Sep/07/2003071836/-1/-1/0/CSI_CNSA_2.0_FAQ_.PDF) · [아카이브 사본](https://web.archive.org/web/20261207181739/https://media.defense.gov/2022/Sep/07/2003071836/-1/-1/0/CSI_CNSA_2.0_FAQ_.PDF) | 같은 알고리즘 표 |

NSA 원래 주소는 자동 접속(curl · 헤드리스 브라우저)을 막는다(403). 아카이브 사본을 받아 문구를 대조했고, 사람이 브라우저로 받은 원래 파일과 SHA-256 이 같다 — 권고 `5a77407358a0…`, FAQ `bc430341c4ae…` (2026-12-17). 다시 확인: `curl -sL <아카이브 사본> | shasum -a 256`
