"""DB 백업 파일 (db_backup.py · cli db-export / db-import, D-68)."""

from __future__ import annotations

import io
import json
import shutil
import tarfile
from pathlib import Path

import pytest

from app import cli, db_backup, secret_store
from app.db import connect
from app.secret_store import SecretBox
from tests.conftest import do_setup

PW = "Backup!234pw"
KEY = "AIzaSyTESTkey0000000000000000000000wxyz"


def _answers(*values):
    it = iter(values)
    return lambda _p: next(it)


def _marker(settings):
    c = connect(settings.db_path)
    v = c.execute("SELECT value FROM system_settings WHERE key = 'marker'").fetchone()
    c.close()
    return v[0] if v else None


def _set_marker(settings, value):
    c = connect(settings.db_path)
    c.execute("""INSERT INTO system_settings (key, value, updated_at, updated_by) VALUES ('marker', ?, '2026-11-23T00:00:00Z', 1)
                 ON CONFLICT(key) DO UPDATE SET value = excluded.value""", (value,))
    c.close()


@pytest.fixture
def w(env, monkeypatch, tmp_path):
    client, _, console, settings = env
    do_setup(client, console)
    client.put("/api/admin/google-maps-key", json={"value": KEY})
    monkeypatch.setenv("WIKI_DATA_DIR", str(settings.data_dir))
    monkeypatch.setenv("WIKI_KEY_DIR", str(settings.key_folder))
    monkeypatch.setattr(cli, "_server_running", lambda: False)
    img = settings.uploads_dir / "spaces" / "1" / "pages" / "1" / "a.png"
    img.parent.mkdir(parents=True)
    img.write_bytes(b"image-before")
    _set_marker(settings, "원본")
    usb = tmp_path / "usb"
    usb.mkdir()
    return settings, usb, img


def test_roundtrip_restores_data_and_keeps_old(w):
    settings, usb, img = w
    f = usb / "w.wikidb"
    assert cli.db_export(f, _answers(PW, PW)) == 0
    raw = f.read_bytes()
    assert (f.stat().st_mode & 0o777) == 0o600
    assert b"SQLite format 3" not in raw and b"image-before" not in raw and KEY.encode() not in raw
    assert not list(usb.glob(".*tmp"))
    _set_marker(settings, "망가짐")
    img.write_bytes(b"image-after")
    assert cli.db_import(f, _answers(PW), _answers("restore")) == 0
    assert _marker(settings) == "원본" and img.read_bytes() == b"image-before"
    kept = list(settings.data_dir.glob("uploads.before-restore-*"))
    assert len(kept) == 1 and (kept[0] / "spaces/1/pages/1/a.png").read_bytes() == b"image-after"
    assert len(list(settings.data_dir.glob("db.before-restore-*"))) == 1
    assert not list(settings.data_dir.glob(".restore-*"))
    c = connect(settings.db_path)
    assert c.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'backup.restore'").fetchone()[0] == 1
    stored = c.execute("SELECT value FROM system_settings WHERE key = 'google_maps_key'").fetchone()[0]
    c.close()
    box = SecretBox(bytes.fromhex(settings.secret_key_path.read_text().strip()))
    assert box.open("google_maps_key", stored) == KEY


def test_export_guards(w):
    settings, usb, _ = w
    f = usb / "w.wikidb"
    assert cli.db_export(f, _answers("weak", "weak")) == 4
    assert cli.db_export(f, _answers(PW, PW + "x")) == 3
    repo = Path(cli.__file__).resolve().parents[2]
    assert cli.db_export(repo / "w.wikidb", _answers(PW, PW)) == 2 and not (repo / "w.wikidb").exists()
    assert cli.db_export(settings.data_dir / "w.wikidb", _answers(PW, PW)) == 2
    assert cli.db_export(usb / "없는폴더" / "w.wikidb", _answers(PW, PW)) == 2
    assert not f.exists()
    assert cli.db_export(f, _answers(PW, PW)) == 0
    before = f.read_bytes()
    assert cli.db_export(f, _answers(PW, PW)) == 2 and f.read_bytes() == before


def test_export_refuses_plaintext_secret(w):
    settings, usb, _ = w
    c = connect(settings.db_path)
    c.execute("UPDATE system_settings SET value = ? WHERE key = 'google_maps_key'", (KEY,))
    c.close()
    f = usb / "w.wikidb"
    assert cli.db_export(f, _answers(PW, PW)) == 6
    assert not f.exists() and not list(usb.iterdir())


@pytest.mark.parametrize("damage", ["ciphertext", "tag", "header", "short"])
def test_damaged_file_changes_nothing(w, damage):
    settings, usb, _ = w
    f = usb / "w.wikidb"
    assert cli.db_export(f, _answers(PW, PW)) == 0
    raw = bytearray(f.read_bytes())
    head = raw.index(b"\n") + 1
    if damage == "ciphertext":
        raw[head + 40] ^= 1
    elif damage == "tag":
        raw[-1] ^= 1
    elif damage == "header":
        doc = json.loads(raw[:head])
        doc["scrypt"]["r"] = 9
        raw = bytearray(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode() + b"\n") + raw[head:]
    else:
        raw = raw[:-100]
    f.write_bytes(raw)
    _set_marker(settings, "지금")
    assert cli.db_import(f, _answers(PW), _answers("restore")) == 3
    assert _marker(settings) == "지금" and not list(settings.data_dir.glob("*.before-restore-*"))
    assert not list(settings.data_dir.glob(".restore-*"))


