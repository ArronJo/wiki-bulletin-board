"""링크 미리보기 (FR-144) — 시스템 설정 켜기/끄기 · 내부 주소 차단 · 캐시 · 사람별 상한."""

from __future__ import annotations

import io
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from PIL import Image

from app import link_preview
from app.content import clean_body
from app.db import connect
from app.errors import ApiError
from app.link_preview import Preview, PreviewError
from app.policy import LINK_PREVIEW_IMAGE_BOX, LINK_PREVIEW_USER_FETCHES
from tests.helpers import doc, login, new_page, setup_with_member


def _turn(client, value):
    return client.put("/api/admin/settings/link_preview", json={"value": value})


# ---------------------------------------------------------------- 시스템 설정

def test_setting_default_off_admin_only_and_audited(env):
    client, _, settings = setup_with_member(env)
    # 기본 꺼짐 (2026-11-26 요청자 지시). 한 번도 안 바꿨으면 바꾼 때가 없다
    got = client.get("/api/admin/settings").json()
    got.pop("account_policy")  # 계정 보안 정책 — tests/test_password_reminder.py
    got.pop("backup")  # DB 백업 고르기 칸 · 범위 — tests/test_jobs.py
    got.pop("upload_quota_range")  # 사람별 업로드 용량 범위 — tests/test_images.py
    got.pop("doc_type_groups")  # 타임라인 문서 형식 묶음 — tests/test_doc_types.py
    policy = {"password_remind_days": "90", "inactive_days": "30", "dormant_lock_days": "90",
              "password_breach_check": "off", "password_breach_login": "off",  # tests/test_password_breach.py
              "backup_interval_hours": "24", "backup_retention_days": "15", "backup_auto_prune": "on", "backup_subdir": "",  # tests/test_jobs.py
              "upload_quota_gb": "2",  # tests/test_images.py
              **{f"doc_type_{g}": "on" for g in ("office", "text", "image", "illust", "mail", "archive")}}  # tests/test_timeline.py
    assert got == {
        "link_preview": "off", "map_geocode": "off", "external_image": "off", "signup_request": "off", "ip_block": "off", "geo_block": "off", "trash_retention_days": "30",
        **policy,
        "updated_at": {"link_preview": None, "map_geocode": None, "external_image": None, "signup_request": None, "ip_block": None, "geo_block": None, "trash_retention_days": None,
                       **{k: None for k in policy}},
        "defaults": {"link_preview": "off", "map_geocode": "off", "external_image": "off", "signup_request": "off", "ip_block": "off", "geo_block": "off", "trash_retention_days": "30",
                     **policy}}
    feats = client.get("/api/features").json()
    assert ".eml" in feats.pop("upload_accept").split(",")  # 업로드 형식 — tests/test_images.py
    assert feats == {"link_preview": False, "map_geocode": False, "external_image": False}
    assert _turn(client, "maybe").status_code == 400
    assert client.put("/api/admin/settings/nope", json={"value": "on"}).status_code == 404
    r = _turn(client, "on").json()
    assert r["link_preview"] == "on" and r["updated_at"]["link_preview"]  # 바꾼 때가 생긴다 (화면의 '지금: 켜짐 · 시각')
    assert {k: v for k, v in client.get("/api/features").json().items() if k != "upload_accept"} == {"link_preview": True, "map_geocode": False, "external_image": False}
    login(client, "kim")
    assert _turn(client, "off").status_code == 403
    assert client.get("/api/admin/settings").status_code == 403
    conn = connect(settings.db_path)
    rows = conn.execute("SELECT detail_json FROM audit_logs WHERE action = 'system.setting'").fetchall()
    conn.close()
    assert len(rows) == 1 and '"to": "on"' in rows[0][0]


