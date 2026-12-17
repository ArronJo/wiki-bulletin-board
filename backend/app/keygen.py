"""서버가 쓰는 키를 만드는 곳 — 이 파일 하나다. 키 값을 만드는 코드는 다른 파일에 두지 않는다.

파일에 쓰는 일 · 언제 만드는지(처음 기동 · 버전 교체)는 각 모듈이 정하고, 값은 여기서 받아 간다.
CBOM(backend/app/crypto_inventory.py)도 키 생성 위치로 이 파일만 가리킨다.

키는 모두 키 폴더 하나에 고정 이름으로 둔다 — 기본 ~/.config/wiki-bulletin-board/, 바꾸려면 conf/keys.env 의 WIKI_KEY_DIR.

| 파일 | 키 | 종류 | 길이 · 형식 | 쓰는 곳 |
|---|---|---|---|---|
| `audit-hmac.key` | 감사 로그 키 | 대칭 비밀키 — HMAC-SHA256 | 256비트, 16진수 64자 | 감사 로그 사슬 (audit.py) |
| `password-pepper.keys` | 비밀번호 페퍼 | 대칭 비밀키 — HMAC-SHA256, 버전별 여러 개 | 256비트씩, `<버전> <16진수 64자>` 줄 | 비밀번호 해시 앞단 (passwords.py) |
| `secret-store.key` | DB 비밀값 키 | 대칭 암호키 — AES-256-GCM | 256비트, 16진수 64자 | 지도 API 키 등 DB 안 비밀값 · 업로드 파일 암호화 키를 여기서 뽑는다 (secret_store.py · file_store.py) |
| `collab.key` | 동기화 서버 비밀값 | 공유 비밀 (API 인증용 토큰) | 256비트, URL-safe base64 43자 | FastAPI ↔ 동기화 서버 내부 API (collab.py · collab/server.mjs) |
| `tls.crt` · `tls.key` | TLS 인증서 · 키 (RSA) | 비대칭 키쌍 — RSA-2048 + 자체 서명 X.509 (SHA-256) | PEM, 825일 | nginx HTTPS (scripts/board-ctl.sh · scripts/lib/board_ctl_win.py) |
| `tls-mldsa-65.crt` · `tls-mldsa-65.key` | TLS 인증서 · 키 (양자내성) | 비대칭 키쌍 — ML-DSA-65 + 자체 서명 X.509 | PEM, 825일 | 위와 같다. nginx 가 두 인증서를 함께 걸고 ML-DSA 를 지원하는 브라우저에는 이것을, 아니면 RSA 를 내준다 (2026-12-07 요청자 지시, docs/design/03 §2-8) |

앞의 셋은 백업에 들어가지 않고 잃으면 되살릴 수 없다 — scripts/keys.sh 로 따로 보관한다.
뒤의 것들은 없으면 다시 만들어도 된다 (동기화 서버는 재기동, 인증서는 브라우저가 새로 신뢰해야 한다).

TLS 인증서는 기동 스크립트가 부른다:
    python -m app.keygen tls <인증서> <키> <유효일수> <SAN 목록 (DNS:이름,IP:주소,…)>
"""

from __future__ import annotations

import datetime as dt
import ipaddress
import os
import secrets
import sys
from pathlib import Path

KEY_BYTES = 32  # 대칭키 · 공유 비밀 모두 256비트


def audit_hmac_key() -> str:
    """감사 로그 HMAC-SHA256 키 (16진수 64자)."""
    return secrets.token_hex(KEY_BYTES)


def password_pepper() -> bytes:
    """비밀번호 페퍼 한 버전 (32바이트). 파일에는 16진수로 쓴다 (passwords.py)."""
    return secrets.token_bytes(KEY_BYTES)


def secret_store_key() -> str:
    """DB 비밀값 AES-256-GCM 키 (16진수 64자)."""
    return secrets.token_hex(KEY_BYTES)


def collab_secret() -> str:
    """FastAPI ↔ 동기화 서버 공유 비밀 (URL-safe base64 43자)."""
    return secrets.token_urlsafe(KEY_BYTES)


TLS_ALGOS = ("rsa", "mldsa65")