def test_wrong_passphrase_cancel_and_running_server(w, monkeypatch):
    settings, usb, _ = w
    f = usb / "w.wikidb"
    assert cli.db_export(f, _answers(PW, PW)) == 0
    _set_marker(settings, "지금")
    assert cli.db_import(f, _answers("Wrong!234pw"), _answers("restore")) == 3
    assert cli.db_import(f, _answers(PW), _answers("no")) == 4
    monkeypatch.setattr(cli, "_server_running", lambda: True)
    assert cli.db_import(f, _answers(PW), _answers("restore")) == 5
    assert _marker(settings) == "지금" and not list(settings.data_dir.glob("*.before-restore-*"))


def test_wrong_key_stops_before_touching_data(w):
    settings, usb, _ = w
    f = usb / "w.wikidb"
    assert cli.db_export(f, _answers(PW, PW)) == 0
    _set_marker(settings, "지금")
    original = settings.secret_key_path.read_bytes()
    settings.secret_key_path.write_text("ab" * 32 + "\n")
    assert cli.db_import(f, _answers(PW), _answers("restore")) == 6
    settings.secret_key_path.write_bytes(original)
    assert _marker(settings) == "지금" and not list(settings.data_dir.glob("*.before-restore-*"))


@pytest.mark.parametrize("name, kind", [("../evil.txt", "file"), ("uploads/../../evil.txt", "file"), ("other.txt", "file"), ("uploads/link", "symlink")])
def test_extract_rejects_unexpected_entries(tmp_path, name, kind):
    p = tmp_path / "p.tar.gz"
    with tarfile.open(p, "w:gz") as t:
        i = tarfile.TarInfo("wiki.sqlite3")
        i.size = 1
        t.addfile(i, io.BytesIO(b"x"))
        e = tarfile.TarInfo(name)
        if kind == "symlink":
            e.type, e.linkname = tarfile.SYMTYPE, "/etc/passwd"
            t.addfile(e)
        else:
            e.size = 1
            t.addfile(e, io.BytesIO(b"x"))
    dest = tmp_path / "d"
    dest.mkdir()
    with pytest.raises(db_backup.DbBackupError):
        db_backup._extract(p, dest)
    assert not (tmp_path / "evil.txt").exists()


def test_format_swap_keeps_old_backup_restorable(w, monkeypatch):
    """알고리즘 교체 — 새 판을 더하고 FORMAT 을 올려도 옛 판 백업 파일로 복원할 수 있고, 새 백업은 새 판으로 쓴다 (2026-12-09)"""
    import json
    from app import db_backup, key_backup

    class TestSuite(key_backup.ScryptAesGcm):  # 시험용 2판 — 실제 교체 때는 새 알고리즘 구현이 이 자리에 온다
        params = {"n": 2 ** 14, "r": 8, "p": 1}

    settings, usb, img = w
    old = usb / "old.wikidb"
    assert cli.db_export(old, _answers(PW, PW)) == 0
    monkeypatch.setitem(db_backup.FORMATS, "wiki-db/2", ("test-scrypt+AES-256-GCM+tar.gz", TestSuite()))
    monkeypatch.setattr(db_backup, "FORMAT", "wiki-db/2")
    new = usb / "new.wikidb"
    assert cli.db_export(new, _answers(PW, PW)) == 0
    assert json.loads(new.read_bytes().split(b"\n", 1)[0])["format"] == "wiki-db/2"
    _set_marker(settings, "망가짐")
    assert cli.db_import(old, _answers(PW), _answers("restore")) == 0  # 옛 판 파일
    assert _marker(settings) == "원본"
    monkeypatch.delitem(db_backup.FORMATS, "wiki-db/1")  # 판 표에서 지운 판은 열지 않는다
    assert cli.db_import(old, _answers(PW), _answers("restore")) != 0


def test_key_like_text_in_page_does_not_block_export(w):
    """문서에 적힌 'AIza…' 글자 때문에 내보내기가 막히지 않는다. 지운 자리에 남은 평문은 스냅샷에서 없앤다 (2026-12-28)"""
    from app import db_backup, jobs
    from app.deps import utc_now
    settings, usb, _ = w
    c = connect(settings.db_path)
    c.execute("CREATE TABLE leftover (v TEXT)")
    gone = "AIza" + "B" * 35
    c.execute("INSERT INTO leftover VALUES (?)", (gone,))
    c.execute("DROP TABLE leftover")
    c.close()
    _set_marker(settings, "AIza" + "a" * 35)
    snap = jobs.run_backup(settings, utc_now())
    assert gone.encode() in (snap / "wiki.sqlite3").read_bytes()  # 시험 전제
    db_backup._ensure_no_plain_secret(snap)
    raw = (snap / "wiki.sqlite3").read_bytes()
    assert gone.encode() not in raw and b"AIza" + b"a" * 35 in raw
    shutil.rmtree(snap)
    assert cli.db_export(usb / "w.wikidb", _answers(PW, PW)) == 0