def test_preview_refused_when_off(env, monkeypatch):
    client, _, _ = setup_with_member(env)
    # 기본 꺼짐 (2026-11-26)
    monkeypatch.setattr(link_preview, "fetch", lambda u: pytest.fail("꺼져 있으면 나가지 않는다"))
    r = client.get("/api/link-preview", params={"url": "https://example.com/"})
    assert r.status_code == 409 and r.json()["code"] == "LINK_PREVIEW_OFF"


# ---------------------------------------------------------------- 주소 확인 (SSRF)

@pytest.mark.parametrize("url", [
    "ftp://example.com/", "javascript:alert(1)", "https://user:pw@example.com/", "https://example.com:8443/",
    "http://example.com:22/", "https://", "/pages/1", "https://exa mple.com/",
])
def test_check_url_rejects(url):
    with pytest.raises(PreviewError):
        link_preview.check_url(url)


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "10.0.0.1", "169.254.169.254", "192.168.0.1", "::1", "0.0.0.0"])
def test_private_addresses_rejected(host):
    with pytest.raises(PreviewError, match="private_address"):
        link_preview._public_ip(host, 80)


def test_mixed_public_and_private_rejected(monkeypatch):
    monkeypatch.setattr(link_preview.socket, "getaddrinfo", lambda *a, **k: [
        (2, 1, 6, "", ("93.184.216.34", 80)), (2, 1, 6, "", ("127.0.0.1", 80))])
    with pytest.raises(PreviewError, match="private_address"):
        link_preview._public_ip("rebind.test", 80)


class _Handler(BaseHTTPRequestHandler):
    port = 0

    def do_GET(self):  # noqa: N802
        if self.path == "/redir-internal":
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.port}/page")
            self.end_headers()
        elif self.path == "/redir-ok":
            self.send_response(301)
            self.send_header("Location", "/page")
            self.end_headers()
        elif self.path == "/page":
            body = ('<html><head><meta charset="euc-kr"><title>제목 태그</title>'
                    '<meta property="og:title" content="OG 제목"><meta name="description" content="설명입니다">'
                    '<meta property="og:image" content="/img.png"></head><body>본문</body></html>').encode("euc-kr")
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/img.png":
            buf = io.BytesIO()
            Image.new("RGB", (1200, 800), "green").save(buf, "PNG")
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.end_headers()
            self.wfile.write(buf.getvalue())
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *a):
        pass


@pytest.fixture
def fake_site(monkeypatch):
    """'public.test' 만 공인 주소인 척한다 (실제 외부로 나가지 않는다). 그 밖의 이름은 원래 확인을 그대로 거친다."""
    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    _Handler.port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    real = link_preview._public_ip
    monkeypatch.setattr(link_preview, "_public_ip", lambda h, p, t=None: "127.0.0.1" if h == "public.test" else real(h, p, t))
    monkeypatch.setattr(link_preview, "_PORTS", {"http": _Handler.port, "https": 443})
    yield f"http://public.test:{_Handler.port}"
    srv.shutdown()


def test_fetch_reads_og_and_rebuilds_image(fake_site):
    p = link_preview.fetch(fake_site + "/redir-ok")
    assert p.title == "OG 제목" and p.description == "설명입니다"  # euc-kr 도 읽는다
    with Image.open(io.BytesIO(p.image)) as im:
        assert max(im.size) == LINK_PREVIEW_IMAGE_BOX  # 서버가 다시 그린 축소본


def test_redirect_to_internal_is_blocked(fake_site):
    with pytest.raises(PreviewError, match="private_address"):
        link_preview.fetch(fake_site + "/redir-internal")


# ---------------------------------------------------------------- API · 캐시

