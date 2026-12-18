"""이 위키가 쓰는 암호 — CBOM(암호 구성요소 목록)의 원본 (docs/design/03. 아키텍처.md §4 · §11, D-30).

**도구가 찾아낸 목록이 아니라 선언한 목록이다.** 검토한 CBOM 도구(cdxgen · cbomkit)는 이 코드의
파이썬 기본 hashlib · hmac · secrets 와 argon2-cffi 사용을 찾지 못했다 (2026-11-18 시험: 암호 구성요소 0개).

- 빌드 때 backend/tools/make_cbom.py 가 이 목록을 CycloneDX CBOM 으로 만든다 (cyclonedx-python-lib).
- tests/test_crypto_inventory.py 가 목록과 코드를 맞춰 본다:
  ① `uses` 의 (파일, 글자)가 실제로 코드에 있는가 ② 코드의 암호 호출이 모두 목록 어딘가에 있는가.
  암호를 새로 쓰거나 바꾸면 이 목록을 고쳐야 시험이 통과한다.
- 확인하지 못한 값(OID · 매개변수 · 암호 스위트)은 적지 않는다.
- 영어 화면용 문구: `purpose_en` · `implementation_en` · `pqc_basis_en`(= `pqc` 근거의 영어), 이름에 한글이 있으면 `name_en`.
  한글 문구를 고치면 영어도 같은 뜻으로 고친다 — 식별자 · 숫자 · 연도 · 표준 이름은 그대로 둔다.

양자내성(pqc) 판정 근거 — NIST IR 8547 (Final, 2026-10) "Transition to Post-Quantum Cryptography Standards"
https://nvlpubs.nist.gov/nistpubs/ir/2026/NIST.IR.8547.pdf
- vulnerable    : Table 2(RSA · ECDSA · EdDSA 서명) · Table 4(DH · ECDH 키 교환) — "Deprecated after 2030, Disallowed after 2035"
- ok            : §4.1.3 — 128비트 이상 대칭 방식은 최소 Category 1. 해시는 Table 8 의 Category
- out-of-scope  : NIST 표준이 아니어서 이 문서가 판정하지 않는다 (예: Argon2)
"""

from __future__ import annotations

# (파일, 그 파일에 있어야 하는 글자) — 저장소 루트 기준 경로
Use = tuple[str, str]

PQC_SOURCE = "NIST IR 8547 (Final, 2026-10)"

