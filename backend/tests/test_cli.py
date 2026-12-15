from __future__ import annotations

import re

from app import cli
from app.db import connect
from app.passwords import check_password_rule
from tests.conftest import GOOD_PW, do_setup


def test_cli_reset_issues_temp_password(env, monkeypatch, capsys):
    client, _, console, settings = env
    do_setup(client, console)
    client.post("/api/auth/logout")
    for _ in range(5):
        client.post("/api/auth/login", json={"login_id": "chief", "password": "Wrong123!"})
    # primary-owner 는 잠기지 않고 대기에 들어간다. 대기 중에는 비밀번호를 확인하지 않아 맞는 비밀번호도 '틀림' (2026-12-08)
    assert client.post("/api/auth/login", json={"login_id": "chief", "password": GOOD_PW}).status_code == 401

    monkeypatch.setenv("WIKI_DATA_DIR", str(settings.data_dir))
    monkeypatch.setenv("WIKI_KEY_DIR", str(settings.key_folder))
    capsys.readouterr()
    assert cli.reset_password("nobody") == 2
    assert cli.reset_password("chief") == 0  # 사람이 비밀번호를 입력하지 않는다 (FR-64)
    out = capsys.readouterr().out
    temp = re.search(r"임시 비밀번호: (\S+)", out).group(1)
    assert check_password_rule(temp) == []

    assert client.post("/api/auth/login", json={"login_id": "chief", "password": GOOD_PW}).status_code == 401
    assert client.post("/api/auth/login", json={"login_id": "chief", "password": temp}).status_code == 200
    assert client.get("/api/auth/me").json()["must_change_password"] is True
    conn = connect(settings.db_path)
    assert conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action='auth.password_reset_cli'").fetchone()[0] == 1
    assert temp not in "\n".join(conn.iterdump())
    conn.close()


def test_cli_import_space(env, monkeypatch, capsys, tmp_path):
    """import-space — 서버에 있는 내보내기 형식 폴더를 화면 가져오기와 같은 작업으로 넣는다 (scripts/legalize-kr.sh)."""
    import io
    import json
    import zipfile

    from tests.helpers import export_bytes, new_page

    client, _, console, settings = env
    do_setup(client, console)
    pid = client.post("/api/projects", json={"name": "원본"}).json()["id"]
    top = new_page(client, "상위", project_id=pid)
    new_page(client, "하위", parent_id=top)
    folder = tmp_path / "export"
    with zipfile.ZipFile(io.BytesIO(export_bytes(client, pid))) as z:
        for n in z.namelist():
            if not n.endswith("/"):
                (folder / n.split("/", 2)[2]).parent.mkdir(parents=True, exist_ok=True)
                (folder / n.split("/", 2)[2]).write_bytes(z.read(n))
    monkeypatch.setenv("WIKI_DATA_DIR", str(settings.data_dir))
    monkeypatch.setenv("WIKI_KEY_DIR", str(settings.key_folder))

    assert cli.import_space(tmp_path / "없음", "법령", None, check_only=True) == 0  # --check 는 폴더 없이 이름만 본다
    assert cli.import_space(tmp_path / "없음", "법령", None) == 2
    assert cli.import_space(folder, "법령", "nobody") == 2
    assert cli.import_space(folder, "법령", None) == 0
    conn = connect(settings.db_path)
    new = conn.execute("SELECT id FROM projects WHERE name = '법령'").fetchone()["id"]
    titles = {r[0]: r[1] for r in conn.execute("SELECT title, parent_id IS NULL FROM pages WHERE project_id = ?", (new,))}
    assert titles == {"상위": 1, "하위": 0}
    assert conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'project.import' AND target_id = ?", (str(new),)).fetchone()[0] == 1
    assert conn.execute("SELECT state FROM data_jobs WHERE kind = 'import'").fetchone()[0] == "done"
    assert conn.execute("SELECT COUNT(*) FROM projects WHERE lock_job IS NOT NULL OR import_job IS NOT NULL").fetchone()[0] == 0

    assert cli.import_space(folder, "법령", None, check_only=True) == 3  # 같은 이름 · 페이지가 있으면 넣지 않는다
    assert cli.import_space(folder, "법령", None) == 3
    # 페이지를 모두 휴지통으로 비우면 같은 스페이스에 다시 넣는다
    conn.execute("UPDATE pages SET deleted_at = '2026-11-24T00:00:00Z' WHERE project_id = ?", (new,))
    assert cli.import_space(folder, "법령", None, check_only=True) == 0
    assert cli.import_space(folder, "법령", None) == 0
    assert conn.execute("SELECT COUNT(*) FROM projects WHERE name = '법령'").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM pages WHERE project_id = ? AND deleted_at IS NULL", (new,)).fetchone()[0] == 2

    # 깨진 파일 — 검사에서 거부하고 아무것도 남기지 않는다
    (folder / "pages.jsonl").write_text((folder / "pages.jsonl").read_text() + "{}\n")
    capsys.readouterr()
    assert cli.import_space(folder, "법령2", None) == 5
    assert "대안" in capsys.readouterr().err
    assert conn.execute("SELECT COUNT(*) FROM projects WHERE name = '법령2'").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM pages WHERE import_job IS NOT NULL").fetchone()[0] == 0
    conn.close()
    json.loads((folder / "manifest.json").read_text())  # 폴더는 지우지 않는다 (화면 업로드와 다르다)


