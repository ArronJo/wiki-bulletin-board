"""실행 설정 — 데이터 위치 (docs/design/03. 아키텍처.md §9)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# backend/app/config.py → parents[2] = 저장소 루트
SOURCE_ROOT = Path(__file__).resolve().parents[2]


def _policy():
    from . import policy
    return policy


from .branding import Branding, from_env as branding_from_env

class ConfigError(RuntimeError):
    """설정이 규칙을 어겨 기동할 수 없을 때."""


@dataclass(frozen=True)
class Settings:
    source_root: Path
    data_dir: Path
    backup_dir: Path
    cookie_secure: bool = True
    allowed_origins: frozenset[str] = frozenset()
    jobs_enabled: bool = True
    key_dir: Path | None = None  # 키 폴더 (WIKI_KEY_DIR). load_settings 가 데이터 폴더 밖 기본값을 채운다 (03 §9-5)
    keys_file: Path | None = None  # 키 폴더를 읽은 설정 파일 (conf/keys.env). 없거나 비었으면 None
    collab_port: int = 8310  # 공동 편집 동기화 서버 (collab/server.mjs). 127.0.0.1 전용
    collab_sock: str | None = None  # 동기화 서버의 유닉스 소켓 (WIKI_COLLAB_SOCK, macOS · Linux). 있으면 포트 대신 쓴다 (4차 F3)
    ca_file: Path | None = None  # 링크 미리보기가 외부 https 를 확인할 인증 기관(CA) 묶음 (WIKI_CA_FILE). 없으면 link_preview.configure 가 고른다
    branding: Branding = field(default_factory=Branding)  # 로그인 화면 회사 이름 · 로고 (FR-164, WIKI_BRAND_*)
    tls_cert_mode: str = "mldsa"  # 서버 인증서 모드 (WIKI_TLS_CERT_MODE) — TLS_CERT_MODES, 03 §2-8
    request_guard_ms: int = field(default_factory=lambda: _policy().REQUEST_GUARD_WINDOW_MS)  # 0 이면 끈다 (시험용)

    # 키는 모두 키 폴더 하나에 고정 이름으로 둔다 (종류 · 만드는 곳: backend/app/keygen.py).
    # Settings 를 직접 만드는 시험은 key_dir 를 비우므로 그때는 데이터 폴더 keys/ 를 쓴다
    @property
    def key_folder(self) -> Path:
        return self.key_dir or self.data_dir / "keys"

    @property
    def audit_key_path(self) -> Path:
        return self.key_folder / "audit-hmac.key"

    @property
    def audit_anchor_path(self) -> Path:
        """감사 로그 마지막 행의 번호 · 해시(닻). 끝부분을 잘라낸 것을 찾는다 (audit.py, 보안 점검 L3). 키가 아니다"""
        return self.key_folder / "audit-anchor.json"

    @property
    def pepper_key_path(self) -> Path:
        return self.key_folder / "password-pepper.keys"

    @property
    def secret_key_path(self) -> Path:
        return self.key_folder / "secret-store.key"

    @property
    def collab_key_path(self) -> Path:
        """FastAPI 와 동기화 서버가 서로를 확인하는 비밀값 (03 §10). 기동 때 없으면 만든다."""
        return self.key_folder / "collab.key"

    @property
    def tls_cert_path(self) -> Path:
        """자체 서명 인증서 (기동 스크립트가 없으면 만든다). 기관 인증서를 쓰려면 이 파일과 tls.key 를 바꿔 넣는다"""
        return self.key_folder / "tls.crt"

    @property
    def tls_key_path(self) -> Path:
        return self.key_folder / "tls.key"

    @property
    def tls_pq_cert_path(self) -> Path:
        """양자내성(ML-DSA-65) 자체 서명 인증서. nginx 가 RSA 인증서와 함께 걸고 브라우저에 맞는 것을 내준다 (03 §2-8)"""
        return self.key_folder / "tls-mldsa.crt"

    @property
    def tls_pq_key_path(self) -> Path:
        return self.key_folder / "tls-mldsa.key"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "db" / "wiki.sqlite3"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"


def _resolve(raw: str | None, default: Path) -> Path:
    return (Path(raw).expanduser() if raw else default).resolve()


def _ensure_outside_source(name: str, path: Path, source_root: Path) -> None:
    # §9-2: 데이터가 소스 폴더 안에 있으면 기동을 멈춘다
    if path == source_root or path.is_relative_to(source_root):
        raise ConfigError(
            f"{name} 가 소스 폴더 안에 있습니다: {path} (소스: {source_root}). "
            "소스 폴더 밖 경로를 지정하세요."
        )


# 키 폴더 설정 파일 (conf/keys.env). 서버 · 비상 복구 CLI · 백업 · 키 백업 · keygen · 기동 스크립트가 모두
# load_settings 를 거치므로 이 파일 하나로 키 위치가 맞춰진다. 예시: conf/keys.env.example
# 우선순위: 환경변수 WIKI_KEY_DIR > 이 파일 > 기본값 ~/.config/wiki-bulletin-board/
KEY_VARS = ("WIKI_KEY_DIR",)
# 서버 인증서 모드 (WIKI_TLS_CERT_MODE, 2026-12-07 요청자 지시). 기동 스크립트(board-ctl.sh · board_ctl_win.py)도 같은 값을 쓴다
#   mldsa — ML-DSA 만 (기본, 2026-12-07 요청자 지시). ML-DSA 를 지원하지 않는 브라우저는 접속하지 못한다
#   both  — RSA-2048 + ML-DSA-65 함께. nginx 가 브라우저가 지원하는 쪽을 준다
#   rsa   — RSA 만. 기관 인증서(tls.crt)를 넣었을 때
TLS_CERT_MODES = ("mldsa", "both", "rsa")
# 2026-11-29 에 없앤 변수. 남아 있으면 무시하지 않고 멈춘다 — 무시하면 다른 곳에 새 키가 생긴다
OLD_KEY_VARS = ("WIKI_AUDIT_KEY_FILE", "WIKI_PEPPER_KEY_FILE", "WIKI_SECRET_KEY_FILE", "WIKI_KEYS_FILE",
                "WIKI_TLS_CERT", "WIKI_TLS_KEY")


def _old_var_error(name: str, where: str) -> ConfigError:
    return ConfigError(f"{where}{name} 는 없어졌습니다. 키는 모두 키 폴더 하나에 둡니다 — "
                       "WIKI_KEY_DIR=<폴더> 로 바꾸세요 (파일 이름은 고정: docs/06. 운영.md §3)")


def read_keys_file(path: Path) -> dict[str, str]:
    """이름=값 · 따옴표 · # 주석만 받는다 (bash 처럼 $ 를 펼치지 않는다). 모르는 이름 · 상대 경로는 오류"""
    out: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError as exc:
        raise ConfigError(f"키 폴더 설정 파일을 읽지 못했습니다: {path} ({exc})") from exc
    for no, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        name, sep, value = line.removeprefix("export ").partition("=")
        name, value = name.strip(), value.strip()
        where = f"{path} {no}번째 줄: "
        if name in OLD_KEY_VARS:
            raise _old_var_error(name, where)
        if not sep or name not in KEY_VARS:
            raise ConfigError(f"{where}받는 이름은 WIKI_KEY_DIR 하나입니다: {raw}")
        if value[:1] in ("'", '"'):
            if len(value) < 2 or value[-1] != value[0]:
                raise ConfigError(f"{where}따옴표가 닫히지 않았습니다: {raw}")
            value = value[1:-1]
        if "$" in value or "`" in value:
            raise ConfigError(f"{where}$ · ` 펼치기는 받지 않습니다. 경로를 그대로 적으세요: {raw}")
        if value and not Path(value).expanduser().is_absolute():
            raise ConfigError(f"{where}절대 경로(또는 ~ 로 시작)여야 합니다: {raw}")
        out[name] = value
    return out