INVENTORY: list[dict] = [
    {
        "id": "argon2id",
        "name": "Argon2id",
        "asset": "algorithm",
        "primitive": "kdf",
        "functions": ["keyderive"],
        "purpose": "비밀번호 해시 — 저장 · 확인 (FR-65). 입력은 페퍼를 섞은 HMAC 값 (FR-135)",
        "implementation": "argon2-cffi (backend/app/passwords.py 교체 경계)",
        "pqc": ("out-of-scope", "Argon2 는 NIST 표준이 아니다 — NIST IR 8547 이 판정하지 않음 (대칭 · 메모리 하드 해시)"),
        "purpose_en": "Password hashing — store · verify (FR-65). Input is the HMAC value mixed with the pepper (FR-135)",
        "implementation_en": "argon2-cffi (backend/app/passwords.py replacement boundary)",
        "pqc_basis_en": "Argon2 is not a NIST standard — not assessed by NIST IR 8547 (symmetric · memory-hard hash)",
        "uses": [("backend/app/passwords.py", "from argon2 import PasswordHasher")],
    },
    {
        "id": "hmac-sha384",
        "name": "HMAC-SHA384",
        "asset": "algorithm",
        "primitive": "mac",
        "functions": ["tag", "verify"],
        "purpose": "감사 로그 사슬 — 각 행을 앞 행과 비밀 키로 묶는다 (03 §7-3). 비밀번호 페퍼 — Argon2id 앞에 DB 밖 키로 섞는다 (FR-135). FastAPI ↔ 동기화 서버 내부 요청 서명 — collab.key 원문 대신 (app/collab_sig.py). 봉투 challenge 서명. 개인별 유출 항목 조회 해시. 2026-12-17 CNSA 2.0 에 맞춰 SHA-256 에서 올렸다",
        "implementation": "Python 표준 hmac · hashlib · Node.js crypto (동기화 서버)",
        "pqc": ("ok", "§4.1.3 — 128비트 이상 대칭 방식은 최소 Category 1"),
        "purpose_en": "Audit log chain — binds each row to the previous row with a secret key (03 §7-3). Password pepper — mixed in before Argon2id with a key kept outside the DB (FR-135). Signing internal requests between FastAPI and the sync server — instead of sending collab.key itself (app/collab_sig.py). Envelope challenge signature. Per-person breach lookup hash. Raised from SHA-256 on 2026-12-17 to match CNSA 2.0",
        "implementation_en": "Python standard hmac · hashlib · Node.js crypto (sync server)",
        "pqc_basis_en": "§4.1.3 — symmetric schemes of 128 bits or more are at least Category 1",
        "pqc_level": 1,
        "uses": [
            ("backend/app/audit.py", "hmac.new(key, (prev_hash + body).encode(\"utf-8\"), ALGS[alg])"),  # 감사 로그 사슬 — 구간마다 방식(ALGS) · 키 버전 (2026-12-09)
            ("backend/app/audit.py", "hmac.compare_digest("),
            ("backend/app/passwords.py", "hmac.new(key, password.encode(\"utf-8\"), _PEPPER_DIGEST[alg])"),  # 페퍼 — 새 해시는 SHA-384, 옛 pv<n>: 은 SHA-256 으로 확인
            ("backend/app/password_transport.py", "hmac.new(self._mac_key, body, hashlib.sha384)"),  # 봉투 challenge 서명 — 내줄 때 기억하지 않는다 (보안 점검 2차 F12)
            ("backend/app/password_transport.py", "hmac.compare_digest(mac, self._mac(body))"),
            ("backend/app/breach_notice_api.py", "hmac.new(box.lookup_key(), msg, hashlib.sha384)"),  # 개인별 유출 항목 조회 — 식별값 · 조회 코드 대신 이 값만 저장
            ("backend/app/collab_sig.py", "hmac.new(key.encode(), _base(method, path, ts, nonce, body), hashlib.sha384)"),  # 내부 요청 서명 (5차 F4 · F14)
            ("backend/app/collab_sig.py", "hashlib.sha384(body)"),  # 서명할 글에 넣는 본문 지문
            ("backend/app/collab_sig.py", "hmac.compare_digest(want, mac)"),
        ],
    },
    {
        "id": "hmac-sha256",
        "name": "HMAC-SHA256 (옛 값 확인용)",
        "name_en": "HMAC-SHA256 (checking old values only)",
        "asset": "algorithm",
        "primitive": "mac",
        "functions": ["verify"],
        "purpose": "2026-12-17 전에 저장한 값을 확인할 때만 — 개인별 유출 항목 조회 해시(식별값이 없어 새 방식으로 다시 만들 수 없다), 옛 페퍼 해시(pv<n>:, 로그인 성공 때 SHA-384 로 다시 만든다), 옛 감사 로그 사슬(기동 때 SHA-384 로 다시 잇는다)",
        "implementation": "Python 표준 hmac · hashlib",
        "pqc": ("ok", "§4.1.3 — 128비트 이상 대칭 방식은 최소 Category 1"),
        "purpose_en": "Only to check values stored before 2026-12-17 — per-person breach lookup hashes (cannot be recomputed with the new scheme because the identifier is not stored), old pepper hashes (pv<n>:, rehashed to SHA-384 on successful login), old audit log chains (rechained to SHA-384 at startup)",
        "implementation_en": "Python standard hmac · hashlib",
        "pqc_basis_en": "§4.1.3 — symmetric schemes of 128 bits or more are at least Category 1",
        "pqc_level": 1,
        "uses": [
            ("backend/app/breach_notice_api.py", "hmac.new(box.legacy_lookup_key(), msg, hashlib.sha256)"),
        ],
    },
    {
        "id": "sha-256",
        "name": "SHA-256",
        "asset": "algorithm",
        "primitive": "hash",
        "functions": ["digest"],
        "purpose": "세션 ID · 최초 등록 토큰은 해시만 저장, 이미지 내용 해시, 없는 아이디 실패 횟수의 키, HMAC 도입 전 감사 사슬 확인, 스페이스 내보내기 파일 해시 (깨진 파일 거르기 — 서명 아님, D-44), 같은 요청 거르기의 키 (세션 ID · 본문 원문을 남기지 않게, D-46), IP 위치 출처 파일의 지문 (어느 판을 넣었는지 기록 — 서명 아님, FR-159-1), 파일 · 스페이스 내보내기 다운로드의 무결성 확인 — 서버가 내주기 전 디스크 파일을, 브라우저가 받은 뒤 조각을 모은 파일을 올릴 때 · 만들 때의 값과 비교 (서명 아님, FR-167)",
        "implementation": "Python 표준 hashlib · 브라우저 WebCrypto (다운로드 확인)",
        "pqc": ("ok", "Table 8 — SHA-256 충돌 Category 2 · 원상 Category 5"),
        "purpose_en": "Only the hash is stored for session IDs · initial setup tokens, image content hash, key for failed-attempt counts of nonexistent IDs, verification of the audit chain from before HMAC was introduced, space export file hash (filters out corrupted files — not a signature, D-44), key for filtering duplicate requests (so session IDs · raw bodies are not kept, D-46), fingerprint of the IP location source file (records which edition was loaded — not a signature, FR-159-1), integrity check of file and space export downloads — the server checks the file on disk before serving it and the browser checks the assembled chunks after downloading, against the value from upload or creation time (not a signature, FR-167)",
        "implementation_en": "Python standard hashlib · browser WebCrypto (download check)",
        "pqc_basis_en": "Table 8 — SHA-256 collision Category 2 · preimage Category 5",
        "pqc_level": 2,
        "uses": [
            ("backend/app/sessions.py", "hashlib.sha256(session_id"),
            ("backend/app/setup_token.py", "hashlib.sha256(normalize(token)"),
            ("backend/app/setup_token.py", "secrets.compare_digest("),
            ("backend/app/images_api.py", "hashlib.sha256(data)"),
            ("backend/app/unknown_logins.py", "hashlib.sha256(login_id"),
            ("backend/app/signup_api.py", 'hashlib.sha256((ip or "unknown")'),  # 회원가입 요청 횟수 제한의 키 (IP 원문을 메모리에 두지 않게)
            ("backend/app/breach_notice_api.py", 'hashlib.sha256(_count_unit(ip)'),  # 개인별 유출 항목 조회 요청 수 제한의 키 (같은 까닭, IPv6 는 /64)
            ("backend/app/audit.py", "hashlib.sha256((prev_hash + body)"),
            ("backend/app/project_io.py", "h, n = hashlib.sha256(), 0"),
            ("backend/app/files_api.py", "hashlib.sha256(file_store.read(path))"),  # 다운로드 전 파일 해시 확인 (FR-167) — 풀어 낸 내용으로
            ("backend/app/data_jobs.py", "h = hashlib.sha256()"),  # 스페이스 내보내기 zip 해시 — 화면이 받은 뒤 비교
            ("backend/app/signup_api.py", 'hashlib.sha256(f"signup-source:'),  # 가입 요청 주소의 해시 — 주소당 대기 수를 센다 (서명 아님, 보안 점검 F30)
            ("backend/app/system_api.py", 'hashlib.sha256(b"link-preview-image:" + url.encode())'),  # 링크 미리보기 축소본 주소의 확인 값 — 번호만 바꿔 남의 축소본을 훑지 못하게
            ("backend/app/system_api.py", "hmac.compare_digest(k, _image_key("),  # 위 확인 값 비교
            ("frontend/src/components/files/ChunkedDownloadDialog.tsx", "crypto.subtle.digest(\"SHA-256\", bytes)"),  # 받은 파일 확인 (브라우저 WebCrypto)
            ("backend/app/project_io.py", "h = hashlib.sha256()"),
            ("backend/app/project_io.py", "hashlib.sha256(data).hexdigest()"),
            ("backend/app/request_guard.py", "hashlib.sha256(sid.encode())"),
            ("backend/app/request_guard.py", "hashlib.sha256(body).hexdigest()"),
            ("backend/app/request_guard.py", "key = hashlib.sha256("),
            ("backend/app/ip_location_load.py", "h = hashlib.sha256()"),
            ("backend/app/timeline_api.py", "hashlib.sha256(data).hexdigest()"),  # 타임라인 첨부 문서 — 올릴 때 해시, 내줄 때 비교
        ],
    },
    {
        "id": "sha-1-hibp",
        "name": "SHA-1",
        "asset": "algorithm",
        "primitive": "hash",
        "functions": ["digest"],
        "purpose": "유출된 비밀번호 확인 (FR-171-2, 기본 꺼짐) — HIBP 범위 조회가 정한 형식. 앞 5자만 HIBP 에 보낸다. 비밀번호 저장 · 전송 보호에는 쓰지 않는다",
        "implementation": "Python 표준 hashlib (backend/app/pwned_check.py)",
        "pqc": ("out-of-scope", "자체 판정: 보안 용도가 아니다 — 외부 서비스(HIBP)의 조회 형식이라 다른 해시로 바꿀 수 없다"),
        "purpose_en": "Breached password check (FR-171-2, off by default) — the format required by HIBP range search. Only the first 5 characters are sent to HIBP. Not used to protect stored or transmitted passwords",
        "implementation_en": "Python standard hashlib (backend/app/pwned_check.py)",
        "pqc_basis_en": "Own assessment: not a security use — it is the lookup format of an external service (HIBP) and cannot be swapped for another hash",
        "uses": [("backend/app/pwned_check.py", "hashlib.sha1(password.encode(\"utf-8\"))")],
    },
    {
        "id": "csprng",
        "name": "CSPRNG (Python secrets)",
        "asset": "algorithm",
        "primitive": "drbg",
        "functions": ["generate"],
        "purpose": "세션 ID · 최초 등록 토큰 · 이미지 파일 이름 · 감사 로그 키 · 비밀번호 페퍼 키 · 임시 비밀번호 · 동기화 서버 비밀값 · 비밀번호 봉투의 키 번호와 일회용 challenge (FR-134)",
        "implementation": "Python 표준 secrets (운영체제 난수원)",
        "pqc": ("out-of-scope", "운영체제 난수원 — NIST 승인 DRBG(SP 800-90A) 인지 이 코드에서 확인하지 않아 판정하지 않음"),
        "purpose_en": "Session IDs · initial setup tokens · image file names · audit log key · password pepper key · temporary passwords · sync server secret · key ID and one-time challenge of the password envelope (FR-134)",
        "implementation_en": "Python standard secrets (operating system random source)",
        "pqc_basis_en": "Operating system random source — whether it is a NIST-approved DRBG (SP 800-90A) is not checked in this code, so it is not assessed",
        "uses": [
            ("backend/app/secret_store.py", "nonce = secrets.token_bytes(_NONCE)"),  # 비밀값 · 업로드 파일 암호화 논스 (판마다 같은 구현 _AesGcm)
            ("backend/app/file_store.py", "secrets.token_hex(4)"),  # 임시 파일 이름 (보안 용도 아님 — 겹치지 않게)
            ("backend/app/db_backup.py", "salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)"),
            ("backend/app/db_backup.py", "secrets.token_hex(4)"),
            ("backend/app/db_backup.py", "secrets.token_hex(3)"),
            ("backend/app/keygen.py", "secrets.token_hex(KEY_BYTES)"),  # 감사 로그 키 · DB 비밀값 키
            ("backend/app/keygen.py", "secrets.token_bytes(KEY_BYTES)"),  # 비밀번호 페퍼
            ("backend/app/keygen.py", "secrets.token_urlsafe(KEY_BYTES)"),  # 동기화 서버 비밀값
            ("backend/app/sessions.py", "secrets.token_urlsafe(32)"),
            ("backend/app/setup_token.py", "secrets.choice(SETUP_TOKEN_ALPHABET)"),
            ("backend/app/breach_notice_api.py", "secrets.choice(LOOKUP_ALPHABET)"),  # 개인별 유출 항목 조회 코드
            ("backend/app/images_api.py", "secrets.token_urlsafe(24)"),
            ("backend/app/timeline_api.py", "secrets.token_urlsafe(24)"),  # 타임라인 첨부 문서 저장 이름
            ("backend/app/system_api.py", "secrets.token_urlsafe(24)"),  # 유출 비밀번호 체크 연결 시험의 '유출 아님' 쪽 값
            ("backend/app/files_api.py", "secrets.token_urlsafe(32)"),  # 파일 다운로드 표 (FR-167)
            ("backend/app/access_api.py", "secrets.token_urlsafe(24)"),
            ("backend/app/project_io.py", "secrets.token_urlsafe(24)"),
            ("backend/app/collab_sig.py", "secrets.token_hex(16)"),  # 동기화 서버 내부 요청 서명의 1회용 값 (5차 F4 · F14)
            ("backend/app/proxy_trust.py", "hmac.compare_digest(token.encode()"),  # nginx 를 거쳤다는 표 비교 (보안 점검 F38)
            ("scripts/board-ctl.sh", "secrets.token_hex(32)"),  # 그 표 — 기동마다 새로 (F38)
            ("scripts/lib/board_ctl_win.py", "secrets.token_hex(32)"),
            ("backend/app/password_transport.py", "secrets.token_hex(8)"),
            ("backend/app/password_transport.py", "secrets.token_bytes(32)"),
            ("backend/app/password_transport.py", "secrets.token_bytes(_NONCE_BYTES)"),  # challenge 난수 부분
            ("backend/app/passwords.py", "secrets.SystemRandom()"),  # 임시 비밀번호 (FR-64)
            ("backend/app/passwords.py", "secrets.choice(c)"),
            ("backend/app/passwords.py", "secrets.choice(pool)"),
            ("backend/app/key_backup.py", "secrets.token_bytes(16)"),  # 키 백업 파일 솔트 · 논스
            ("backend/app/key_backup.py", "secrets.token_hex(4)"),
        ],
    },
    {
        "id": "ml-kem-1024",
        "name": "ML-KEM-1024 (비밀번호 봉투)",
        "asset": "algorithm",
        "primitive": "kem",
        "functions": ["keygen", "encapsulate", "decapsulate"],
        "purpose": "비밀번호 전송 봉투의 키 교환 — TLS 와 별도로 비밀번호를 한 번 더 암호화한다 (FR-134, D-53). 서버 키 쌍은 기동마다 새로 만들고 메모리에만 둔다",
        "implementation": "서버: cryptography 50.0.2 (OpenSSL 4.0.3) · 브라우저: @noble/post-quantum 0.7.1 — 독립 감사 없음, 자체 감사(0.6.1) 뿐 (README). 경계: backend/app/password_transport.py · frontend/src/lib/passwordEnvelope.ts",
        "pqc": ("ok", "Table 5 — ML-KEM-1024 은 Security Category 5 (2026-12-17 요청자 지시로 768 에서 올림)"),
        "name_en": "ML-KEM-1024 (password envelope)",
        "purpose_en": "Key exchange of the password transport envelope — encrypts the password once more, separately from TLS (FR-134, D-53). The server key pair is generated anew at each startup and kept only in memory",
        "implementation_en": "Server: cryptography 50.0.2 (OpenSSL 4.0.3) · Browser: @noble/post-quantum 0.7.1 — no independent audit, only a self-audit (0.6.1) (README). Boundary: backend/app/password_transport.py · frontend/src/lib/passwordEnvelope.ts",
        "pqc_basis_en": "Table 5 — ML-KEM-1024 is Security Category 5 (raised from 768 on 2026-12-17 at the requester's instruction)",
        "pqc_level": 5,
        "uses": [
            ("backend/app/password_transport.py", "mlkem.MLKEM1024PrivateKey.generate()"),
            ("backend/app/password_transport.py", "private.decapsulate(kem_ct)"),
            ("backend/app/startup_checks.py", "key = mlkem.MLKEM1024PrivateKey.generate()"),
            ("backend/app/startup_checks.py", "ok = key.decapsulate(ct) == shared"),
            ("frontend/src/lib/passwordEnvelope.ts", "ml_kem1024.encapsulate(b64d(k.public_key))"),
        ],
    },
    {
        "id": "hkdf-sha384",
        "name": "HKDF-SHA384",
        "asset": "algorithm",
        "primitive": "kdf",
        "functions": ["keyderive"],
        "purpose": "비밀번호 봉투 — ML-KEM 공유 비밀에서 AES 키를 만든다. salt = 일회용 challenge, info = 버전 + 용도 (FR-134). 업로드 파일 키 — DB 비밀값 키에서 파일용 키를 따로 뽑는다 (info = wiki-file-store-v2). 유출 조회 HMAC 키 (info = wiki-breach-lookup-v2). 2026-12-17 CNSA 2.0 에 맞춰 SHA-256 에서 올렸다",
        "implementation": "서버: cryptography · 브라우저: @noble/hashes 2.4.0 hkdf + sha384 (http 에서도 동작 — WebCrypto 는 https · localhost 전용)",
        "pqc": ("ok", "§4.1.3 — HMAC 기반 대칭 방식, 128비트 이상은 최소 Category 1"),
        "purpose_en": "Password envelope — derives the AES key from the ML-KEM shared secret. salt = one-time challenge, info = version + purpose (FR-134). Upload file key — derives a separate file key from the DB secrets key (info = wiki-file-store-v2). Breach lookup HMAC key (info = wiki-breach-lookup-v2). Raised from SHA-256 on 2026-12-17 to match CNSA 2.0",
        "implementation_en": "Server: cryptography · Browser: @noble/hashes 2.4.0 hkdf + sha384 (works over http — WebCrypto is https · localhost only)",
        "pqc_basis_en": "§4.1.3 — HMAC-based symmetric scheme; 128 bits or more is at least Category 1",
        "pqc_level": 1,
        "uses": [
            ("backend/app/password_transport.py", "HKDF(algorithm=hashes.SHA384(), length=32"),
            ("backend/app/secret_store.py", "HKDF(algorithm=self.kdf_hash(), length=_KEY_BYTES, salt=None, info=self.info)"),  # 판마다 키 — 2판부터 SHA-384, 1판(옛 파일)은 SHA-256
            ("backend/app/secret_store.py", "HKDF(algorithm=hashes.SHA384(), length=_KEY_BYTES, salt=None, info=_LOOKUP_INFO_V2)"),  # 개인별 유출 항목 조회의 HMAC 키
            ("frontend/src/lib/passwordEnvelope.ts", "hkdf(sha384, sharedSecret, b64d(k.challenge)"),
        ],
    },
    {
        "id": "hkdf-sha256",
        "name": "HKDF-SHA256 (옛 값 확인용)",
        "name_en": "HKDF-SHA256 (old values only)",
        "asset": "algorithm",
        "primitive": "kdf",
        "functions": ["keyderive"],
        "purpose": "2026-12-17 전 값만 — 1판 업로드 파일 키(기동 때 2판으로 다시 암호화), 옛 유출 조회 HMAC 키(info = wiki-breach-lookup-v1)",
        "implementation": "cryptography",
        "pqc": ("ok", "§4.1.3 — HMAC 기반 대칭 방식, 128비트 이상은 최소 Category 1"),
        "purpose_en": "Values from before 2026-12-17 only — version 1 upload file keys (re-encrypted to version 2 at startup), old breach lookup HMAC key (info = wiki-breach-lookup-v1)",
        "implementation_en": "cryptography",
        "pqc_basis_en": "§4.1.3 — HMAC-based symmetric scheme; 128 bits or more is at least Category 1",
        "pqc_level": 1,
        "uses": [
            ("backend/app/secret_store.py", "HKDF(algorithm=hashes.SHA256(), length=_KEY_BYTES, salt=None, info=_LOOKUP_INFO)"),
        ],
    },
    {
        "id": "scrypt",
        "name": "scrypt (n=2^17, r=8, p=1)",
        "asset": "algorithm",
        "primitive": "kdf",
        "functions": ["keyderive"],
        "purpose": "키 백업 파일 — 사람이 정한 백업 암호에서 AES-256 키를 만든다 (key_backup.py, scripts/keys.sh)",
        "implementation": "cryptography (backend/app/key_backup.py)",
        "pqc": ("out-of-scope", "scrypt 는 NIST 표준이 아니다 — NIST IR 8547 이 판정하지 않음 (자체 판정: 대칭 · 메모리 하드 키 유도)"),
        "purpose_en": "Key backup file — derives an AES-256 key from a backup passphrase chosen by a person (key_backup.py, scripts/keys.sh)",
        "implementation_en": "cryptography (backend/app/key_backup.py)",
        "pqc_basis_en": "scrypt is not a NIST standard — not assessed by NIST IR 8547 (own assessment: symmetric · memory-hard key derivation)",
        "uses": [("backend/app/key_backup.py", "Scrypt(salt=salt, length=32, n=n, r=r, p=p)")],
    },
    {
        "id": "aes-256-gcm",
        "name": "AES-256-GCM",
        "asset": "algorithm",
        "primitive": "ae",
        "functions": ["encrypt", "decrypt"],
        "purpose": "비밀번호 봉투 — 비밀번호와 로그인 · 최초 설정 · 회원가입에서 입력한 개인정보 JSON 을 암호화한다. AAD = 버전 + 키 번호 + 용도 (FR-134). 키 백업 파일 — 감사 로그 키 · 페퍼 키 · 비밀값 키를 암호로 잠근다 (key_backup.py). DB 비밀값 — 구글 지도 키를 DB 밖 키로 암호화한다 (secret_store.py). DB 백업 파일 — DB · 이미지를 백업 암호로 잠근다 (db_backup.py). 업로드 파일 — 이미지 · 첨부 파일 · 타임라인 문서를 디스크에 암호문으로 둔다 (file_store.py, 2026-12-04)",
        "implementation": "서버: cryptography · 브라우저: @noble/ciphers 2.4.0 gcm (http 에서도 동작), IV 는 crypto.getRandomValues 12바이트",
        "pqc": ("ok", "§4.1.3 — 128비트 이상 대칭 방식은 최소 Category 1"),
        "purpose_en": "Password envelope — encrypts the JSON of passwords and the personal data entered at login · initial setup · sign-up. AAD = version + key ID + purpose (FR-134). Key backup file — locks the audit log key · pepper key · secret key with a passphrase (key_backup.py). DB secrets — encrypts the Google Maps key with a key kept outside the DB (secret_store.py). DB backup file — locks the DB · images with a backup passphrase (db_backup.py). Upload files — keeps images · attachments · timeline documents encrypted on disk (file_store.py, 2026-12-04)",
        "implementation_en": "Server: cryptography · Browser: @noble/ciphers 2.4.0 gcm (works over http), IV is 12 bytes from crypto.getRandomValues",
        "pqc_basis_en": "§4.1.3 — symmetric schemes of 128 bits or more are at least Category 1",
        "pqc_level": 1,
        "uses": [
            ("backend/app/password_transport.py", "AESGCM(key).decrypt(iv, ct, f\"{self.label}|{key_id}|{purpose}\".encode())"),
            ("backend/app/key_backup.py", "AESGCM(key).encrypt(nonce, data, aad)"),  # 키 백업 파일 — 판 표(key_backup.FORMATS)의 1판 ScryptAesGcm
            ("backend/app/key_backup.py", "AESGCM(key).decrypt("),
            ("backend/app/key_backup.py", "Cipher(algorithms.AES(key), modes.GCM(nonce))"),  # DB 백업 파일 — 큰 파일이라 흘려서 (db_backup.FORMATS 가 같은 구현을 쓴다)
            ("backend/app/secret_store.py", "AESGCM(key).encrypt(nonce, data, aad)"),  # 비밀값 · 업로드 파일 — 판 표(SECRET_SUITES · FILE_SUITES)의 1판
            ("backend/app/secret_store.py", "AESGCM(key).decrypt(nonce, ct, aad)"),
            ("frontend/src/lib/passwordEnvelope.ts", "gcm(key, iv, enc.encode("),
            ("frontend/src/lib/passwordEnvelope.ts", "crypto.getRandomValues(new Uint8Array(12))"),
        ],
    },
    {
        "id": "tls",
        "name": "TLS",
        "asset": "protocol",
        "protocol": "tls",
        "versions": ["1.2", "1.3"],
        "purpose": "브라우저 ↔ nginx 구간 암호화 (03 §2-6). TLS 1.2 · 1.3 만 허용 — 1.2 미만은 막혀 있다",
        "implementation": "nginx + OpenSSL (암호 스위트 · 키 교환 그룹은 기본값 — 따로 정하지 않음)",
        # 프로토콜 자체는 양자 판정 대상이 아니다. 양자 판정은 그 안에서 쓰는 키 교환 · 서명을 각각 본다 (아래 두 줄 · RSA 서명)
        "pqc": ("ok", "프로토콜 자체는 판정 대상 아님 — 키 교환은 아래 'ML-KEM 하이브리드' · '고전 ECDH' 줄, 서버 인증서 서명은 'RSA-2048 서명' · 'ML-DSA-87 서명' 줄"),
        "purpose_en": "Encrypts the browser ↔ nginx segment (03 §2-6). Only TLS 1.2 · 1.3 are allowed — versions below 1.2 are blocked",
        "implementation_en": "nginx + OpenSSL (cipher suites · key exchange groups are the defaults — not set separately)",
        "pqc_basis_en": "The protocol itself is not assessed — key exchange: the 'ML-KEM hybrid' · 'classical ECDH' rows below; server certificate signatures: the 'RSA-2048 signature' · 'ML-DSA-87 signature' rows",
        "pqc_level": None,
        "uses": [("scripts/lib/nginx-tls.conf", "ssl_protocols TLSv1.2 TLSv1.3;")],
    },
    {
        "id": "secp384r1mlkem1024",
        "name": "SecP384r1MLKEM1024 (하이브리드 키 교환, 우선)",
        "asset": "algorithm",
        "primitive": "kem",
        "functions": ["encapsulate", "decapsulate"],
        "purpose": "TLS 1.3 키 교환 — 보안 수준 WIKI_TLS=5(기본)일 때 서버가 가장 먼저 고른다 (ssl_ecdh_curve 의 '/' 앞 묶음, 2026-12-17). 지원하는 클라이언트와는 이것을 쓴다 (측정: openssl s_client -groups 'X25519MLKEM768:SecP384r1MLKEM1024' → Negotiated TLS1.3 group: SecP384r1MLKEM1024). Chrome 159 는 지원하지 않아 X25519MLKEM768 로 붙는다 (측정 2026-12-17)",
        "implementation": "nginx + OpenSSL 4.x, scripts/lib/nginx-tls-level5.conf",
        "pqc": ("ok", "Table 5 — ML-KEM-1024 은 Security Category 5. 하이브리드는 입력 하나가 승인 방식이면 된다 (§4.1.2)"),
        "name_en": "SecP384r1MLKEM1024 (hybrid key exchange, preferred)",
        "purpose_en": "TLS 1.3 key exchange — with security level WIKI_TLS=5 (default) the server picks it first (the tuple before '/' in ssl_ecdh_curve, 2026-12-17). Used with clients that support it (measured: openssl s_client -groups 'X25519MLKEM768:SecP384r1MLKEM1024' → Negotiated TLS1.3 group: SecP384r1MLKEM1024). Chrome 159 does not support it and connects with X25519MLKEM768 (measured 2026-12-17)",
        "implementation_en": "nginx + OpenSSL 4.x, scripts/lib/nginx-tls-level5.conf",
        "pqc_basis_en": "Table 5 — ML-KEM-1024 is Security Category 5. For a hybrid, it is enough that one input is an approved scheme (§4.1.2)",
        "pqc_level": 5,
        "uses": [("scripts/lib/nginx-tls-level5.conf", "ssl_ecdh_curve SecP384r1MLKEM1024/X25519MLKEM768:X25519:secp384r1;")],
    },
    {
        "id": "x25519mlkem768",
        "name": "X25519MLKEM768 (하이브리드 키 교환)",
        "asset": "algorithm",
        "primitive": "kem",
        "functions": ["encapsulate", "decapsulate"],
        "purpose": "TLS 1.3 키 교환 — WIKI_TLS=3 이면 먼저 고르고, 5 면 SecP384r1MLKEM1024 를 지원하지 않는 브라우저(측정: Chrome 159, 2026-12-17)와는 이것을 쓴다. 브라우저 호환 때문에 남긴다 — CNSA 2.0 은 ML-KEM-1024 만 허용한다 (측정: `openssl s_client -connect 127.0.0.1:3300` → Negotiated TLS1.3 group: X25519MLKEM768, OpenSSL 4.1.0, 2026-11-18)",
        "implementation": "nginx + OpenSSL 4.1.0 기본 그룹",
        "pqc": ("ok", "Table 5 — ML-KEM-768 은 Security Category 3, NIST 기본 권장. 하이브리드는 입력 하나가 승인 방식이면 된다 (§4.1.2)"),
        "name_en": "X25519MLKEM768 (hybrid key exchange)",
        "purpose_en": "TLS 1.3 key exchange — preferred with WIKI_TLS=3; with 5, used with browsers that do not support SecP384r1MLKEM1024 (measured: Chrome 159, 2026-12-17). Kept for browser compatibility — CNSA 2.0 allows only ML-KEM-1024 (measured: `openssl s_client -connect 127.0.0.1:3300` → Negotiated TLS1.3 group: X25519MLKEM768, OpenSSL 4.1.0, 2026-11-18)",
        "implementation_en": "nginx + OpenSSL 4.1.0 default group",
        "pqc_basis_en": "Table 5 — ML-KEM-768 is Security Category 3, the NIST default recommendation. For a hybrid, it is enough that one input is an approved scheme (§4.1.2)",
        "pqc_level": 3,
        "uses": [("scripts/lib/nginx-tls-level3.conf", "ssl_ecdh_curve X25519MLKEM768/X25519:secp384r1;"),  # WIKI_TLS=3 — 먼저 고른다
                 ("scripts/lib/nginx-tls-level5.conf", "ssl_ecdh_curve SecP384r1MLKEM1024/X25519MLKEM768:X25519:secp384r1;")],
    },
    {
        "id": "ecdh-classical",
        "name": "ECDHE · X25519 (고전 키 교환)",
        "asset": "algorithm",
        "primitive": "key-agree",
        "functions": ["keygen"],
        "purpose": "ML-KEM 을 지원하지 않는 클라이언트와의 TLS 1.3(X25519 단독), 그리고 모든 TLS 1.2 접속(ECDHE-RSA) (측정: `openssl s_client … -groups X25519` → Peer Temp Key: X25519 · `-tls1_2` → ECDHE-RSA-AES256-GCM-SHA384)",
        "implementation": "nginx + OpenSSL 4.1.0 — TLS 1.2 를 허용하는 한 열려 있다",
        "pqc": ("vulnerable", "Table 4 — ECDH: 2030 년 뒤 비권장, 2035 년 뒤 금지. 지금 가로채 두었다가 나중에 해독하는 공격의 대상 (§4.1.2)"),
        "name_en": "ECDHE · X25519 (classical key exchange)",
        "purpose_en": "TLS 1.3 with clients that do not support ML-KEM (X25519 alone), and all TLS 1.2 connections (ECDHE-RSA) (measured: `openssl s_client … -groups X25519` → Peer Temp Key: X25519 · `-tls1_2` → ECDHE-RSA-AES256-GCM-SHA384)",
        "implementation_en": "nginx + OpenSSL 4.1.0 — open as long as TLS 1.2 is allowed",
        "pqc_basis_en": "Table 4 — ECDH: deprecated after 2030, disallowed after 2035. Target of attacks that intercept now and decrypt later (§4.1.2)",
        "pqc_level": 0,
        "uses": [("scripts/lib/nginx-tls.conf", "ssl_protocols TLSv1.2 TLSv1.3;")],
    },
    {
        "id": "rsa-2048-sha256",
        "name": "RSA-2048 서명 (SHA-256)",
        "asset": "algorithm",
        "primitive": "signature",
        "functions": ["keygen", "sign"],
        "purpose": "자체 서명 TLS 인증서 — 인증서가 없을 때 첫 기동에 만든다 (03 §2-6). 기관 인증서로 바꿔 끼우면 그 인증서를 따른다",
        "implementation": "Python cryptography (backend/app/keygen.py — board-ctl.sh · board_ctl_win.py 가 부른다)",
        "pqc": ("vulnerable", "Table 2 — RSA 서명: 2030 년 뒤 비권장, 2035 년 뒤 금지"),
        "name_en": "RSA-2048 signature (SHA-256)",
        "purpose_en": "Self-signed TLS certificate — created at the first startup when there is no certificate (03 §2-6). If replaced with an organization's certificate, that certificate applies",
        "implementation_en": "Python cryptography (backend/app/keygen.py — called by board-ctl.sh · board_ctl_win.py)",
        "pqc_basis_en": "Table 2 — RSA signature: deprecated after 2030, disallowed after 2035",
        "pqc_level": 0,
        "uses": [("backend/app/keygen.py", "rsa.generate_private_key(public_exponent=65537, key_size=2048)"),
                 ("backend/app/keygen.py", ".sign(private, digest)")],
    },
    {
        "id": "ml-dsa-87",
        "name": "ML-DSA-87 서명",
        "asset": "algorithm",
        "primitive": "signature",
        "functions": ["keygen", "sign"],
        "purpose": "양자내성 자체 서명 TLS 인증서 — 기본 모드(WIKI_TLS_CERT_MODE=both)는 RSA 와 함께 건다, mldsa 는 이것만. ML-DSA 를 지원하는 브라우저와는 이 서명으로 서버를 증명한다 (측정: Chromium 158 이 signature_algorithms 에 mldsa44 · 65 · 87 을 보냈고 CertificateVerify 가 mldsa65, 2026-12-07). 지원하지 않는 클라이언트는 mldsa 모드에서 접속하지 못하고, both 모드에서 RSA 인증서를 받는다 (03 §2-8)",
        "implementation": "Python cryptography (backend/app/keygen.py — board-ctl.sh · board_ctl_win.py 가 부른다) + nginx · OpenSSL 4.1.0",
        "pqc": ("ok", "Table 3 — ML-DSA-87 는 Security Category 5 (FIPS 204)"),
        "name_en": "ML-DSA-87 signature",
        "purpose_en": "Quantum-resistant self-signed TLS certificate — the default mode (WIKI_TLS_CERT_MODE=both) installs it alongside RSA; mldsa installs only this. With browsers that support ML-DSA, the server proves itself with this signature (measured: Chromium 158 sent mldsa44 · 65 · 87 in signature_algorithms and CertificateVerify was mldsa65, 2026-12-07). Clients without support cannot connect in mldsa mode and get the RSA certificate in both mode (03 §2-8)",
        "implementation_en": "Python cryptography (backend/app/keygen.py — called by board-ctl.sh · board_ctl_win.py) + nginx · OpenSSL 4.1.0",
        "pqc_basis_en": "Table 3 — ML-DSA-87 is Security Category 5 (FIPS 204)",
        "pqc_level": 5,
        "uses": [("backend/app/keygen.py", "mldsa.MLDSA87PrivateKey.generate()"),
                 ("backend/app/keygen.py", ".sign(private, digest)")],
    },
]

# 코드에서 암호 호출로 보는 글자 — 시험이 이것들을 찾아 모두 INVENTORY 의 uses 에 있는지 본다
CALL_PATTERNS: list[str] = [
    r"hashlib\.\w+\(",
    r"hmac\.\w+\(",
    r"secrets\.\w+\(",
    r"from argon2 import",
    r"ssl_protocols ",
    r"openssl req ",
    r"rsa\.generate_private_key\(",
    r"mlkem\.\w+",
    r"\bmldsa\.MLDSA\w+",  # 파일 이름(tls-mldsa-87.crt)은 걸리지 않게 클래스 이름까지 본다
    r"\.decapsulate\(",
    r"\bHKDF\(",
    r"\bAESGCM\(",
    r"\bmodes\.GCM\(",
    r"\bScrypt\(",
    r"ml_kem\d+\.",
    r"crypto\.subtle\.\w+\(",
    r"crypto\.getRandomValues\(",
]
SCAN_FILES: list[str] = ["backend/app/*.py", "collab/*.mjs", "scripts/*.sh", "scripts/*.template", "scripts/lib/*.conf",
                         "frontend/src/**/*.ts", "frontend/src/**/*.tsx"]
