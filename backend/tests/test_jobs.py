from __future__ import annotations

import os
import sqlite3
import stat
from datetime import timedelta

from app import file_store
from app import jobs
from app.db import connect
from tests.helpers import doc, login, new_page, setup_with_member
from tests.test_images import png_bytes


def test_backup_contains_db_and_images_and_can_be_opened(env):
    client, clock, settings = setup_with_member(env)
    pid = new_page(client, "백업 대상")
    client.put(f"/api/pages/{pid}", json={"base_version_no": 1, "title": "백업 대상", "body": doc("백업 내용 확인")})
    name = client.post(f"/api/pages/{pid}/images", files={"file": ("a.png", png_bytes(), "image/png")}).json()["url"].rsplit("/", 1)[1]

    old_mask = os.umask(0o022)  # CLI 를 부른 셸의 흔한 값 — 그래도 다른 계정이 못 읽어야 한다 (F39)
    try:
        path = jobs.run_backup(settings, clock())
    finally:
        os.umask(old_mask)
    assert path.name.startswith("wiki-backup-")
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700 and stat.S_IMODE(path.stat().st_mode) == 0o700
    b = sqlite3.connect(path / "wiki.sqlite3")
    assert b.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert b.execute("SELECT title FROM pages WHERE id = ?", (pid,)).fetchone()[0] == "백업 대상"
    assert b.execute("SELECT COUNT(*) FROM pages_fts WHERE pages_fts MATCH '\"내용 확인\"'").fetchone()[0] == 1
    b.close()
    assert file_store.read(next((path / "uploads").rglob(name))) == png_bytes()
    conn = connect(settings.db_path)
    assert conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'backup.done'").fetchone()[0] == 1
    conn.close()


def test_prune_by_retention(env):
    client, clock, settings = setup_with_member(env)
    t0 = clock()
    old = jobs.run_backup(settings, t0)
    new = jobs.run_backup(settings, t0 + timedelta(days=10))
    (jobs.backup_root(settings) / ".tmp-wiki-backup-20000101T000000Z").mkdir()
    removed = jobs.prune_backups(settings, t0 + timedelta(days=15, seconds=1))  # 기본 보관 15일 (backup_policy)
    assert removed == [old.name]
    assert new.exists() and not old.exists()
    assert not (jobs.backup_root(settings) / ".tmp-wiki-backup-20000101T000000Z").exists()
    assert jobs.last_backup_at(settings) == t0 + timedelta(days=10)


def test_cleanup_purges_trash_and_sessions(env):
    client, clock, settings = setup_with_member(env)
    pid = new_page(client, "지울 글")
    client.delete(f"/api/pages/{pid}")
    r = jobs.run_cleanup(settings, clock() + timedelta(days=30, minutes=1))
    assert r["purged"] == 1 and r["sessions"] >= 1
    conn = connect(settings.db_path)
    assert conn.execute("SELECT COUNT(*) FROM pages").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM setup_tokens").fetchone()[0] == 0
    conn.close()
    # 다시 돌려도 같다
    assert jobs.run_cleanup(settings, clock() + timedelta(days=31))["purged"] == 0


def test_old_backup_env_is_refused(tmp_path):
    """백업 주기 · 보관은 시스템 설정으로 옮겼다 — 예전 환경변수가 남아 있으면 조용히 무시하지 않고 멈춘다."""
    import pytest
    from app.config import ConfigError, load_settings
    src = tmp_path / "src"
    src.mkdir()
    with pytest.raises(ConfigError, match="시스템 설정"):
        load_settings(env={"WIKI_DATA_DIR": str(tmp_path / "d"), "WIKI_BACKUP_INTERVAL_MINUTES": "15"}, source_root=src)


def test_backup_settings_from_system_settings(env):
    client, clock, settings = setup_with_member(env)
    s = client.get("/api/admin/settings").json()
    assert (s["backup_interval_hours"], s["backup_retention_days"], s["backup_auto_prune"]) == ("24", "15", "on")
    assert client.put("/api/admin/settings/backup_interval_hours", json={"value": "5"}).status_code == 400  # 고르기 칸 밖
    assert client.put("/api/admin/settings/backup_retention_days", json={"value": "0"}).status_code == 400
    t0 = clock()
    old = jobs.run_backup(settings, t0)
    new = jobs.run_backup(settings, t0 + timedelta(days=5))
    at = t0 + timedelta(days=8)
    clock.advance(days=8)
    client.post("/api/auth/keepalive")  # 8일 지나 미사용 로그아웃되었을 수 있다
    from tests.helpers import login
    login(client, "chief")
    st = client.get("/api/admin/backups/status").json()
    assert st["count"] == 2 and st["bytes"] > 0
    assert client.get("/api/admin/backups/impact", params={"days": 7}).json() == {"days": 7, "backups": 1, "total": 2}
    # 자동 삭제를 끄면 지나도 지우지 않는다
    assert client.put("/api/admin/settings/backup_auto_prune", json={"value": "off"}).status_code == 200
    client.put("/api/admin/settings/backup_retention_days", json={"value": "7"})
    assert jobs.prune_backups(settings, at) == [] and old.exists()
    client.put("/api/admin/settings/backup_auto_prune", json={"value": "on"})
    assert jobs.prune_backups(settings, at) == [old.name] and new.exists()