def test_api_caches_and_limits(env, monkeypatch):
    client, clock, settings = setup_with_member(env)
    _turn(client, "on")
    calls: list[str] = []

    def fake(url):
        calls.append(url)
        if "bad" in url:
            raise PreviewError("http_404")
        return Preview(url, "제목", "설명", "사이트", None, None)

    monkeypatch.setattr(link_preview, "fetch", fake)
    pid = new_page(client, "링크 글")  # 새로 가져오는 것은 편집 화면만 — 그 페이지 번호를 함께 보낸다 (F36)
    r = client.get("/api/link-preview", params={"url": "https://example.com/a?token=secret", "page_id": pid, "mode": "edit"})
    assert r.status_code == 200 and r.json()["title"] == "제목" and r.json()["host"] == "example.com"
    client.get("/api/link-preview", params={"url": "https://example.com/a?token=secret", "page_id": pid, "mode": "edit"})
    assert len(calls) == 1  # 두 번째는 캐시
    clock.advance(hours=25)
    login(client, "chief")  # 세션은 그사이 끝났다
    client.get("/api/link-preview", params={"url": "https://example.com/a?token=secret", "page_id": pid, "mode": "edit"})
    assert len(calls) == 2  # 하루가 지나면 다시 가져온다

    r = client.get("/api/link-preview", params={"url": "https://example.com/bad", "page_id": pid, "mode": "edit"})
    assert r.status_code == 200 and r.json()["ok"] is False
    client.get("/api/link-preview", params={"url": "https://example.com/bad", "page_id": pid, "mode": "edit"})
    assert len(calls) == 3  # 실패도 잠시 기억한다

    conn = connect(settings.db_path)
    details = [d for (d,) in conn.execute("SELECT detail_json FROM audit_logs WHERE action = 'link_preview.fetch'")]
    conn.close()
    assert len(details) == 3 and not any("secret" in d for d in details)  # ?뒤는 남기지 않는다

    for i in range(LINK_PREVIEW_USER_FETCHES):
        client.get("/api/link-preview", params={"url": f"https://example.com/n{i}", "page_id": pid, "mode": "edit"})
    r = client.get("/api/link-preview", params={"url": "https://example.com/over", "page_id": pid, "mode": "edit"})
    assert r.status_code == 429


def test_non_ascii_url_is_encoded_and_any_failure_is_counted(env, monkeypatch):
    """한글 주소는 %인코딩 · IDNA 로 바꿔 가져오고, 가져오다 어떤 예외가 나도 횟수 · 감사 기록에 남는다 (F24)"""
    assert link_preview.check_url("https://한국.kr/위키?q=가") == "https://xn--3e0b707e.kr/%EC%9C%84%ED%82%A4?q=%EA%B0%80"
    client, _, settings = setup_with_member(env)
    _turn(client, "on")
    seen: list[str] = []

    def boom(url):
        seen.append(url)
        raise UnicodeEncodeError("ascii", "é", 0, 1, "x")

    monkeypatch.setattr(link_preview, "fetch", boom)
    pid = new_page(client, "링크 글")
    r = client.get("/api/link-preview", params={"url": "https://example.com/é", "page_id": pid, "mode": "edit"})
    assert r.status_code == 200 and r.json()["ok"] is False
    assert seen == ["https://example.com/%C3%A9"]
    conn = connect(settings.db_path)
    n = conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'link_preview.fetch'").fetchone()[0]
    rows = conn.execute("SELECT COUNT(*) FROM link_previews").fetchone()[0]
    conn.close()
    assert (n, rows) == (1, 1)


def test_link_card_body_accepts_web_urls_only():
    ok = {"type": "doc", "content": [{"type": "linkCard", "attrs": {"href": "https://example.com/x"}}]}
    assert clean_body(ok)[0]["content"][0]["attrs"]["href"] == "https://example.com/x"
    for bad in ("/pages/1", "javascript:alert(1)"):
        with pytest.raises(ApiError):
            clean_body({"type": "doc", "content": [{"type": "linkCard", "attrs": {"href": bad}}]})