def load_settings(env: dict[str, str] | None = None, source_root: Path = SOURCE_ROOT) -> Settings:
    env = os.environ if env is None else env
    source_root = source_root.resolve()
    for name in OLD_KEY_VARS:
        if env.get(name):
            raise _old_var_error(name, "환경변수 ")
    keys_env = source_root / "conf" / "keys.env"
    from_file = read_keys_file(keys_env) if keys_env.is_file() else {}
    default_data = source_root.parent / f"{source_root.name}-data"

    data_dir = _resolve(env.get("WIKI_DATA_DIR"), default_data)
    backup_dir = _resolve(env.get("WIKI_BACKUP_DIR"), data_dir / "backups")

    _ensure_outside_source("WIKI_DATA_DIR", data_dir, source_root)
    _ensure_outside_source("WIKI_BACKUP_DIR", backup_dir, source_root)
    # 키 폴더 (03 §7-3 · 9-5). 기본은 데이터 폴더 밖 — 데이터 폴더나 백업을 통째로 가진 사람이 키까지 갖지 않게
    home = Path(env.get("HOME") or Path.home())
    key_dir = _resolve(env.get("WIKI_KEY_DIR") or from_file.get("WIKI_KEY_DIR"),
                       home / ".config" / "wiki-bulletin-board")
    _ensure_outside_source("WIKI_KEY_DIR", key_dir, source_root)
    if key_dir.is_relative_to(data_dir) or key_dir.is_relative_to(backup_dir):
        raise ConfigError(f"키 폴더를 데이터 · 백업 폴더 안에 둘 수 없습니다: {key_dir} (03 §9-5)")
    keys_file = keys_env if from_file.get("WIKI_KEY_DIR") else None

    # 쿠키 Secure 속성 (03 §3-2). HTTPS 가 없는 시험 환경에서만 0 으로 끈다
    cookie_secure = env.get("WIKI_COOKIE_SECURE", "1") != "0"
    allowed = frozenset(
        o.strip().rstrip("/") for o in env.get("WIKI_ALLOWED_ORIGINS", "").split(",") if o.strip()
    )
    # 백업 주기 · 보관은 시스템 설정으로 옮겼다 (2026-12-04, backup_policy.py). 예전 값이 남아 있으면 조용히 무시하지 않고 알린다
    gone = [k for k in ("WIKI_BACKUP_INTERVAL_MINUTES", "WIKI_BACKUP_RETENTION_DAYS") if env.get(k)]
    if gone:
        raise ConfigError(f"{' · '.join(gone)} 는 더 이상 쓰지 않습니다. 관리 → 시스템 설정의 'DB 백업' 에서 정합니다. "
                          "설정 파일(conf/*.env)이나 환경변수에서 지우고 다시 시작하세요.")
    if env.get("WIKI_TLS_PQ"):  # 2026-12-07 하루만 쓰고 모드로 바꿨다. 무시하면 생각과 다른 인증서가 걸린다
        raise ConfigError("WIKI_TLS_PQ 는 없어졌습니다. WIKI_TLS_CERT_MODE 로 바꾸세요 — 예전 WIKI_TLS_PQ=0 은 WIKI_TLS_CERT_MODE=rsa, "
                          "1 은 WIKI_TLS_CERT_MODE=both (값: mldsa · both · rsa)")
    # ML-DSA · ml-dsa · ml_dsa 처럼 써도 mldsa 로 읽는다 (기동 스크립트도 같은 규칙으로 줄인다)
    tls_cert_mode = env.get("WIKI_TLS_CERT_MODE", "mldsa").strip().lower().replace("-", "").replace("_", "") or "mldsa"
    if tls_cert_mode not in TLS_CERT_MODES:
        raise ConfigError(f"WIKI_TLS_CERT_MODE 값은 {' · '.join(TLS_CERT_MODES)} 중 하나여야 합니다: {env.get('WIKI_TLS_CERT_MODE')}")
    try:
        collab_port = int(env.get("WIKI_COLLAB_PORT", "8310"))
    except ValueError as exc:
        raise ConfigError("WIKI_COLLAB_PORT 는 정수여야 합니다.") from exc
    return Settings(
        source_root=source_root, data_dir=data_dir, backup_dir=backup_dir,
        cookie_secure=cookie_secure, allowed_origins=allowed,
        key_dir=key_dir, keys_file=keys_file,
        collab_port=collab_port, collab_sock=env.get("WIKI_COLLAB_SOCK") or None, tls_cert_mode=tls_cert_mode,
        ca_file=_resolve(env.get("WIKI_CA_FILE"), None) if env.get("WIKI_CA_FILE") else None,
        branding=branding_from_env(env, ConfigError),
    )