def test_cli_reset_all_passwords(env, monkeypatch, capsys, tmp_path):
    """비상 CLI 일괄 초기화 — reset-all 을 입력해야 하고, 모든 계정(primary-owner 포함)을 바꾼다. --out CSV 는 권한 600 (2026-12-09)"""
    import csv
    client, _, console, settings = env
    do_setup(client, console)
    # 이름이 수식이면 CSV 에서 글자로 둔다 (보안 점검 2차 F11)
    client.post("/api/admin/users", json={"login_id": "kim", "display_name": "=HYPERLINK(\"x\")", "role": "member"})
    monkeypatch.setenv("WIKI_DATA_DIR", str(settings.data_dir))
    monkeypatch.setenv("WIKI_KEY_DIR", str(settings.key_folder))
    assert cli.reset_all_passwords(None, confirm=lambda _: "no") == 1  # 입력이 틀리면 아무것도 하지 않는다
    assert client.get("/api/auth/me").status_code == 200
    out = tmp_path / "temp.csv"
    capsys.readouterr()
    assert cli.reset_all_passwords(out, confirm=lambda _: "reset-all") == 0
    rows = list(csv.DictReader(out.open(encoding="utf-8-sig")))
    assert {r["login_id"] for r in rows} == {"chief", "kim"} and (out.stat().st_mode & 0o777) == 0o600
    assert rows[0]["temp_password"] in capsys.readouterr().out
    assert next(r for r in rows if r["login_id"] == "kim")["display_name"] == "'=HYPERLINK(\"x\")"
    assert client.get("/api/auth/me").status_code == 401  # 모두 로그아웃
    chief = next(r for r in rows if r["login_id"] == "chief")["temp_password"]
    assert client.post("/api/auth/login", json={"login_id": "chief", "password": chief}).status_code == 200
    assert cli.reset_all_passwords(out, confirm=lambda _: "reset-all") == 2  # 이미 있는 파일에는 쓰지 않는다


def test_cli_key_rotation_commands(env, monkeypatch, capsys):
    """rotate-audit-key · rotate-secret-key · secret-key-status · retire-secret-key (2026-12-09)"""
    client, _, console, settings = env
    do_setup(client, console)
    monkeypatch.setenv("WIKI_DATA_DIR", str(settings.data_dir))
    monkeypatch.setenv("WIKI_KEY_DIR", str(settings.key_folder))
    capsys.readouterr()
    assert cli.main(["rotate-audit-key"]) == 0 and "감사 로그 키 v2" in capsys.readouterr().out
    assert cli.main(["retire-audit-key", "1"]) == 2  # 서버를 다시 시작해 새 키로 다시 잇기 전에는 지우지 않는다
    assert cli.main(["rotate-secret-key"]) == 0 and "비밀값 키 v2" in capsys.readouterr().out
    assert cli.main(["secret-key-status"]) == 0
    out = capsys.readouterr().out
    assert "지금 버전 v2" in out and "v1" in out
    assert cli.main(["retire-secret-key", "2"]) == 2  # 지금 키는 지우지 않는다
    assert cli.main(["retire-secret-key", "1"]) == 0  # 비밀값 · 파일 · 조회가 없으면 지운다
    conn = connect(settings.db_path)
    acts = {a for (a,) in conn.execute("SELECT action FROM audit_logs WHERE action LIKE '%key_r%'")}
    conn.close()
    assert {"audit.key_rotate", "system.secret_key_rotate", "system.secret_key_retire"} <= acts
