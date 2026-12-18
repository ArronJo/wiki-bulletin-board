"""링크 미리보기 — 외부 페이지의 OG(Open Graph) 정보 가져오기 (FR-144).

서버가 사용자가 넣은 주소에 직접 접속한다. 그래서 내부망을 들여다보는 통로(SSRF — 서버 요청 위조)가 되지 않게 막는다.

| 막는 것 | 어떻게 |
|---|---|
| 내부 주소 (127.0.0.1 · 10.x · 169.254.x · ::1 …) | 이름을 IP 로 바꾼 뒤 **모든** IP 가 공인(is_global)일 때만 접속한다 |
| 이름 확인과 접속 사이에 IP 가 바뀌는 것 (DNS rebinding) | 확인한 그 IP 로 직접 접속한다. 인증서는 원래 호스트 이름으로 확인한다 |
| 다른 포트 훑기 | 80 · 443 만 |
| 리다이렉트로 내부로 넘어가기 | 리다이렉트를 직접 따라가며 매번 위 확인을 다시 한다 (최대 LINK_PREVIEW_MAX_REDIRECTS) |
| 큰 응답 · 느린 응답 | 크기 상한까지만 읽고, 접속 · 읽기마다 제한 시간 |
| 주소 안의 계정 정보 (`https://id:pw@…`) | 거절 |

- HTTP 는 파이썬 표준 http.client, HTML 은 표준 html.parser, 이미지는 pillow 로 읽는다 (새 패키지 없음).
  여기서 하는 일은 접속할 IP 를 고르는 것뿐이다 — HTTP · TLS · HTML 해석은 직접 만들지 않는다.
- 대표 이미지는 서버가 받아 pillow 로 다시 그려 축소본만 둔다. 보는 사람의 브라우저는 외부 사이트에 접속하지 않는다.
- https 인증서는 인증 기관(CA) 묶음으로 확인한다 (configure). 무엇을 쓰는지 기동 로그 `link_preview_ca = …` 에 찍는다.
  python.org 의 macOS 파이썬은 묶음을 갖고 오지 않아 비어 있다 — 그러면 운영체제의 묶음 파일을 쓴다.
  어느 것도 없으면 https 미리보기는 모두 실패한다 (인증서 확인을 끄지 않는다).
"""

from __future__ import annotations

import http.client
import io
import ipaddress
import socket
import ssl
import threading
import time
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

from PIL import Image

from .policy import (
    LINK_PREVIEW_IMAGE_BOX,
    LINK_PREVIEW_MAX_HTML_BYTES,
    LINK_PREVIEW_MAX_IMAGE_BYTES,
    LINK_PREVIEW_MAX_PIXELS,
    LINK_PREVIEW_MAX_REDIRECTS,
    LINK_PREVIEW_TIMEOUT_SECONDS,
)

URL_MAX = 2048
TITLE_MAX = 200
DESCRIPTION_MAX = 300
SITE_NAME_MAX = 100
_USER_AGENT = "Mozilla/5.0 (compatible; WikiLinkPreview/1.0)"
_PORTS = {"http": 80, "https": 443}
_IMAGE_FORMATS = {"PNG", "JPEG", "GIF", "WEBP"}


class PreviewConfigError(RuntimeError):
    """CA 묶음 설정이 잘못됐다 (기동을 멈춘다)."""


class PreviewError(Exception):
    """가져오지 못했다. 메시지는 화면에 보이지 않는다 (감사 로그 · 캐시용 짧은 사유)."""


@dataclass
class Preview:
    url: str
    title: str | None
    description: str | None
    site_name: str | None
    image: bytes | None
    image_type: str | None


# ---------------------------------------------------------------- 주소 확인

def check_url(url: str) -> str:
    """미리보기를 가져올 수 있는 주소인지. 정리한 주소를 돌려준다."""
    if not isinstance(url, str):
        raise PreviewError("not_string")
    u = url.strip()
    if not u or len(u) > URL_MAX or any(c.isspace() or ord(c) < 32 for c in u):
        raise PreviewError("bad_url")
    parts = urlsplit(u)
    if parts.scheme.lower() not in _PORTS or not parts.hostname:
        raise PreviewError("bad_scheme")
    if parts.username is not None or parts.password is not None:
        raise PreviewError("userinfo")
    try:
        port = parts.port
    except ValueError:
        raise PreviewError("bad_port") from None
    if port is not None and port != _PORTS[parts.scheme.lower()]:
        raise PreviewError("port_not_allowed")
    if not u.isascii():
        # 한글 경로 · 검색어 · 도메인은 흔하다 — 막지 않고 브라우저처럼 바꾼다 (경로 · 검색어는 %인코딩, 도메인은 IDNA).
        # 그대로 두면 접속을 연 뒤 요청 줄을 ASCII 로 만들다 예외가 나서, 사람별 횟수 · 감사 기록 없이 끝났다 (보안 점검 F24)
        try:
            host = parts.hostname.encode("idna").decode("ascii")
        except UnicodeError:
            raise PreviewError("bad_host") from None
        netloc = host + (f":{port}" if port is not None else "")
        keep = "/%:@!$&'()*+,;=-._~"
        u = urlunsplit((parts.scheme, netloc, quote(parts.path, safe=keep), quote(parts.query, safe=keep + "?"),
                        quote(parts.fragment, safe=keep + "?")))
    return u


