from pathlib import Path

import pytest
from tests.pwenv import SealingClient as TestClient

from app.config import ConfigError, load_settings
from app.main import create_app


def test_default_data_dir_is_sibling_of_source(tmp_path: Path):
    src = tmp_path / "wiki-bulletin-board"
    src.mkdir()
    s = load_settings(env={}, source_root=src)
    assert s.data_dir == (tmp_path / "wiki-bulletin-board-data").resolve()
    assert s.backup_dir == s.data_dir / "backups"


@pytest.mark.parametrize("key", ["WIKI_DATA_DIR", "WIKI_BACKUP_DIR"])
def test_dir_inside_source_is_rejected(tmp_path: Path, key: str):
    src = tmp_path / "src"
    src.mkdir()
    with pytest.raises(ConfigError):
        load_settings(env={key: str(src / "data")}, source_root=src)


def test_health_reports_startup_checks(tmp_path: Path):
    src = tmp_path / "src"
    src.mkdir()
    app = create_app(load_settings(env={"WIKI_DATA_DIR": str(tmp_path / "data"),
                                        "WIKI_KEY_DIR": str(tmp_path / "keys")}, source_root=src))
    with TestClient(app) as client:
        body = client.get("/api/health").json()
        assert client.get("/api/health/details").status_code == 401  # 버전은 로그인해야 본다 (FR-133)
    # 공개 응답에는 상태만 — 버전 글자가 없다
    assert set(body["services"]) == {"api", "db", "collab"} and body["services"]["db"] == "ok"
    assert body["status"] in ("ok", "degraded") and "checks" not in body
    assert not any(ch.isdigit() for ch in str(body))
    assert "argon2-cffi" in app.state.checks["password_hash"]
    assert "trigram ok" in app.state.checks["sqlite"]
    assert (tmp_path / "data" / "logs" / "app.log").exists()