def tls_self_signed(cert: Path, key: Path, days: int, san: list[str], algo: str = "rsa") -> None:
    """자체 서명 서버 인증서 (CN=wiki · SAN · serverAuth · CA:FALSE).

    algo: "rsa" — RSA-2048 · SHA-256 서명, "mldsa65" — ML-DSA-65 (FIPS 204, 양자내성. 해시를 따로 고르지 않는다).
    san: ["DNS:localhost", "IP:127.0.0.1", …]. 키 파일은 권한 600, 인증서는 644 (Windows 는 권한을 무시한다).
    """
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import mldsa, rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    names = []
    for item in san:
        kind, _, value = item.partition(":")
        if kind == "IP":
            names.append(x509.IPAddress(ipaddress.ip_address(value)))
        elif kind == "DNS" and value:
            names.append(x509.DNSName(value))
        else:
            raise ValueError(f"SAN 형식이 아닙니다 (DNS:이름 · IP:주소): {item}")
    if algo not in TLS_ALGOS:
        raise ValueError(f"인증서 방식이 아닙니다 ({' · '.join(TLS_ALGOS)}): {algo}")
    if algo == "rsa":
        private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        digest, key_format = hashes.SHA256(), serialization.PrivateFormat.TraditionalOpenSSL
    else:
        private = mldsa.MLDSA65PrivateKey.generate()
        digest, key_format = None, serialization.PrivateFormat.PKCS8  # ML-DSA 는 PKCS8 로만 저장된다
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "wiki")])
    now = dt.datetime.now(dt.timezone.utc)
    certificate = (
        x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(private.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5)).not_valid_after(now + dt.timedelta(days=days))
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(private, digest)
    )
    key.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # 이미 있으면 덮어쓰지 않는다
    with os.fdopen(fd, "wb") as f:
        f.write(private.private_bytes(serialization.Encoding.PEM, key_format,
                                      serialization.NoEncryption()))
    cert.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    os.chmod(cert, 0o644)


# ---------- 명령 (scripts/keys.sh · keys.bat 의 create, 기동 스크립트의 keydir · ensure-tls 가 부른다) ----------

TLS_PQ_CERT, TLS_PQ_KEY = "tls-mldsa-65.crt", "tls-mldsa-65.key"  # config.py tls_pq_*_path 와 같은 이름
TLS_DAYS = 825  # Apple 기기가 서버 인증서로 받아 주는 최대 유효 기간 (board-ctl 과 같은 값)
KINDS = ("audit", "pepper", "secret", "collab", "tls")
LABEL = {"audit": "감사 로그 키", "pepper": "비밀번호 페퍼", "secret": "DB 비밀값 키",
         "collab": "동기화 서버 비밀값", "tls": "TLS 인증서 · 키"}
# 각 키가 하는 일 — keys create 가 만들 때 함께 찍는다
ROLE = {
    "audit": "감사 로그에 기록마다 HMAC 서명을 이어 붙인다 — 누가 기록을 고치거나 지우면 드러난다. 잃으면 되살릴 수 없다",
    "pepper": "비밀번호 해시에 섞는 서버 비밀값 — DB 가 새어도 비밀번호를 대입해 볼 수 없게 한다. 잃으면 아무도 로그인하지 못한다",
    "secret": "DB 에 넣는 비밀값(지도 API 키 등)과 업로드 파일(이미지 · 첨부 · 타임라인 문서)을 AES-256-GCM 으로 암호화한다. 잃으면 그 값과 모든 업로드 파일을 열 수 없다",
    "collab": "FastAPI 와 동기화 서버(공동 편집)가 서로를 확인하는 내부 통신 비밀값. 없으면 다시 만든다",
    "tls": "브라우저 ↔ nginx 사이 HTTPS 에 쓰는 자체 서명 인증서와 개인키 — RSA-2048 과 양자내성 ML-DSA-65 두 쌍. 없으면 다시 만든다",
}

def default_san() -> list[str]:
    """인증서에 넣을 이름 — localhost · 127.0.0.1 · 이 PC 이름과 주소 · WIKI_TLS_NAMES"""
    import socket

    names = {"DNS:localhost", "IP:127.0.0.1", f"DNS:{socket.gethostname()}"}
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            names.add(f"IP:{info[4][0]}")
    except OSError:
        pass
    for n in filter(None, (x.strip() for x in os.environ.get("WIKI_TLS_NAMES", "").split(","))):
        try:
            ipaddress.ip_address(n)
            names.add(f"IP:{n}")
        except ValueError:
            names.add(f"DNS:{n}")
    return sorted(names)


def locations() -> str:
    """지금 설정으로 정해진 실제 위치 (서버 · keys 가 쓰는 곳과 같다)"""
    from .config import ConfigError, load_settings

    try:
        s = load_settings()
    except ConfigError as e:
        return f"키 위치 설정이 잘못되었습니다: {e}"
    src = "conf/keys.env" if s.keys_file else ("환경변수 WIKI_KEY_DIR" if os.environ.get("WIKI_KEY_DIR") else "기본값")
    rows = [("audit", s.audit_key_path), ("pepper", s.pepper_key_path), ("secret", s.secret_key_path),
            ("collab", s.collab_key_path), ("tls", s.tls_key_path), ("tls", s.tls_pq_key_path)]
    lines = [f"지금 키 폴더 — {s.key_folder} ({src}):"]
    lines += [f"  {'있음' if p.exists() else '없음'}  {k:<7} {p.name}{' · ' + p.with_suffix('.crt').name if k == 'tls' else ''}" for k, p in rows]
    return "\n".join(lines)