def test_link_inline_body_accepts_web_urls_only():
    ok = {"type": "doc", "content": [{"type": "paragraph", "content": [
        {"type": "text", "text": "참고 "}, {"type": "linkInline", "attrs": {"href": "https://example.com/y"}}]}]}
    cleaned, _, plain = clean_body(ok)
    assert cleaned["content"][0]["content"][1]["attrs"]["href"] == "https://example.com/y"
    assert "https://example.com/y" in plain  # 주소로 검색된다
    with pytest.raises(ApiError):
        clean_body({"type": "doc", "content": [{"type": "paragraph", "content": [
            {"type": "linkInline", "attrs": {"href": "javascript:alert(1)"}}]}]})


def test_ca_bundle_is_chosen_and_reported(tmp_path):
    """https 확인용 CA 묶음 — 지정 파일이 없으면 기동을 멈추고, 없을 때는 운영체제 묶음을 고른다."""
    with pytest.raises(link_preview.PreviewConfigError):
        link_preview.configure(tmp_path / "none.pem")
    line = link_preview.configure(None)
    assert "CA" in line or line.startswith("없음")
    sys_file = next((f for f in link_preview._SYSTEM_CA_FILES if __import__("os").path.isfile(f)), None)
    if sys_file:
        assert "CA 0개" not in link_preview.configure(__import__("pathlib").Path(sys_file))


def test_remote_charset_limited_to_allowlist():
    """상대가 고른 인코딩 이름을 그대로 쓰지 않는다 (2026-12-08 보안 점검 F15) — punycode 는 길이의 제곱으로 느리다"""
    import time

    from app.link_preview import _decode
    body = ("-" + "A" * 300_000).encode()
    for c in ("punycode", "PUNYCODE", "idna", "rot13", "uu_codec"):
        t = time.monotonic()
        assert _decode(body, f"text/html; charset={c}").startswith("-AA")  # utf-8 로 읽었다
        assert time.monotonic() - t < 1
    assert _decode("한글".encode("euc-kr"), "text/html; charset=EUC-KR") == "한글"   # 목록 안은 그대로
    assert _decode(b'<meta charset="punycode">' + b"A" * 1000, "text/html").startswith("<meta")


def test_viewers_only_read_cache_and_fetch_needs_edit_right(env, monkeypatch):
    """보기만 하는 사람은 밖에 나가 가져오지 않고, 새로 가져오기는 편집 화면의 그 페이지 편집자만 (F36).
    저장된 미리보기는 볼 수 있는 페이지에 그 주소가 있을 때만 준다 — 남이 그 주소를 미리 봤는지 알 수 없게 (보안 점검 2차 F16)"""
    from tests.helpers import add_user
    client, _, settings = setup_with_member(env)
    _turn(client, "on")
    calls: list[str] = []
    monkeypatch.setattr(link_preview, "fetch", lambda u: calls.append(u) or Preview(u, "제목", None, None, None, None))
    pid = new_page(client, "링크 글")
    add_user(settings, "lee")
    login(client, "lee")
    url = "https://example.com/x"
    r = client.get("/api/link-preview", params={"url": url})
    assert r.status_code == 200 and r.json()["ok"] is False and calls == []  # 보기 — 가져오지 않는다
    r = client.get("/api/link-preview", params={"url": url, "page_id": pid, "mode": "edit"})
    assert r.status_code == 200 and r.json()["ok"] is False and calls == []  # 편집 권한이 없으면 가져오지 않는다
    login(client, "chief")
    assert client.get("/api/link-preview", params={"url": url, "page_id": pid, "mode": "edit"}).json()["title"] == "제목"
    login(client, "lee")
    # 저장된 것이 있어도 페이지 번호가 없거나 그 페이지에 없는 주소면 주지 않는다
    assert client.get("/api/link-preview", params={"url": url}).json()["ok"] is False
    assert client.get("/api/link-preview", params={"url": url, "page_id": pid}).json()["ok"] is False
    login(client, "chief")
    body = {"type": "doc", "content": [{"type": "paragraph", "content": [
        {"type": "text", "text": "링크", "marks": [{"type": "link", "attrs": {"href": url}}]}]}]}
    v = client.get(f"/api/pages/{pid}").json()["version_no"]
    assert client.put(f"/api/pages/{pid}", json={"base_version_no": v, "title": "링크 글", "body": body}).status_code == 200
    login(client, "lee")
    assert client.get("/api/link-preview", params={"url": url, "page_id": pid}).json()["title"] == "제목"  # 페이지에 있는 주소
    assert len(calls) == 1
    # 화면이 보는 판 하나에서만 찾는다 (6차 F9) — 주소를 뺀 새 판이 지금 판이면 지금 판에는 없고, 예전 판 보기에는 있다
    login(client, "chief")
    assert client.put(f"/api/pages/{pid}", json={"base_version_no": v + 1, "title": "링크 글", "body": doc("없음")}).status_code == 200
    login(client, "lee")
    assert client.get("/api/link-preview", params={"url": url, "page_id": pid}).json()["ok"] is False
    assert client.get("/api/link-preview", params={"url": url, "page_id": pid, "version_no": v + 1}).json()["title"] == "제목"
    assert client.get("/api/link-preview", params={"url": url, "page_id": pid, "version_no": v}).json()["ok"] is False


