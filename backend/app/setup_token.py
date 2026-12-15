"""최초 등록 토큰 (FR-73~79).

토큰 값은 서버 콘솔(표준 출력)에만 찍는다. 앱 로그 파일 · 감사 로그 · API 응답에는 남기지 않는다.
DB 에는 SHA-256 만 둔다.
"""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
import sys
from datetime import datetime
from typing import Callable

from . import audit
from .db import iso, parse_iso, tx
from .policy import (
    SETUP_TOKEN_ALPHABET,
    SETUP_TOKEN_LENGTH,
    SETUP_TOKEN_MAX_FAILURES,
    SETUP_TOKEN_TTL,
)

Console = Callable[[str], None]


def stdout_console(text: str) -> None:
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


def normalize(token: str) -> str:
    return token.replace("-", "").replace(" ", "").upper()


def _hash(token: str) -> str:
    return hashlib.sha256(normalize(token).encode("ascii", "ignore")).hexdigest()


def _format(raw: str) -> str:
    return "-".join(raw[i : i + 4] for i in range(0, len(raw), 4))


def needs_setup(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0


def active_token(conn: sqlite3.Connection, now: datetime) -> sqlite3.Row | None:
    return conn.execute(
        """SELECT * FROM setup_tokens
           WHERE used_at IS NULL AND revoked_at IS NULL AND expires_at > ?
           ORDER BY id DESC LIMIT 1""",
        (iso(now),),
    ).fetchone()


def ensure_token(conn: sqlite3.Connection, now: datetime, console: Console) -> datetime | None:
    """사용자가 없고 유효한 토큰이 없으면 새로 발급해 콘솔에 찍는다. 유효 토큰의 만료 시각을 돌려준다."""
    with tx(conn):
        if not needs_setup(conn):
            return None
        row = active_token(conn, now)
        if row:
            return parse_iso(row["expires_at"])
        raw = "".join(secrets.choice(SETUP_TOKEN_ALPHABET) for _ in range(SETUP_TOKEN_LENGTH))
        expires = now + SETUP_TOKEN_TTL
        cur = conn.execute(
            "INSERT INTO setup_tokens (token_hash, issued_at, expires_at) VALUES (?, ?, ?)",
            (_hash(raw), iso(now), iso(expires)),
        )
        audit.append(conn, at=now, action="setup.token_issue", target_type="setup_token",
                     target_id=cur.lastrowid, detail={"expires_at": iso(expires)})
    console(
        "\n"
        "==================== 최초 등록 토큰 ====================\n"
        f"  토큰     : {_format(raw)}\n"
        f"  만료(UTC): {iso(expires)}\n"
        "  화면의 최초 설정 팝업에 입력하세요.\n"
        "========================================================"
    )
    return expires


def check_and_consume(conn: sqlite3.Connection, token: str, now: datetime, ip: str | None) -> str:
    """쓰기 트랜잭션 안에서 부른다. 'ok' · 'invalid' · 'no_token' 중 하나.

    'ok' 면 토큰을 사용 처리한다. 틀리면 실패 횟수를 올리고, 상한에 닿으면 폐기한다 (FR-76).
    """
    row = active_token(conn, now)
    if row is None:
        return "no_token"
    if secrets.compare_digest(row["token_hash"], _hash(token)):
        conn.execute("UPDATE setup_tokens SET used_at = ? WHERE id = ?", (iso(now), row["id"]))
        return "ok"
    failed = row["failed_count"] + 1
    revoke = failed >= SETUP_TOKEN_MAX_FAILURES
    conn.execute(
        "UPDATE setup_tokens SET failed_count = ?, revoked_at = ? WHERE id = ?",
        (failed, iso(now) if revoke else None, row["id"]),
    )
    audit.append(conn, at=now, action="setup.token_fail", target_type="setup_token",
                 target_id=row["id"], detail={"failed_count": failed}, client_ip=ip)
    if revoke:
        audit.append(conn, at=now, action="setup.token_revoke", target_type="setup_token",
                     target_id=row["id"], detail={"reason": "too_many_failures"}, client_ip=ip)
    return "invalid"
