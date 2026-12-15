"""로그인 화면 회사 이름 · 로고 (FR-164)."""
from dataclasses import replace

import pytest
from tests.pwenv import SealingClient as TestClient

from app.branding import FONT_MAX_BYTES, LOGO_MAX_BYTES, NAME_MAX
from app.config import ConfigError, load_settings
from app.main import create_app

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32


def _env(tmp_path, **extra):
    return {"WIKI_DATA_DIR": str(tmp_path / "data"), "WIKI_KEY_DIR": str(tmp_path / "keys"), **extra}


def _client(tmp_path, **extra):
    src = tmp_path / "src"
    src.mkdir(exist_ok=True)
    s = replace(load_settings(env=_env(tmp_path, **extra), source_root=src), cookie_secure=False, jobs_enabled=False, request_guard_ms=0, collab_port=9)
    return TestClient(create_app(s))


def test_unset_keeps_current_screen(tmp_path):
    with _client(tmp_path) as c:
        assert c.get("/api/branding").json() == {"name": None, "has_logo": False, "has_favicon": False, "logo_type": None, "favicon_type": None, "has_font": False}
        assert c.get("/api/branding/font").status_code == 404
        assert c.get("/api/branding/logo").status_code == 404
        assert c.get("/api/branding/favicon").status_code == 404


def test_name_and_logo_served_without_login(tmp_path):
    logo = tmp_path / "logo.png"
    logo.write_bytes(PNG)
    ico = tmp_path / "favicon.ico"
    ico.write_bytes(b"\0\0\1\0")
    with _client(tmp_path, WIKI_BRAND_NAME="  한빛   생명 ", WIKI_BRAND_LOGO=str(logo), WIKI_BRAND_FAVICON=str(ico)) as c:
        assert c.get("/api/branding").json() == {"name": "한빛 생명", "has_logo": True, "has_favicon": True,
                                                 "logo_type": "image/png", "favicon_type": "image/x-icon", "has_font": False}
        f = c.get("/api/branding/favicon")
        assert f.status_code == 200 and f.content == b"\0\0\1\0" and f.headers["content-type"] == "image/x-icon"
        r = c.get("/api/branding/logo")
        assert r.status_code == 200 and r.content == PNG
        assert r.headers["content-type"] == "image/png"
        assert r.headers["x-content-type-options"] == "nosniff"
        assert "sandbox" in r.headers["content-security-policy"]


@pytest.mark.parametrize("make, msg", [
    (lambda p: ("x" * (NAME_MAX + 1), None), "WIKI_BRAND_NAME"),
    (lambda p: (None, "logo.png"), "절대 경로"),
    (lambda p: (None, str(p / "none.png")), "파일이 없습니다"),
    (lambda p: ("ok", {"WIKI_BRAND_FAVICON": str((p / "f.gif").write_bytes(b"x") and p / "f.gif")}), "WIKI_BRAND_FAVICON"),
    (lambda p: (None, str((p / "a.gif").write_bytes(b"x") and p / "a.gif")), "파일이어야"),
    (lambda p: (None, str((p / "big.png").write_bytes(b"x" * (LOGO_MAX_BYTES + 1)) and p / "big.png")), "KB"),
])
def test_bad_values_block_startup(tmp_path, make, msg):
    name, logo = make(tmp_path)
    extra = logo if isinstance(logo, dict) else {}
    if isinstance(logo, dict):
        logo = None
    extra |= {k: v for k, v in (("WIKI_BRAND_NAME", name), ("WIKI_BRAND_LOGO", logo)) if v is not None}
    with pytest.raises(ConfigError, match=msg):
        load_settings(env=_env(tmp_path, **extra), source_root=tmp_path / "src")


def test_font_served_and_checked(tmp_path):
    font = tmp_path / "brand.ttf"
    font.write_bytes(b"\0\1\0\0" + b"\0" * (LOGO_MAX_BYTES + 1))  # 로고 상한보다 커도 글꼴 상한 안이면 받는다
    with _client(tmp_path, WIKI_BRAND_NAME="한빛생명", WIKI_BRAND_FONT=str(font)) as c:
        assert c.get("/api/branding").json()["has_font"] is True
        r = c.get("/api/branding/font")
        assert r.status_code == 200 and r.headers["content-type"] == "font/ttf" and r.content[:4] == b"\0\1\0\0"
    for bad, msg in [("brand.eot", "파일이어야"), ("big.woff2", "KB")]:
        p = tmp_path / bad
        p.write_bytes(b"x" * (FONT_MAX_BYTES + 1 if bad.startswith("big") else 1))
        with pytest.raises(ConfigError, match=msg):
            load_settings(env=_env(tmp_path, WIKI_BRAND_FONT=str(p)), source_root=tmp_path / "src")
