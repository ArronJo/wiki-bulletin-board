"""2026-12-08 보안 점검에서 넣은 방어 — 가져오기 경로 · 링크 미리보기 마감 · 파일 이름 시각 · 요청 수 상한."""

from __future__ import annotations

import http.server
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

from app import data_jobs, link_preview, project_io
from app.errors import ApiError
from app.signup_api import SignupThrottle


@pytest.mark.parametrize("name", ["top/D:/dir/evil.bat", "top/C:evil", "top/a.txt:stream", "top/../x", "top/a\x00b", "top"])
def test_import_path_rejects_drive_stream_and_parent(name):
    with pytest.raises(ApiError):
        data_jobs._safe_rel(name)


def test_import_path_keeps_normal_names_and_stays_under_base(tmp_path):
    rel = data_jobs._safe_rel("고른 폴더/space/pages.jsonl")
    assert rel == "space/pages.jsonl"
    assert data_jobs._under(tmp_path, rel) == tmp_path / "space" / "pages.jsonl"
    with pytest.raises(ApiError):
        data_jobs._under(tmp_path / "files", "../outside")


def test_link_preview_cuts_trickling_server(monkeypatch):
    """한 번 읽기마다 제한 시간 안에 조금씩 보내는 서버 — 소켓 제한 시간만으로는 끝나지 않는다. 마감에서 끊는다."""
    stop = threading.Event()

    class Slow(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", "100000")
            self.end_headers()
            try:
                while not stop.is_set():
                    self.wfile.write(b"a")
                    self.wfile.flush()
                    time.sleep(0.2)
            except OSError:
                pass

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.setattr(link_preview, "_PORTS", {"http": srv.server_address[1], "https": 443})
        monkeypatch.setattr(link_preview, "_public_ip", lambda host, port, timeout=None: "127.0.0.1")
        began = time.monotonic()
        try:
            _, _, body = link_preview._get("http://slow.example/", "text/html", 100000, time.monotonic() + 1.0)
        except link_preview.PreviewError:
            body = b""
        assert time.monotonic() - began < 4  # 마감(1초) 근처에서 돌아온다 — 100000 바이트를 다 기다리면 몇 시간
        assert len(body) < 100000
    finally:
        stop.set()
        srv.shutdown()
        srv.server_close()


@pytest.mark.parametrize("ip", ["64:ff9b::7f00:1", "2002:7f00:1::1"])
def test_link_preview_rejects_ipv4_carrying_ranges(monkeypatch, ip):
    monkeypatch.setattr(link_preview.socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", (ip, 80, 0, 0))])
    with pytest.raises(link_preview.PreviewError):
        link_preview._public_ip("x.example", 80)


def test_imported_time_must_be_iso_and_not_in_future():
    assert project_io._time_or_none("2026-01-02T03:04:05Z") == "2026-01-02T03:04:05Z"
    future = (datetime.now(timezone.utc) + timedelta(days=400)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for bad in (future, "어제", "2026-01-02", 5, None):
        assert project_io._time_or_none(bad) is None


def test_throttle_counts_per_address_within_window():
    t = SignupThrottle(2, timedelta(minutes=1))
    at = datetime(2026, 12, 8, tzinfo=timezone.utc)
    assert t.allow("203.0.113.7", at) and t.allow("203.0.113.7", at)
    assert not t.allow("203.0.113.7", at)
    assert t.allow("203.0.113.8", at)
    assert t.allow("203.0.113.7", at + timedelta(minutes=1))
