"""SQLite 연결 · 트랜잭션 · 스키마 (docs/design/03. 아키텍처.md §6, docs/design/04. 데이터 모델.md)."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path
from typing import Iterator

MIGRATIONS = ["schema_001.sql", "schema_002.sql", "schema_003.sql", "schema_004.sql", "schema_005.sql", "schema_006.sql", "schema_007.sql", "schema_008.sql", "schema_009.sql", "schema_010.sql", "schema_011.sql", "schema_012.sql", "schema_013.sql", "schema_014.sql", "schema_015.sql", "schema_016.sql", "schema_017.sql", "schema_018.sql", "schema_019.sql", "schema_020.sql", "schema_021.sql", "schema_022.sql", "schema_023.sql", "schema_024.sql", "schema_025.sql", "schema_026.sql", "schema_027.sql", "schema_028.sql", "schema_029.sql", "schema_030.sql", "schema_031.sql", "schema_032.sql", "schema_033.sql", "schema_034.sql", "schema_035.sql", "schema_036.sql", "schema_037.sql", "schema_038.sql", "schema_039.sql", "schema_040.sql", "schema_041.sql", "schema_042.sql", "schema_043.sql", "schema_044.sql", "schema_045.sql", "schema_046.sql", "schema_047.sql", "schema_048.sql", "schema_049.sql", "schema_050.sql", "schema_051.sql", "schema_052.sql", "schema_053.sql", "schema_054.sql", "schema_055.sql", "schema_056.sql", "schema_057.sql", "schema_058.sql"]


def connect(path: Path) -> sqlite3.Connection:
    # isolation_level=None: 트랜잭션은 tx() 로만 명시적으로 연다
    conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


# 트랜잭션이 끝난 뒤 부를 함수 — fn(conn, committed). 감사 로그 닻(audit.py)이 쓴다.
# 끝난 뒤에 부르는 까닭: 되돌려진(ROLLBACK) 감사 행을 닻으로 적으면 없는 행을 가리켜 '잘림' 으로 잘못 본다
AFTER_TX: list = []


@contextmanager
def tx(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """쓰기 트랜잭션. 전부 되거나 전부 안 된다."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        for fn in AFTER_TX:
            fn(conn, False)
        raise
    else:
        conn.execute("COMMIT")
        for fn in AFTER_TX:
            fn(conn, True)


def migrate(path: Path) -> int:
    """아직 적용하지 않은 스키마 파일을 순서대로 적용하고 현재 버전을 돌려준다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        for i, name in enumerate(MIGRATIONS, start=1):
            if i <= version:
                continue
            sql = resources.files("app").joinpath(name).read_text(encoding="utf-8")
            conn.executescript(f"BEGIN IMMEDIATE;\n{sql}\nPRAGMA user_version = {i};\nCOMMIT;")
            version = i
        return version
    finally:
        conn.close()


def iso(dt: datetime) -> str:
    """UTC ISO-8601 (docs/design/04 §2-1)."""
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
