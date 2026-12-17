"""감사 로그 HMAC 사슬 (docs/design/03. 아키텍처.md §7-3)."""
from __future__ import annotations

import hashlib
import json
import stat
from dataclasses import replace
from datetime import datetime, timezone

import pytest

from app import audit
from app.config import ConfigError, load_settings
from app.db import connect, migrate, tx

AT = datetime(2026, 11, 13, tzinfo=timezone.utc)


@pytest.fixture
def settings(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    s = replace(load_settings(env={"WIKI_DATA_DIR": str(tmp_path / "data"),
                                   "WIKI_KEY_DIR": str(tmp_path / "keys")}, source_root=src),
                jobs_enabled=False)
    migrate(s.db_path)
    return s


def _conn(s):
    return connect(s.db_path)


def _legacy_rows(conn, n):
    """HMAC 도입 전 방식(키 없는 sha256)으로 행을 넣는다."""
    prev = audit.GENESIS
    for i in range(n):
        fields = {"at": "2026-11-12T00:00:00Z", "actor_user_id": None, "actor_login_id": None, "action": f"old.{i}",
                  "target_type": None, "target_id": None, "detail_json": None, "client_ip": None}
        h = hashlib.sha256((prev + json.dumps(fields, ensure_ascii=False, sort_keys=True,
                                              separators=(",", ":"))).encode()).hexdigest()
        conn.execute("""INSERT INTO audit_logs (at, action, prev_hash, hash) VALUES (?, ?, ?, ?)""",
                     (fields["at"], fields["action"], prev, h))
        prev = h


def test_fresh_start_creates_private_key(settings):
    conn = _conn(settings)
    line = audit.prepare(settings, conn, AT)
    assert "새로 만듦" in line and "chain ok" in line
    mode = stat.S_IMODE(settings.audit_key_path.stat().st_mode)
    assert mode == 0o600
    assert stat.S_IMODE(settings.audit_key_path.parent.stat().st_mode) == 0o700
    conn.close()


def test_recomputed_chain_without_key_is_detected(settings):
    """DB 파일만 고칠 수 있는 사람이 키 없는 해시로 사슬을 통째로 다시 만들면 드러난다."""
    conn = _conn(settings)
    audit.prepare(settings, conn, AT)
    with tx(conn):
        for i in range(3):
            audit.append(conn, at=AT, action=f"a.{i}")
    assert audit.verify_chain(conn) is None
    conn.execute("DROP TRIGGER audit_logs_no_update")
    prev = audit.GENESIS
    for r in conn.execute("SELECT * FROM audit_logs ORDER BY id").fetchall():
        fields = {k: r[k] for k in audit._FIELDS}
        if r["action"] == "a.1":
            fields["action"] = "forged"
        h = hashlib.sha256((prev + audit._body(fields)).encode()).hexdigest()
        conn.execute("UPDATE audit_logs SET action = ?, prev_hash = ?, hash = ? WHERE id = ?",
                     (fields["action"], prev, h, r["id"]))
        prev = h
    assert audit.verify_chain(conn) == 1
    conn.close()


def _truncate(conn, n):
    """DB 파일에 쓸 수 있는 사람이 마지막 n 행을 잘라낸다 (트리거도 지울 수 있다)."""
    conn.execute("DROP TRIGGER audit_logs_no_delete")
    conn.execute("DELETE FROM audit_logs WHERE id IN (SELECT id FROM audit_logs ORDER BY id DESC LIMIT ?)", (n,))


def test_anchor_follows_committed_rows_only(settings):
    """닻은 커밋된 마지막 행을 가리킨다. 되돌려진 행으로는 옮기지 않는다 (L3)"""
    conn = _conn(settings)
    audit.prepare(settings, conn, AT)
    with tx(conn):
        for i in range(3):
            audit.append(conn, at=AT, action=f"a.{i}")
    last = conn.execute("SELECT id, hash FROM audit_logs ORDER BY id DESC LIMIT 1").fetchone()
    assert json.loads(settings.audit_anchor_path.read_text()) == {"id": last["id"], "hash": last["hash"]}
    assert stat.S_IMODE(settings.audit_anchor_path.stat().st_mode) == 0o600
    with pytest.raises(RuntimeError):
        with tx(conn):
            audit.append(conn, at=AT, action="rolled.back")
            raise RuntimeError
    assert json.loads(settings.audit_anchor_path.read_text())["id"] == last["id"]
    assert audit.anchor_state(conn) == "ok"
    conn.close()


def test_truncated_tail_is_detected_and_recorded(settings):
    """마지막 행을 잘라내면 사슬은 멀쩡해도 닻이 잡는다. 기동 때 감사 로그에 남기고, 새 행이 증거를 덮지 않는다"""
    conn = _conn(settings)
    audit.prepare(settings, conn, AT)
    with tx(conn):
        for i in range(5):
            audit.append(conn, at=AT, action=f"a.{i}")
    _truncate(conn, 2)
    assert audit.verify_chain(conn) is None  # 사슬만으로는 모른다
    assert audit.anchor_state(conn) == "mismatch"
    with tx(conn):
        audit.append(conn, at=AT, action="after.cut")  # 잘린 뒤의 새 행이 닻을 옮겨 증거를 지우지 않는다
    assert audit.anchor_state(conn) == "mismatch"
    assert audit.check_anchor(conn, AT) == "mismatch"
    last = conn.execute("SELECT action, detail_json FROM audit_logs ORDER BY id DESC LIMIT 1").fetchone()
    assert last["action"] == "audit.anchor_mismatch"
    assert json.loads(last["detail_json"]) == {"anchor_id": 5, "db_last_id": 4}
    assert audit.anchor_state(conn) == "ok"  # 기록을 남긴 뒤 닻은 지금 끝으로 맞춰진다
    conn.close()


def test_anchor_written_on_first_start_and_reset_on_restore(settings):
    conn = _conn(settings)
    audit.prepare(settings, conn, AT)
    with tx(conn):
        audit.append(conn, at=AT, action="a")
    settings.audit_anchor_path.unlink()
    assert audit.check_anchor(conn, AT) == "missing"
    assert audit.anchor_state(conn) == "ok"
    _truncate(conn, 1)  # 옛 백업으로 바꾼 것과 같다
    with tx(conn):
        audit.append(conn, at=AT, action="b")
    audit.reset_anchor(conn)  # 복원(db_backup.import_db)은 일부러 바꾼 것이라 닻을 맞춘다
    assert audit.anchor_state(conn) == "ok"
    conn.close()


def test_legacy_chain_is_converted_once(settings):
    conn = _conn(settings)
    _legacy_rows(conn, 4)
    audit.prepare(settings, conn, AT)
    assert audit.verify_chain(conn) is None
    last = conn.execute("SELECT action, detail_json FROM audit_logs ORDER BY id DESC LIMIT 1").fetchone()
    assert last["action"] == "audit.rekey" and json.loads(last["detail_json"])["rows"] == 4
    with pytest.raises(Exception):
        conn.execute("UPDATE audit_logs SET action = 'x' WHERE id = 1")  # 트리거가 다시 걸렸다
    conn.close()
    conn = _conn(settings)  # 다시 띄워도 같은 키로 이어진다
    assert "새로 만듦" not in audit.prepare(settings, conn, AT)
    conn.close()


def test_broken_legacy_chain_is_not_laundered(settings):
    conn = _conn(settings)
    _legacy_rows(conn, 3)
    conn.execute("DROP TRIGGER audit_logs_no_update")
    conn.execute("UPDATE audit_logs SET action = 'tampered' WHERE id = 2")
    with pytest.raises(audit.AuditKeyError):
        audit.prepare(settings, conn, AT)
    assert not settings.audit_key_path.exists()
    assert not list(settings.audit_key_path.parent.glob("*.new"))
    conn.close()


def test_missing_key_stops_startup(settings):
    conn = _conn(settings)
    audit.prepare(settings, conn, AT)
    settings.audit_key_path.unlink()
    with pytest.raises(audit.AuditKeyError):
        audit.prepare(settings, conn, AT)
    conn.close()


def test_downgrade_marker_stops_startup(settings):
    conn = _conn(settings)
    audit.prepare(settings, conn, AT)
    with tx(conn):
        audit.append(conn, at=AT, action="a.0")  # 기록이 있는 사슬의 표시를 지우면 멈춘다 (0건이면 아래 테스트)
    conn.execute("DELETE FROM audit_meta")
    with pytest.raises(audit.AuditKeyError):
        audit.prepare(settings, conn, AT)
    conn.close()


def test_imported_key_on_empty_log_is_adopted(settings):
    """keys.sh import 로 키만 먼저 들여온 새 데이터 폴더: 그 키를 그대로 쓰고 방식만 표시한다."""
    settings.audit_key_path.parent.mkdir(parents=True)
    imported = "ab" * audit._KEY_BYTES + "\r\n"  # Windows 에서 들여오면 CRLF
    settings.audit_key_path.write_text(imported, newline="")
    conn = _conn(settings)
    line = audit.prepare(settings, conn, AT)
    assert "새로 만듦" not in line and "chain ok" in line
    assert settings.audit_key_path.read_bytes() == imported.encode()  # 키를 바꾸지 않았다
    assert audit._stored_alg(conn) == audit.ALG
    with tx(conn):
        audit.append(conn, at=AT, action="a.0")
    conn.close()
    conn = _conn(settings)  # 다시 띄워도 같은 키로 이어진다
    assert "chain ok" in audit.prepare(settings, conn, AT)
    conn.close()


def test_imported_key_on_legacy_rows_still_stops(settings):
    """옛 방식 행이 있으면 키가 있어도 그대로 멈춘다 (0건일 때만 받아들인다)."""
    settings.audit_key_path.parent.mkdir(parents=True)
    settings.audit_key_path.write_text("ab" * audit._KEY_BYTES + "\n")
    conn = _conn(settings)
    _legacy_rows(conn, 2)
    with pytest.raises(audit.AuditKeyError):
        audit.prepare(settings, conn, AT)
    assert conn.execute("SELECT 1 FROM audit_meta").fetchone() is None
    conn.close()


def test_key_dir_must_be_outside_source(tmp_path):
    from app.config import ConfigError
    src = tmp_path / "src"
    src.mkdir()
    with pytest.raises(ConfigError):
        load_settings(env={"WIKI_DATA_DIR": str(tmp_path / "data"), "WIKI_KEY_DIR": str(src / "k")},
                      source_root=src)


def test_key_dir_must_be_outside_data_and_backup(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    data = tmp_path / "data"
    for inside in (data / "keys", data / "backups" / "k"):
        with pytest.raises(ConfigError):
            load_settings(env={"WIKI_DATA_DIR": str(data), "WIKI_KEY_DIR": str(inside)}, source_root=src)
    # 기본값은 데이터 폴더 밖 (HOME/.config/…)
    s = load_settings(env={"WIKI_DATA_DIR": str(data), "HOME": str(tmp_path / "home")}, source_root=src)
    assert s.audit_key_path == (tmp_path / "home" / ".config" / "wiki-bulletin-board" / "audit-hmac.key").resolve()


def _rows(conn, action):
    return [json.loads(d) for (d,) in conn.execute("SELECT detail_json FROM audit_logs WHERE action = ? ORDER BY id", (action,))]


def test_algorithm_swap_rechains_all_rows(settings, monkeypatch):
    """감사 로그 방식 교체 — 새 방식을 더하고 ALG 를 바꾸면 서버 기동 때 모든 행을 새 방식으로 다시 잇는다 (2026-12-09)"""
    conn = _conn(settings)
    audit.prepare(settings, conn, AT, open_segment=True)
    with tx(conn):
        audit.append(conn, at=AT, action="before.swap")
    before = conn.execute("SELECT action, hash FROM audit_logs ORDER BY id").fetchall()
    monkeypatch.setitem(audit.ALGS, "hmac-sha3-256", hashlib.sha3_256)  # 시험용 새 방식
    monkeypatch.setattr(audit, "ALG", "hmac-sha3-256")
    assert "다시 이음" not in audit.prepare(settings, conn, AT)  # CLI 처럼 — 다시 잇지 않는다
    line = audit.prepare(settings, conn, AT, open_segment=True)  # 서버 기동
    assert line.startswith("hmac-sha3-256") and f"다시 이음 {len(before)}행" in line
    after = conn.execute("SELECT action, hash FROM audit_logs ORDER BY id").fetchall()
    assert [a for a, _ in after[:len(before)]] == [a for a, _ in before]  # 내용은 그대로
    assert all(x[1] != y[1] for x, y in zip(before, after))  # 해시는 모두 새 방식
    assert audit.verify_chain(conn) is None and audit.anchor_state(conn) == "ok"
    assert _rows(conn, "audit.rechain")[0]["to"] == {"alg": "hmac-sha3-256", "key": 1}
    conn.close()


def test_key_rotation_rechains_with_new_key_and_old_key_can_go(settings):
    """감사 로그 키 교체 — 새 버전을 더하고 다시 시작하면 모든 행을 새 키로 다시 잇는다. 그 뒤 옛 키를 지워도 검증된다"""
    from app import keyring_file
    conn = _conn(settings)
    audit.prepare(settings, conn, AT, open_segment=True)
    with tx(conn):
        audit.append(conn, at=AT, action="old.key")
    assert audit.rotate_key(settings) == (1, 2)
    with pytest.raises(audit.AuditKeyError, match="지금 사슬"):
        audit.retire_key(settings, conn, 1)  # 다시 잇기 전에는 지우지 않는다
    line = audit.prepare(settings, conn, AT, open_segment=True)
    assert "key v2" in line and "다시 이음" in line
    old_key = keyring_file.read(settings.audit_key_path, 32)[1]
    audit.retire_key(settings, conn, 1)
    assert set(keyring_file.read(settings.audit_key_path, 32)) == {2}
    conn.close()
    conn = _conn(settings)
    assert "chain ok" in audit.prepare(settings, conn, AT, open_segment=True)  # 옛 키 없이도 온전하다
    # 옛 키를 가진 사람이 옛 방식으로 행을 다시 계산해 넣어도 잡힌다
    conn.execute("DROP TRIGGER audit_logs_no_update")
    prev = audit.GENESIS
    for r in conn.execute("SELECT * FROM audit_logs ORDER BY id").fetchall():
        f = audit._fields_of(r)
        if r["action"] == "old.key":
            f["action"] = "forged"
        h = audit._mac(old_key, prev, audit._body(f), audit.ALG)
        conn.execute("UPDATE audit_logs SET action = ?, prev_hash = ?, hash = ? WHERE id = ?", (f["action"], prev, h, r["id"]))
        prev = h
    assert audit.verify_chain(conn) == 1
    conn.close()


def test_rechain_refused_when_chain_or_anchor_is_broken(settings):
    """고친 기록 · 잘린 끝부분을 새 키로 덮어 정상처럼 만들지 않는다"""
    conn = _conn(settings)
    audit.prepare(settings, conn, AT, open_segment=True)
    with tx(conn):
        for i in range(3):
            audit.append(conn, at=AT, action=f"a.{i}")
    conn.execute("DROP TRIGGER audit_logs_no_update")
    conn.execute("UPDATE audit_logs SET action = 'forged' WHERE id = 2")
    audit.rotate_key(settings)
    line = audit.prepare(settings, conn, AT, open_segment=True)
    assert "다시 이음" not in line and "BROKEN at 2" in line
    conn.close()


def test_sha256_chain_is_rechained_to_sha384_on_start(settings):
    """CNSA 2.0 (2026-12-17) — hmac-sha256 사슬은 서버 기동 때 hmac-sha384 로 다시 잇는다. 옛 방식으로 사슬이 온전해야 한다"""
    conn = _conn(settings)
    monkey = audit.ALG
    audit.ALG = "hmac-sha256"
    try:
        audit.prepare(settings, conn, AT, open_segment=True)
        with tx(conn):
            for i in range(3):
                audit.append(conn, at=AT, action=f"old.{i}")
    finally:
        audit.ALG = monkey
    line = audit.prepare(settings, conn, AT, open_segment=True)
    assert "hmac-sha384" in line and "다시 이음" in line and "chain ok" in line
    assert audit.verify_chain(conn) is None
    assert len(conn.execute("SELECT hash FROM audit_logs ORDER BY id DESC LIMIT 1").fetchone()[0]) == 96  # SHA-384 hex
    conn.close()
