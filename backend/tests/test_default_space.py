"""처음 띄울 때 기본 스페이스가 없다 (schema_021, 2026-11-20 요청자 지시)."""
from __future__ import annotations

from app import db
from app.db import connect, migrate


def _spaces(path):
    conn = connect(path)
    try:
        return [tuple(r) for r in conn.execute("SELECT id, name FROM projects")]
    finally:
        conn.close()


def _migrate_to(path, n):
    """앞의 n 개만 적용한다 (이미 쓰던 서버 흉내)."""
    full = db.MIGRATIONS
    db.MIGRATIONS = full[:n]
    try:
        migrate(path)
    finally:
        db.MIGRATIONS = full


def test_fresh_server_has_no_space(tmp_path):
    path = tmp_path / "w.sqlite3"
    migrate(path)
    assert _spaces(path) == []


def test_default_space_with_pages_is_kept(tmp_path):
    path = tmp_path / "w.sqlite3"
    _migrate_to(path, 20)
    conn = connect(path)
    conn.execute("INSERT INTO users (id, login_id, display_name, role, password_hash, created_at) "
                 "VALUES (1, 'kim', 'kim', 'primary-owner', 'x', '2026-11-12T00:00:00Z')")
    conn.execute("INSERT INTO pages (position, title, project_id, author_id, updated_by, created_at, updated_at) "
                 "VALUES (0, 'p', 1, 1, 1, '2026-11-12T00:00:00Z', '2026-11-12T00:00:00Z')")
    conn.close()
    migrate(path)
    assert _spaces(path) == [(1, "기본")]


def test_empty_default_space_is_removed_with_its_rows(tmp_path):
    path = tmp_path / "w.sqlite3"
    _migrate_to(path, 20)
    conn = connect(path)
    conn.execute("INSERT INTO project_labels (project_id, label) VALUES (1, 'x')")
    conn.close()
    migrate(path)
    assert _spaces(path) == []
    conn = connect(path)
    assert conn.execute("SELECT count(*) FROM project_labels").fetchone()[0] == 0
    conn.close()


def test_renamed_empty_space_is_kept(tmp_path):
    path = tmp_path / "w.sqlite3"
    _migrate_to(path, 20)
    conn = connect(path)
    conn.execute("UPDATE projects SET name = '운영' WHERE id = 1")
    conn.close()
    migrate(path)
    assert _spaces(path) == [(1, "운영")]