# IPv4 를 싸서 나르는 IPv6 구간 — is_global 은 참이지만 변환 장비가 있으면 안쪽 IPv4 로 닿는다
_TUNNELS = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("64:ff9b:1::/48"),  # NAT64
            ipaddress.ip_network("2002::/16"), ipaddress.ip_network("2001::/32"))            # 6to4 · Teredo


def _resolve(host: str, port: int, timeout: float | None) -> list:
    """getaddrinfo 에 시간 상한을 건다. getaddrinfo 는 스스로 시간 상한이 없어, 답하지 않는 DNS 가 가져오기 자리를 가져오기
    마감보다 오래 붙잡았다 (6차 F32). 넘으면 기다리기만 그만둔다 — 조회 스레드는 OS 의 DNS 시간 상한에 끝난다"""
    if timeout is None:
        return socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    box: dict = {}

    def run() -> None:
        try:
            box["ok"] = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except (socket.gaierror, UnicodeError, OSError) as e:
            box["err"] = e

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(timeout)
    if "ok" in box:
        return box["ok"]
    if "err" in box:
        raise box["err"]
    raise PreviewError("timeout")


def _public_ip(host: str, port: int, timeout: float | None = None) -> str:
    """이름 → IP. 하나라도 공인 주소가 아니면 거절한다 (섞여 있으면 어느 쪽으로 붙을지 모른다)."""
    try:
        infos = _resolve(host, port, timeout)
    except (socket.gaierror, UnicodeError, OSError):
        raise PreviewError("dns") from None
    ips = []
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%", 1)[0])
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if not ip.is_global or ip.is_multicast or any(ip in net for net in _TUNNELS):
            raise PreviewError("private_address")
        ips.append(str(ip))
    if not ips:
        raise PreviewError("dns")
    return ips[0]


# ---------------------------------------------------------------- 접속 (확인한 IP 로)

class _PinnedHTTP(http.client.HTTPConnection):
    def __init__(self, host: str, ip: str, port: int, timeout: float) -> None:
        super().__init__(host, port, timeout=timeout)
        self._ip = ip

    def connect(self) -> None:
        self.raw = self.sock = socket.create_connection((self._ip, self.port), self.timeout)


# 운영체제가 두는 CA 묶음 파일 (macOS · 데비안/우분투 · 레드햇 계열 순)
_SYSTEM_CA_FILES = ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt")
_ctx: ssl.SSLContext | None = None


def configure(ca_file: Path | None) -> str:
    """https 확인에 쓸 CA 묶음을 정한다. 기동 때 한 번. 무엇을 골랐는지 한 줄로 돌려준다 (기동 로그)."""
    global _ctx
    if ca_file is not None:
        if not ca_file.is_file():
            raise PreviewConfigError(f"WIKI_CA_FILE 이 없습니다: {ca_file}")
        ctx, source = ssl.create_default_context(cafile=str(ca_file)), f"WIKI_CA_FILE {ca_file}"
    else:
        ctx, source = ssl.create_default_context(), "파이썬 기본 저장소"
        if ctx.cert_store_stats()["x509_ca"] == 0:
            for f in _SYSTEM_CA_FILES:
                if Path(f).is_file():
                    ctx.load_verify_locations(cafile=f)
                    source = f"운영체제 묶음 {f}"
                    break
    n = ctx.cert_store_stats()["x509_ca"]
    _ctx = ctx
    if n == 0:
        return "없음 — https 미리보기가 모두 실패한다. WIKI_CA_FILE 로 CA 묶음 파일을 지정한다"
    return f"{source} · CA {n}개"


def _context() -> ssl.SSLContext:
    return _ctx or ssl.create_default_context()  # 인증서 · 호스트 이름 확인 켜짐