def default_out() -> Path:
    """keys create 가 키를 만드는 곳 — scripts/keys/ (.gitignore 로 저장소에서 빠진다).
    서버의 키 폴더에 바로 쓰지 않는다: 서버마다 키를 둘 곳이 다르므로(홈 폴더가 맞지 않는 서버도 있다)
    여기서 만든 뒤 운영자가 정한 키 폴더로 옮긴다"""
    from .config import SOURCE_ROOT

    return SOURCE_ROOT / "scripts" / "keys"


FILES = {"audit": "audit-hmac.key", "pepper": "password-pepper.keys", "secret": "secret-store.key",
         "collab": "collab.key", "tls": "tls.key"}


def create(kinds: list[str], out: Path | None = None) -> int:
    """키를 out(기본 scripts/keys/)에 만든다. 있는 파일은 덮어쓰지 않는다. 끝에 서버의 키 폴더와 옮기는 법을 알려 준다"""
    from . import key_backup, passwords
    from .config import ConfigError, load_settings

    out = out or default_out()
    if os.name == "nt":  # 키를 쓰기 전에 폴더를 이 계정만 — Windows 는 chmod 0700 이 듣지 않아 소스 폴더 권한을 물려받았다 (4차 F9)
        from .winacl import AclError, restrict_dir

        try:
            restrict_dir(out)
        except AclError as e:
            print(f"오류: {e}\n대안: {e.hint}", file=sys.stderr)
            return 1
    for kind in kinds:
        path = out / FILES[kind]
        cert = out / "tls.crt"
        pq_key, pq_cert = out / TLS_PQ_KEY, out / TLS_PQ_CERT
        if path.exists() or (kind == "tls" and (cert.exists() or pq_key.exists() or pq_cert.exists())):
            print(f"있음    {LABEL[kind]:<14} {path} (건너뜀)")
            continue
        if kind == "audit":
            key_backup.write_secret(path, (audit_hmac_key() + "\n").encode())
        elif kind == "pepper":
            passwords.create_keyring(path)
        elif kind == "secret":
            key_backup.write_secret(path, (secret_store_key() + "\n").encode())
        elif kind == "collab":
            key_backup.write_secret(path, collab_secret().encode())
        else:
            san = default_san()
            tls_self_signed(cert, path, TLS_DAYS, san)
            tls_self_signed(pq_cert, pq_key, TLS_DAYS, san, "mldsa65")
            path = f"{path} · {cert} · {pq_key} · {pq_cert}"
        print(f"만듦    {LABEL[kind]:<14} {path}")
        print(f"        {ROLE[kind]}")
    try:
        s = load_settings()
        where = f"{s.key_folder}" + (" (conf/keys.env)" if s.keys_file else
                                      " (환경변수 WIKI_KEY_DIR)" if os.environ.get("WIKI_KEY_DIR") else " (기본값)")
        has_db = s.db_path.exists()
    except ConfigError as e:
        where, has_db = f"(설정 오류: {e})", False
    print(f"""
서버가 쓰는 키 폴더: {where}
  기본값은 ~/.config/wiki-bulletin-board/ — 서버에 맞는 곳으로 바꾸려면 conf/keys.env 에 WIKI_KEY_DIR=<폴더>
  (소스 · 데이터 · 백업 폴더 안은 안 된다. 예: /srv/wiki-keys · %USERPROFILE%\\wiki-keys
   Windows 에서 드라이브 바로 아래(D:\\wiki-keys 등)는 다른 계정도 읽을 수 있다 — 기동 스크립트가 권한을 좁히지만 사용자 폴더 아래를 권한다)
쓰려면: 위 파일들을 그 키 폴더로 옮기고 서버를 시작한다. 옮긴 뒤 {out} 는 지운다""")
    if has_db:  # 위 안내와 순서가 섞이지 않게 같은 stdout 으로
        print("주의: 이 서버에는 이미 DB 가 있다 — audit · pepper · secret 을 새 키로 바꾸면 "
              "기존 감사 로그 · 비밀번호 · 비밀값을 확인할 수 없다. 잃은 키는 keys import 로 되살린다")
    return 0