def test_dns_lookup_is_bounded_by_the_fetch_deadline(monkeypatch):
    """답하지 않는 DNS 가 가져오기 자리를 마감보다 오래 붙잡지 못한다 (6차 F32)"""
    import time
    monkeypatch.setattr(link_preview.socket, "getaddrinfo", lambda *a, **k: time.sleep(2) or [])
    t = time.monotonic()
    with pytest.raises(link_preview.PreviewError) as e:
        link_preview._public_ip("slow.example", 443, 0.2)
    assert str(e.value) == "timeout" and time.monotonic() - t < 1


def test_cached_preview_is_bound_to_the_page_it_was_fetched_for(env, monkeypatch):
    """남이 미리 본 주소인지 자기 페이지로 알아낼 수 없다 (6차 F25 · F26)"""
    from tests.helpers import add_user
    client, _, settings = setup_with_member(env)
    _turn(client, "on")
    calls: list[str] = []
    monkeypatch.setattr(link_preview, "fetch", lambda u: calls.append(u) or Preview(u, "제목", None, None, None, None))
    url = "https://example.com/secret-plan"
    theirs = new_page(client, "남의 글")
    r = client.get("/api/link-preview", params={"url": url, "page_id": theirs, "mode": "edit"}).json()
    assert r["title"] == "제목" and len(calls) == 1
    add_user(settings, "lee")
    login(client, "lee")
    mine = client.post("/api/projects/personal", json={}).json()["id"]
    pid = new_page(client, "내 글", project_id=mine)
    v = client.get(f"/api/pages/{pid}").json()["version_no"]
    client.put(f"/api/pages/{pid}", json={"base_version_no": v, "title": "내 글", "body": doc(url)})
    assert client.get("/api/link-preview", params={"url": url, "page_id": pid}).json()["ok"] is False  # 보기 — 캐시를 주지 않는다
    assert client.get("/api/link-preview", params={"url": url, "page_id": pid, "mode": "edit"}).json()["title"] == "제목"
    assert len(calls) == 2  # 편집 — 남의 캐시를 주지 않고 새로 가져왔다
    # 축소본도 볼 수 있는 페이지를 위해 가져온 것만
    from app.db import connect
    c = connect(settings.db_path)
    c.execute("UPDATE link_previews SET image = x'00', image_type = 'image/png'")
    prev_id = c.execute("SELECT id FROM link_previews").fetchone()[0]
    c.close()
    from app.system_api import _image_key
    k = _image_key(url)
    assert client.get(f"/api/link-previews/{prev_id}/image", params={"page_id": pid, "k": k}).status_code == 200
    assert client.get(f"/api/link-previews/{prev_id}/image", params={"k": k}).status_code == 404
