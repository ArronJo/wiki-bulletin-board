# Wiki Bulletin Board (wiki-bulletin-board)

[![License: MIT](https://img.shields.io/github/license/ArronJo/wiki-bulletin-board)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Node.js](https://img.shields.io/badge/node-20.9%2B-339933?logo=nodedotjs&logoColor=white)](https://nodejs.org/)
[![Last commit](https://img.shields.io/github/last-commit/ArronJo/wiki-bulletin-board)](https://github.com/ArronJo/wiki-bulletin-board/commits/main)
[![Stars](https://img.shields.io/github/stars/ArronJo/wiki-bulletin-board?style=flat)](https://github.com/ArronJo/wiki-bulletin-board/stargazers)

[한국어](README.md) | **English**

> The documents linked from this README (`docs/`, `scripts/docs/`) are written in Korean.

## 1. Introduction

A self-hosted wiki bulletin board — a simplified take on Confluence. Built with [Claude Code](https://claude.com/claude-code).

![Wiki intro video](docs/manual/video/intro.webp)

```mermaid
flowchart LR
    B[Browser] -->|HTTPS| N[nginx]
    N -->|UI · API| F["Next.js<br/>frontend/"]
    N -->|/collab co-editing| C["Sync server<br/>collab/ · Hocuspocus"]
    F -->|API| A["FastAPI<br/>backend/"]
    C -->|save drafts| A
    A --> D[("SQLite<br/>db/wiki.sqlite3")]
    A --> U[("Images<br/>uploads/")]
```

Storage is a single SQLite file plus images on disk (no external DB server needed).

| Feature | Details | More |
|---|---|---|
| Compliance | Password rules · lockout on failures · auto logout · lock after long inactivity · tamper-evident audit log · IP blocking · air-gap ready (no outbound requests at runtime) · KCMVP replacement boundary · SBOM | [docs/08](docs/08.%20컴플라이언스.md) |
| Breach readiness | Passwords, sessions, secrets and the audit key are kept apart from the DB, so a leaked DB or backup cannot be used to brute-force passwords. Response procedures per leak type | [docs/07](docs/07.%20보안과%20유출%20대비.md) |

> No compliance with any specific law or certification is guaranteed. Adopting organizations must check it against their own regulations.

## 2. Main features

- **Spaces** — public · personal (My Space) · starred · zip export/import
- **Pages** — tree · rich editor · real-time co-editing · version history · comments · search · export (HTML · Word · PDF · Markdown) · trash
- **Admin** — user management · audit log · data management · system settings (IP blocking, etc.)

Menu structure (IA): [docs/01](docs/01.%20정보%20구조.md) · All features: [docs/02](docs/02.%20기능.md) · Roles and permissions: [docs/03](docs/03.%20역할과%20권한.md)

## 3. Documents

| Document | Audience | Location |
|---|---|---|
| README supplement (install · run · operate · security · troubleshooting) | Everyone | [docs/00. 목차.md](docs/00.%20목차.md) |
| Design (requirements · architecture · API · screen specs) | Developers | [docs/design/00. 목차.md](docs/design/00.%20목차.md) |
| User manual | Users | [docs/manual/00. 목차.md](docs/manual/00.%20목차.md) |
| Per-script notes | Operators | [scripts/docs/00. 목차.md](scripts/docs/00.%20목차.md) |

## 4. Requirements

| Item | Requirement |
|---|---|
| OS | Linux · macOS · Windows (native or [WSL](https://learn.microsoft.com/windows/wsl/)) |
| [Python](https://www.python.org/) | 3.12 or later |
| [Node.js](https://nodejs.org/) | 20.9 or later |
| DB | [SQLite](https://www.sqlite.org/) 3.34 or later — bundled with Python, no separate install |
| [nginx](https://nginx.org/) | On PATH or set `WIKI_NGINX` |

Full conditions · Windows caveats (path length, etc.): [docs/04 §1](docs/04.%20설치와%20빌드.md#1-요구-사항)

## 5. Get the source

```bash
git clone https://github.com/<account>/wiki-bulletin-board.git
cd wiki-bulletin-board
```

## 6. Build

```bash
./scripts/build.sh          # Linux · macOS · WSL
```

```bat
scripts\build.bat           :: Windows native (cmd)
```

Expected result: last line `build ok: …/frontend/.next/standalone/server.js`

What it does · rebuilding · changing the API port: [docs/04 §3](docs/04.%20설치와%20빌드.md#3-빌드)

## 7. Keys

All keys used by the server live in a single **key folder** under fixed names.

> [!IMPORTANT]
> **If you don't set a key folder, the server creates the keys on first start in the default folder `~/.config/wiki-bulletin-board/` (the running account's home folder).**
> To put them somewhere suitable for your server, set `WIKI_KEY_DIR` in `conf/keys.env` **before the first start** (7-1). If you change it later, you must move the key files yourself.

### 7-1. Choose the key folder

Default is `~/.config/wiki-bulletin-board/` (the running account's home folder). To change it:

```bash
cp conf/keys.env.example conf/keys.env     # open it and set e.g. WIKI_KEY_DIR=/srv/wiki-keys (Windows example: D:/wiki-keys)
```

It must not be inside the source, data or backup folders — so the keys don't leak together with the DB.

### 7-2. Create keys (optional)

You can skip this — the server creates any missing keys in the key folder on first start. To create them before starting the server:

```bash
./scripts/keys.sh create all               # Windows: scripts\keys.bat create all
```

The files below are created in `scripts/keys/` (they are not committed to the repository). **Move them to the key folder from 7-1**, then delete `scripts/keys/`.

| File | Algorithm | Role | If lost |
|---|---|---|---|
| `audit-hmac.key` | HMAC-SHA256 (256-bit key) | Chains a signature onto every audit log record so edits or deletions are exposed | Cannot be recovered |
| `password-pepper.keys` | HMAC-SHA256 → Argon2id | Server secret mixed in before password hashing — a leaked DB cannot be used to guess passwords | Nobody can log in |
| `secret-store.key` | AES-256-GCM | Encrypts secrets stored in the DB (map API keys, etc.) | Those values cannot be opened |
| `collab.key` | HMAC-SHA256 | FastAPI and the sync server (co-editing) sign each internal request. Regenerated on every start | Regenerated |
| `tls.crt` · `tls.key` | RSA-2048 · SHA-256 signature | HTTPS certificate and private key (self-signed, §8) | Regenerated |
| `tls-mldsa-87.crt` · `tls-mldsa-87.key` | ML-DSA-87 (FIPS 204, post-quantum) | HTTPS certificate and private key (self-signed, §8) | Regenerated |

If you don't create the keys in advance, the server creates them in the key folder on first start.

### 7-3. Keep the keys safe

The three keys above that must not be lost are not included in DB backups. After placing them in the key folder, store them outside the server (USB, etc.) as a single backup file.

```bash
./scripts/keys.sh export /Volumes/USB/wiki-keys.json      # asks for a backup password twice. On another PC use keys.sh import
```

Details: [scripts/docs/06. keys.html](scripts/docs/06.%20keys.html)

## 8. TLS (HTTPS certificates)

The browser talks to nginx over HTTPS only. The certificates are `tls-mldsa-87.crt` · `tls-mldsa-87.key` (post-quantum ML-DSA-87) and `tls.crt` · `tls.key` (RSA-2048) in the key folder — the default mode (`both`) serves both: ML-DSA if the browser supports it, otherwise RSA. Key exchange and cipher suites follow §12 (`scripts/lib/nginx-tls.conf`). Login passwords are additionally sent in an ML-KEM-1024 envelope.

| Case | What to do |
|---|---|
| Self-signed (default) | Nothing — created on first start if missing. The browser shows a certificate warning |
| Access from other PCs | Put the server name/address in the certificate: delete `tls.crt` · `tls.key` · `tls-mldsa-87.crt` · `tls-mldsa-87.key` and start with `WIKI_TLS_NAMES=wiki.example,10.0.0.5` (applied only when regenerated) |
| Organization certificate | Put the server certificate + intermediate certificates concatenated in `tls.crt`, the private key in `tls.key`, and restart with `WIKI_TLS_CERT_MODE=rsa` (the self-signed post-quantum certificate is not served) — [nginx: certificate chains](https://nginx.org/en/docs/http/configuring_https_servers.html#chains) |
| Certificate mode | `WIKI_TLS_CERT_MODE` — `both` (default, RSA + ML-DSA) · `mldsa` (ML-DSA only — browsers without support fail to connect. `ML-DSA` also accepted) · `rsa` (RSA only) |
| HTTPS security level | `WIKI_TLS` — `5` (default; prefers ML-KEM-1024 key exchange, browsers without support fall back to level 3 or classical) · `3` (prefers ML-KEM-768) · `0` (off — testing only, login cookies travel in plaintext). The level actually used for the current connection is shown on the login screen |

## 9. Run

```bash
./scripts/board-ctl.sh start     # start in background (Windows: scripts\board-ctl.bat start)
./scripts/board-ctl.sh status    # status
./scripts/board-ctl.sh stop      # stop
```

1. Open `https://127.0.0.1:3300/` in a browser (skip the certificate warning if self-signed).
2. Create the owner account with the **initial registration token** printed on the console.
3. If you skipped 7-2 and the server created the keys, back them up now per 7-3.

| Instance | Address (default) |
|---|---|
| Web server — [nginx](https://nginx.org/) | `https://127.0.0.1:3300` (the browser opens only this address) |
| FE — [Next.js](https://nextjs.org/) | `127.0.0.1:3310` |
| BE — [FastAPI](https://fastapi.tiangolo.com/) | `127.0.0.1:8300` |
| Sync server — [Hocuspocus](https://tiptap.dev/docs/hocuspocus/getting-started/overview) | `127.0.0.1:8310` |

All commands · request paths: [docs/05](docs/05.%20실행.md) · Initial setup · backup · key storage: [docs/06](docs/06.%20운영.md) · Errors: [docs/10](docs/10.%20문제%20해결.md)

## 10. SBOM · open-source list

The build also generates the FE · BE open-source license list, SBOM (CycloneDX) and CBOM in `frontend/public/oss/`. They can be viewed under `Help` at runtime — [docs/09](docs/09.%20SBOM과%20오픈소스.md)

## 11. License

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

Full text: [LICENSE](LICENSE)

## 12. Cryptographic algorithms

Uses NIST standard algorithms designed to resist quantum computers (post-quantum), and the algorithm suite the US NSA mandates for national security systems (CNSA 2.0). The full list is in the CBOM (cryptographic bill of materials, §10) under `Help` at runtime.

### 12-1. Where they are used

| Where | Algorithm | NIST standard | CNSA 2.0 |
|---|---|---|---|
| Login · sign-up · password change envelope (encrypted once more, separately from HTTPS) | ML-KEM-1024 → HKDF-SHA384 → AES-256-GCM | FIPS 203 · SP 800-56C · FIPS 197 · SP 800-38D | Yes |
| Server certificate (post-quantum) | ML-DSA-87 | FIPS 204 | Yes |
| HTTPS cipher suites | TLS 1.3 `TLS_AES_256_GCM_SHA384` only · TLS 1.2 ECDHE + AES-256-GCM + SHA-384 only | FIPS 197 · SP 800-38D | Yes |
| HTTPS key exchange | Prefers SecP384r1MLKEM1024 (`WIKI_TLS=5`, default) | FIPS 203 | Yes |
| Audit log chain · password pepper · internal request signing | HMAC-SHA384 | FIPS 198-1 · FIPS 180-4 | Yes |
| DB secrets · uploaded file encryption | AES-256-GCM (file keys derived with HKDF-SHA384) | FIPS 197 · SP 800-38D · SP 800-56C | Yes |

The CNSA 2.0 algorithms are ML-KEM-1024 · ML-DSA-87 · AES-256 · SHA-384 (or SHA-512). The parameter sets are NIST security level 5 (highest).

### 12-2. Where it differs from CNSA 2.0

The items below are not CNSA 2.0 algorithms. Therefore the wiki as a whole cannot be called "CNSA 2.0 compliant".

| What | Why it remains |
|---|---|
| HTTPS key exchange also accepts X25519MLKEM768 (security level 3) · X25519 · P-384 | Some browsers don't support SecP384r1MLKEM1024. Chrome 159 could not connect to a server accepting only that (measured 2026-12-17). The level actually used is shown as 'HTTPS security level' on the login screen |
| An RSA-2048 certificate is served alongside (default `both`) | For browsers without ML-DSA support. Not served with `WIKI_TLS_CERT_MODE=mldsa` (§8). The login screen warns when connected via the RSA certificate. NIST IR 8547 §4.1.1 deprecates quantum-vulnerable signatures including RSA after 2030 and disallows them after 2035 regardless of key size ("deprecate all quantum-vulnerable digital signature algorithms after 2030 and disallow their use … after 2035"). Moving to RSA-3072 does not change these dates |
| Password hashing is Argon2id | Not a NIST · CNSA standard. Passwords are mixed with the pepper (HMAC-SHA384) and then hashed with Argon2id. NIST-approved PBKDF2 is not memory-hard and thus weaker against GPU brute force, so it was not switched (decided 2026-12-17) |
| SHA-256 is used for file integrity, session identifiers, etc. | Unkeyed check hashes. CNSA 2.0 requires SHA-384 or higher. Kept because its preimage security is level 5 (NIST IR 8547 Table 8) (decided 2026-12-17) |
| Key derivation for the key backup file is scrypt | Not a NIST · CNSA standard. Not switched to PBKDF2 for the same reason as password hashing (decided 2026-12-17) |
| Values created before 2026-12-17 are verified with the SHA-256 scheme | Old password hashes are migrated at login; audit logs and uploaded files at startup. Breach-notice lookup hashes cannot be migrated because no identifier is stored |

### 12-3. Sources

| Source | What was checked |
|---|---|
| [NIST FIPS 203](https://csrc.nist.gov/pubs/fips/203/final) | ML-KEM — "ML-KEM-512, ML-KEM-768, and ML-KEM-1024" (stronger toward the end) |
| [NIST FIPS 204](https://csrc.nist.gov/pubs/fips/204/final) | ML-DSA standard |
| [RFC 9881](https://www.rfc-editor.org/rfc/rfc9881.html) §3 · Table 2 | The three ML-DSA sets are NIST security levels 2 · 3 · 5 |
| [NIST FIPS 197](https://csrc.nist.gov/pubs/fips/197/final) · [SP 800-38D](https://csrc.nist.gov/pubs/sp/800/38/d/final) | AES · GCM |
| [NIST FIPS 180-4](https://csrc.nist.gov/pubs/fips/180-4/upd1/final) · [FIPS 198-1](https://csrc.nist.gov/pubs/fips/198-1/final) · [SP 800-56C Rev. 2](https://csrc.nist.gov/pubs/sp/800/56/c/r2/final) | SHA-384 · HMAC · HKDF |
| [NIST IR 8547](https://csrc.nist.gov/pubs/ir/8547/final) | Post-quantum transition guidance — basis for the security levels in the CBOM. RSA dates: [final PDF](https://nvlpubs.nist.gov/nistpubs/ir/2026/NIST.IR.8547.pdf) p.15 §4.1.1 · Table 2 (checked against the original 2026-12-17) |
| [CNSA 2.0 TLS 1.3 profile (IETF draft -06)](https://www.ietf.org/archive/id/draft-becker-cnsa2-tls-profile-06.html) §3 · §7 · §8 | "ML-DSA-87 ... for signing, and ML-KEM-1024 ... for key establishment", `TLS_AES_256_GCM_SHA384` only, HKDF with SHA-384 |
| [CNSA 2.0 certificate profile (IETF draft -05)](https://www.ietf.org/archive/id/draft-jenkins-cnsa2-pkix-profile-05.txt) §3 · §4 | "SHA-384 (preferred, or alternatively SHA-512), AES-256", other hashes SHA-384 · SHA-512 only |
| NSA advisory PP-26-4956 (2026-12) Table I — [original URL](https://media.defense.gov/2026/Dec/01/2004039413/-1/-1/0/CSA_Immediate_Actions_Push_Toward_PQC.PDF) · [archived copy](https://web.archive.org/web/20261205150110/https://media.defense.gov/2026/Dec/01/2004039413/-1/-1/0/CSA_Immediate_Actions_Push_Toward_PQC.PDF) | "ML-KEM-1024 for all classification levels" · "ML-DSA-87 for all classification levels" · AES "Use 256-bit keys" · "Use SHA-384 or SHA-512". Scope: "approved for national security systems (NSS)" |
| NSA CNSA 2.0 FAQ — [original URL](https://media.defense.gov/2022/Sep/07/2003071836/-1/-1/0/CSI_CNSA_2.0_FAQ_.PDF) · [archived copy](https://web.archive.org/web/20261207181739/https://media.defense.gov/2022/Sep/07/2003071836/-1/-1/0/CSI_CNSA_2.0_FAQ_.PDF) | Same algorithm table |

The original NSA URLs block automated access (curl · headless browsers) with 403. The wording was checked against the archived copies, whose SHA-256 matches the original files downloaded manually in a browser — advisory `5a77407358a0…`, FAQ `bc430341c4ae…` (2026-12-17). To re-check: `curl -sL <archived copy> | shasum -a 256`