class _PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host: str, ip: str, port: int, timeout: float) -> None:
        self._ctx = _context()
        super().__init__(host, port, timeout=timeout, context=self._ctx)
        self._ip = ip

    def connect(self) -> None:
        self.raw = sock = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self._ctx.wrap_socket(sock, server_hostname=self.host)


def _cut(conn: http.client.HTTPConnection) -> None:
    """마감 시각에 연결을 끊는다 — 기다리던 읽기가 바로 실패한다.
    소켓 제한 시간은 '한 번 읽기' 마다 다시 재므로, 조금씩 흘려보내는 서버는 그것만으로는 못 끊는다."""
    conn.cut = True  # 아직 접속 중이면 (raw 없음) 접속 직후 _get 이 이 표시를 본다
    raw = getattr(conn, "raw", None)
    if raw is not None:
        try:
            raw.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


def _get(url: str, accept: str, max_bytes: int, deadline: float) -> tuple[str, str, bytes]:
    """(최종 주소, Content-Type, 본문 앞부분). 리다이렉트는 직접 따라가며 매번 주소를 다시 확인한다."""
    for _ in range(LINK_PREVIEW_MAX_REDIRECTS + 1):
        url = check_url(url)
        parts = urlsplit(url)
        scheme = parts.scheme.lower()
        host = parts.hostname or ""
        port = _PORTS[scheme]
        left = deadline - time.monotonic()
        if left <= 0:
            raise PreviewError("timeout")
        ip = _public_ip(host, port, left)  # DNS 조회도 마감 안에 (6차 F32)
        left = deadline - time.monotonic()
        if left <= 0:
            raise PreviewError("timeout")
        timeout = min(LINK_PREVIEW_TIMEOUT_SECONDS, left)
        conn = (_PinnedHTTPS if scheme == "https" else _PinnedHTTP)(host, ip, port, timeout)
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        guard = threading.Timer(left, _cut, (conn,))  # 응답 전체(TLS · 머리 · 본문)에 거는 마감
        guard.daemon = True
        guard.start()
        try:
            conn.connect()
            if getattr(conn, "cut", False):
                raise PreviewError("timeout")
            conn.request("GET", path, headers={
                "User-Agent": _USER_AGENT, "Accept": accept, "Accept-Language": "ko,en;q=0.8",
                "Accept-Encoding": "identity", "Connection": "close",
            })
            res = conn.getresponse()
            if res.status in (301, 302, 303, 307, 308):
                loc = res.getheader("Location")
                if not loc:
                    raise PreviewError("redirect_without_location")
                url = urljoin(url, loc)
                continue
            if res.status != 200:
                raise PreviewError(f"http_{res.status}")
            ctype = (res.getheader("Content-Type") or "").lower()
            body = res.read(max_bytes + 1)
            return url, ctype, body
        except (OSError, http.client.HTTPException, ValueError) as exc:  # ValueError: 요청 줄 · 머리글 글자 오류 (F24)
            if isinstance(exc, PreviewError):
                raise
            raise PreviewError("timeout" if getattr(conn, "cut", False) else type(exc).__name__) from None
        finally:
            guard.cancel()
            conn.close()
    raise PreviewError("too_many_redirects")


# ---------------------------------------------------------------- HTML 읽기

