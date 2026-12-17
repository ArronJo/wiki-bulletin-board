"""기동 시 확인 (docs/design/07. 패키지.md §4).

필수 구성요소가 없으면 대체 구현으로 내려가지 않고 기동을 멈춘다.
"""

from __future__ import annotations

import importlib.metadata
import logging
import sqlite3

log = logging.getLogger("wiki.startup")


class StartupCheckError(RuntimeError):
    """필수 구성요소가 없어 기동할 수 없을 때."""


def _package_version(dist: str, module: str) -> str:
    try:
        __import__(module)
    except ImportError as exc:
        raise StartupCheckError(f"필수 패키지 {dist} 를 불러올 수 없습니다: {exc}") from exc
    return importlib.metadata.version(dist)


def _check_sqlite_trigram() -> str:
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("CREATE VIRTUAL TABLE t USING fts5(body, tokenize='trigram')")
    except sqlite3.OperationalError as exc:
        raise StartupCheckError(
            f"SQLite {sqlite3.sqlite_version} 에서 FTS5 trigram 을 쓸 수 없습니다: {exc}"
        ) from exc
    finally:
        conn.close()
    return sqlite3.sqlite_version


def _check_password_transport() -> str:
    """비밀번호 봉투(FR-134)가 실제로 열리는지 — ML-KEM 을 못 쓰는 cryptography · OpenSSL 이면 기동하지 않는다."""
    _package_version("cryptography", "cryptography")
    try:
        from cryptography.hazmat.primitives.asymmetric import mlkem
        key = mlkem.MLKEM1024PrivateKey.generate()
        shared, ct = key.public_key().encapsulate()
        ok = key.decapsulate(ct) == shared
    except Exception as exc:  # UnsupportedAlgorithm 등
        raise StartupCheckError(f"ML-KEM-1024 을 쓸 수 없습니다: {exc}") from exc
    if not ok:
        raise StartupCheckError("ML-KEM-1024 자체 확인 실패")
    from .password_transport import describe
    return describe()


def run_startup_checks() -> dict[str, str]:
    """확인 결과를 돌려주고 한 줄씩 로그에 찍는다. 실패하면 StartupCheckError."""
    # 임시 비밀번호 발급이 규칙을 만족하는지 (FR-64). 길이 설정이 규칙과 어긋나면 여기서 멈춘다
    from .passwords import generate_temp_password
    try:
        generate_temp_password()
    except RuntimeError as exc:
        raise StartupCheckError(str(exc)) from exc

    result = {
        "password_hash": f"argon2-cffi {_package_version('argon2-cffi', 'argon2')} (Argon2id + HMAC-SHA256 페퍼, FR-135)",
        "image_check": f"pillow {_package_version('pillow', 'PIL')}",
        "sqlite": f"{_check_sqlite_trigram()} (fts5 trigram ok)",
        "password_transport": _check_password_transport(),
    }
    for key, value in result.items():
        log.info("startup check %s = %s", key, value)
    return result