def test_backup_settings_primary_only(env):
    from tests.helpers import add_user, login
    client, _, settings = setup_with_member(env)
    add_user(settings, "boss", role="owner")
    login(client, "boss")
    assert client.put("/api/admin/settings/backup_retention_days", json={"value": "30"}).status_code == 403


def test_schedule_follows_setting(env, monkeypatch):
    """정기 작업은 '마지막 백업 + 주기(시스템 설정)' 가 지났을 때만 백업한다."""
    import asyncio
    client, clock, settings = setup_with_member(env)
    t0 = clock()
    jobs.run_backup(settings, t0)
    calls = []
    monkeypatch.setattr(jobs, "run_backup", lambda s, at: calls.append(at) or settings.backup_dir)
    monkeypatch.setattr(jobs, "run_cleanup", lambda s, at: {})

    def run_once(at):
        async def go():
            async def stop(_):
                raise asyncio.CancelledError
            monkeypatch.setattr(asyncio, "sleep", stop)
            try:
                await jobs.run_forever(settings, lambda: at)
            except asyncio.CancelledError:
                pass
        asyncio.run(go())

    run_once(t0 + timedelta(hours=23))
    assert calls == []  # 기본 1일 — 아직 아니다
    run_once(t0 + timedelta(hours=24))
    assert len(calls) == 1
    calls.clear()
    client.put("/api/admin/settings/backup_interval_hours", json={"value": "1"})
    run_once(t0 + timedelta(hours=2))
    assert len(calls) == 1  # 바꾼 주기를 재기동 없이 따른다


def test_backup_subdir_relative_only(env):
    """백업 경로는 백업 기본 폴더 아래 상대 경로만 (backup_policy.check_subdir)."""
    client, clock, settings = setup_with_member(env)

    def put(v):
        return client.put("/api/admin/settings/backup_subdir", json={"value": v})

    for bad in ["/tmp/x", "~/x", "C:/x", "..", "../x", "a/../b", ".hidden", "a\\b", "a/b/c/d", "a//b"]:
        r = put(bad)
        assert r.status_code == 400 and r.json()["code"] == "INVALID_BACKUP_DIR", bad
    # 링크로 밖을 가리키면 거절
    (settings.backup_dir).mkdir(parents=True, exist_ok=True)
    (settings.backup_dir / "out").symlink_to(settings.data_dir)
    assert put("out/x").json()["code"] == "INVALID_BACKUP_DIR"
    # 맞는 값은 다듬어 저장하고, 백업이 그 아래에 생긴다
    r = put(" daily/일간/ ")
    assert r.status_code == 200 and r.json()["backup_subdir"] == "daily/일간"
    path = jobs.run_backup(settings, clock())
    assert path.parent == (settings.backup_dir / "daily" / "일간").resolve()
    assert client.get("/api/admin/backups/status").json()["count"] == 1
    assert put("").json()["backup_subdir"] == ""  # 비우면 기본 폴더
    assert jobs.backup_root(settings) == settings.backup_dir.resolve()


def test_backup_subdir_bad_value_in_db_falls_back(env):
    client, _, settings = setup_with_member(env)
    conn = connect(settings.db_path)
    conn.execute("INSERT INTO system_settings (key, value, updated_at) VALUES ('backup_subdir', '/etc', '2026-12-04T00:00:00Z')")
    conn.close()
    assert jobs.backup_root(settings) == settings.backup_dir.resolve()  # 손으로 넣은 절대 경로는 쓰지 않는다


def test_backup_with_broken_copy_is_repaired_or_fails(env, monkeypatch):
    """복사하다 잘린 파일을 완성본으로 남기지 않는다 — 다시 복사하고, 그래도 안 되면 실패로 남긴다 (2026-12-28)"""
    import errno
    import shutil

    import pytest
    client, clock, settings = setup_with_member(env)
    pid = new_page(client, "글")
    name = client.post(f"/api/pages/{pid}/images", files={"file": ("a.png", png_bytes(), "image/png")}).json()["url"].rsplit("/", 1)[1]
    real, left = shutil.copyfile, [1]

    def broken(src, dst, **kw):
        if os.fspath(src).endswith(name) and left[0]:
            left[0] -= 1
            with open(dst, "wb") as f:
                f.write(b"x")
            raise OSError(errno.ENOSPC, "No space")
        return real(src, dst, **kw)
    monkeypatch.setattr(shutil, "copyfile", broken)
    path = jobs.run_backup(settings, clock())
    copies = list((path / "uploads").rglob(name))
    assert len(copies) == 1 and file_store.read(copies[0]) == png_bytes()
    left[0] = 99
    with pytest.raises(OSError):
        jobs.run_backup(settings, clock() + timedelta(hours=1))
    assert len(jobs.backups(settings)) == 1
    conn = connect(settings.db_path)
    assert conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'backup.fail'").fetchone()[0] == 1
    conn.close()


def test_newest_backup_is_never_pruned(env):
    client, clock, settings = setup_with_member(env)
    old = jobs.run_backup(settings, clock() - timedelta(days=1))
    last = jobs.run_backup(settings, clock())
    clock.advance(days=400)
    login(client, "chief")
    assert client.get("/api/admin/backups/impact", params={"days": 15}).json()["backups"] == 1
    assert jobs.prune_backups(settings, clock()) == [old.name]
    assert last.exists()