def ensure_tls(days: int, san: list[str]) -> int:
    """기동 스크립트용 — 키 폴더에 인증서가 없으면 만든다. RSA 쌍과 ML-DSA-65 쌍을 따로 본다 (모드에 따라 한쪽만).

    RSA 쌍이 없으면 옛 위치(데이터 폴더 tls/wiki.*)에서 옮기거나 새로 만든다.
    옛 인증서를 옮기는 이유: 새로 만들면 브라우저 · 다른 PC 에 신뢰 등록한 인증서가 쓸모없어진다 (2026-11-29 키 폴더로 모음).
    ML-DSA 쌍은 2026-12-07 에 더했다 — 이미 RSA 쌍이 있는 서버도 다음 기동에 ML-DSA 쌍만 새로 생긴다.
    """
    import shutil

    from .config import load_settings

    s = load_settings()
    # 모드(WIKI_TLS_CERT_MODE, config.py TLS_CERT_MODES)가 쓰는 쌍만 만든다. 쓰지 않는 쌍은 있어도 건드리지 않는다
    pairs = []
    if s.tls_cert_mode in ("both", "rsa"):
        pairs.append(("rsa", s.tls_cert_path, s.tls_key_path))
    if s.tls_cert_mode in ("both", "mldsa"):
        pairs.append(("mldsa65", s.tls_pq_cert_path, s.tls_pq_key_path))
    for _, cert, key in pairs:
        if (cert.exists() or key.exists()) and not (cert.is_file() and key.is_file()):
            print(f"인증서 · 키 중 하나만 있습니다: {cert} · {key}. 둘 다 치우거나 짝을 맞추세요", file=sys.stderr)
            return 1
    for algo, cert, key in pairs:
        if cert.is_file() and key.is_file():
            continue
        # 옛 이름(2026-12-17 전, tls-mldsa.*) — 이름에 매개변수 집합(-65)을 붙였다. 다시 만들지 않고 옮긴다 (신뢰 등록한 PC 가 그대로 쓰게)
        old_pq_cert, old_pq_key = cert.with_name("tls-mldsa.crt"), key.with_name("tls-mldsa.key")
        if algo == "mldsa65" and old_pq_cert.is_file() and old_pq_key.is_file() and not (cert.exists() or key.exists()):
            old_pq_key.rename(key)
            old_pq_cert.rename(cert)
            print(f"인증서 이름을 바꿨습니다: {old_pq_cert.name} → {cert.name}")
            continue
        old_cert, old_key = s.data_dir / "tls" / "wiki.crt", s.data_dir / "tls" / "wiki.key"
        if algo == "rsa" and old_cert.is_file() and old_key.is_file():
            cert.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(old_key, key)
            shutil.move(old_cert, cert)
            print(f"인증서를 키 폴더로 옮겼습니다: {old_cert.parent} → {cert.parent}")
            continue
        tls_self_signed(cert, key, days, san, algo)
        label = "RSA-2048" if algo == "rsa" else "ML-DSA-65 (양자내성)"
        print(f"자체 서명 인증서를 만들었습니다 — {label}: {cert} ({','.join(san)})")
    return 0


def main(argv: list[str]) -> int:
    args = argv[1:]
    if args == ["keydir"]:  # 기동 스크립트용 — 키 폴더 경로 한 줄 (설정 오류면 종료코드 1)
        from .config import ConfigError, load_settings

        try:
            print(load_settings().key_folder)
            return 0
        except ConfigError as e:
            print(f"설정 오류: {e}", file=sys.stderr)
            return 1
    if len(args) == 3 and args[0] == "ensure-tls":  # 기동 스크립트용 (board-ctl.sh · board_ctl_win.py)
        return ensure_tls(int(args[1]), [x for x in args[2].split(",") if x])
    if len(args) == 5 and args[0] == "tls":  # 기동 스크립트용 (board-ctl.sh · board_ctl_win.py)
        cert, key, days, san = Path(args[1]), Path(args[2]), int(args[3]), [x for x in args[4].split(",") if x]
        if cert.exists() or key.exists():
            print(f"이미 있어 만들지 않습니다: {cert} · {key}", file=sys.stderr)
            return 1
        tls_self_signed(cert, key, days, san)
        print(f"자체 서명 인증서를 만들었습니다: {cert} ({','.join(san)})")
        return 0
    if args[:1] == ["create"]:  # keys create <종류…> — 사용법은 scripts/lib/keys_usage.py 가 찍는다
        args = args[1:]
        kinds = list(KINDS) if args == ["all"] else args
        bad = [k for k in kinds if k not in KINDS]
        if not kinds or bad:
            what = f"알 수 없는 종류: {' '.join(bad)}" if bad else "만들 종류를 정하세요"
            print(f"{what} (all · {' · '.join(KINDS)})", file=sys.stderr)
            return 1
        from .config import ConfigError

        try:
            return create(list(dict.fromkeys(kinds)))
        except ConfigError as e:
            print(f"설정 오류: {e}", file=sys.stderr)
            return 1
    print(r"사용법: scripts/keys.sh help (Windows scripts\keys.bat help)", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