class _MetaParser(HTMLParser):
    """<head> 의 meta · title 만 모은다. </head> 나 <body> 를 만나면 그만 본다."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.title: str | None = None
        self.charset: str | None = None
        self._in_title = False
        self._title_buf: list[str] = []
        self.done = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.done:
            return
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "meta":
            if a.get("charset"):
                self.charset = a["charset"].strip()
            key = (a.get("property") or a.get("name") or "").strip().lower()
            if key and "content" in a and key not in self.meta:
                self.meta[key] = a["content"]
        elif tag == "title" and self.title is None:
            self._in_title = True
        elif tag == "body":
            self.done = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "title" and self._in_title:
            self._in_title = False
            self.title = "".join(self._title_buf)
        elif tag == "head":
            self.done = True

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_buf.append(data)


def _clip(v: str | None, n: int) -> str | None:
    if not v:
        return None
    t = " ".join(v.split())
    if not t:
        return None
    return t if len(t) <= n else t[: n - 1] + "…"


# 상대 사이트가 정하는 글자 인코딩은 이 목록만 받는다 (2026-12-08 보안 점검 F15).
# 파이썬 코덱 이름을 그대로 쓰면 'punycode' 처럼 길이의 제곱으로 느린 코덱을 상대가 고를 수 있다 — 목록 밖은 utf-8 로 읽는다
_CHARSETS = {"utf-8", "utf8", "euc-kr", "euckr", "cp949", "ks_c_5601-1987", "ks_c_5601", "x-windows-949", "windows-949",
             "iso-8859-1", "latin1", "latin-1", "us-ascii", "ascii", "windows-1252", "cp1252",
             "shift_jis", "shift-jis", "sjis", "euc-jp", "iso-2022-jp", "gb2312", "gbk", "gb18030", "big5"}


def _decode(body: bytes, ctype: str) -> str:
    charset = None
    if "charset=" in ctype:
        charset = ctype.split("charset=", 1)[1].split(";", 1)[0].strip().strip('"')
    if not charset:
        head = body[:4096].decode("ascii", errors="ignore").lower()
        i = head.find("charset=")
        if i >= 0:
            charset = head[i + 8 : i + 40].strip("\"' ").split('"')[0].split("'")[0].split(";")[0].split(">")[0].split(" ")[0]
    if charset and charset.lower() not in _CHARSETS:
        charset = None
    for enc in (charset, "utf-8"):
        if not enc:
            continue
        try:
            return body.decode(enc, errors="replace")
        except LookupError:
            continue
    return body.decode("utf-8", errors="replace")


def parse_html(body: bytes, ctype: str, base_url: str) -> tuple[str | None, str | None, str | None, str | None]:
    """(제목, 설명, 사이트 이름, 대표 이미지 주소)."""
    p = _MetaParser()
    try:
        p.feed(_decode(body, ctype))
    except Exception:  # noqa: BLE001 — 깨진 HTML 이어도 읽은 데까지 쓴다
        pass
    m = p.meta
    title = _clip(m.get("og:title") or m.get("twitter:title") or p.title, TITLE_MAX)
    desc = _clip(m.get("og:description") or m.get("twitter:description") or m.get("description"), DESCRIPTION_MAX)
    site = _clip(m.get("og:site_name"), SITE_NAME_MAX)
    image = (m.get("og:image:secure_url") or m.get("og:image") or m.get("twitter:image") or "").strip()
    image_url = urljoin(base_url, image) if image else None
    return title, desc, site, image_url


# ---------------------------------------------------------------- 대표 이미지

def thumbnail(data: bytes) -> tuple[bytes, str]:
    """받은 이미지를 pillow 로 열어 축소본을 다시 만든다 (원본 바이트를 그대로 내보내지 않는다)."""
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.format not in _IMAGE_FORMATS:
                raise PreviewError("image_format")
            w, h = im.size
            if w * h > LINK_PREVIEW_MAX_PIXELS:
                raise PreviewError("image_pixels")
            im.seek(0)
            im = im.convert("RGBA") if im.mode in ("P", "LA", "RGBA") else im.convert("RGB")
            im.thumbnail((LINK_PREVIEW_IMAGE_BOX, LINK_PREVIEW_IMAGE_BOX))
            out = io.BytesIO()
            if im.mode == "RGBA":
                im.save(out, "PNG", optimize=True)
                return out.getvalue(), "image/png"
            im.save(out, "JPEG", quality=82)
            return out.getvalue(), "image/jpeg"
    except PreviewError:
        raise
    except Exception:  # noqa: BLE001 — pillow 는 형식마다 다른 예외를 낸다
        raise PreviewError("image_broken") from None


# ---------------------------------------------------------------- 한 번에

def fetch(url: str) -> Preview:
    """주소 하나의 미리보기. 실패하면 PreviewError."""
    deadline = time.monotonic() + LINK_PREVIEW_TIMEOUT_SECONDS * 2
    final, ctype, body = _get(url, "text/html,application/xhtml+xml;q=0.9,*/*;q=0.1",
                              LINK_PREVIEW_MAX_HTML_BYTES, deadline)
    if "html" not in ctype:
        raise PreviewError("not_html")
    title, desc, site, image_url = parse_html(body[:LINK_PREVIEW_MAX_HTML_BYTES], ctype, final)
    if not (title or desc):
        raise PreviewError("no_meta")
    image = image_type = None
    if image_url:
        # 대표 이미지는 덤이다 — 못 가져와도 글자 미리보기는 보인다
        try:
            _, itype, data = _get(image_url, "image/*", LINK_PREVIEW_MAX_IMAGE_BYTES, deadline + LINK_PREVIEW_TIMEOUT_SECONDS)
            if len(data) <= LINK_PREVIEW_MAX_IMAGE_BYTES and itype.startswith("image/"):
                image, image_type = thumbnail(data)
        except PreviewError:
            pass
    return Preview(url=url, title=title, description=desc, site_name=site, image=image, image_type=image_type)
