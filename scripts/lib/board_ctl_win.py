"""Windows 용 위키 서버 제어 — scripts/board-ctl.sh 와 같은 명령 · 같은 환경변수. 입구는 scripts/board-ctl.bat.

    nginx   : WIKI_WEB_HOST:WIKI_WEB_PORT (기본 127.0.0.1:3300, HTTPS) — 브라우저가 접속하는 곳
    Next.js : 127.0.0.1:WIKI_NEXT_PORT (3310)  — nginx 만 접속
    FastAPI : 127.0.0.1:WIKI_API_PORT (8300)   — Next.js · 동기화 서버 · nginx(대용량 업로드)만 접속
    동기화  : 127.0.0.1:WIKI_COLLAB_PORT (8310) — nginx /collab 만 접속

board-ctl.sh 와 다른 점 (Windows 라서):
  - 관리 프로세스는 콘솔 없는 분리 프로세스로 띄운다 (setsid 대신). 창을 닫아도 서버는 돈다
  - stop 은 신호(SIGTERM) 대신 데이터 폴더 run/stop.request 파일로 알린다. 관리 프로세스가 1초마다 보고 넷을 함께 멈춘다
  - 자체 서명 인증서는 openssl 대신 파이썬 cryptography(운영 가상환경에 이미 있음)로 만든다. 내용은 같다
    (RSA 2048 · SHA-256 · 825일 · CN=wiki · SAN · serverAuth · CA:FALSE)
  - branding.env 는 bash 로 읽지 않고 직접 해석한다. 이름=값 · 따옴표 · 주석만 받는다 ($ 펼치기는 받지 않는다)
  - 내 PC 전용 PWA 모드(scripts/pwa-local.sh)는 없다 — unix 소켓을 쓰는데 nginx for Windows 는 unix 소켓을 받지 않는다
"""

from __future__ import annotations

import ctypes
import os
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from env_file import parse_env_file  # 같은 폴더 — branding.env 를 명령 실행 없이 읽는다 (board-ctl.sh 와 같은 파서, L16)

ROOT = Path(__file__).resolve().parents[2]
SELF = Path(__file__).resolve()
VENV_PY = ROOT / "backend" / ".venv-win" / "Scripts" / "python.exe"

ENV = os.environ

# 서버 설정 파일 (conf/server.env) — board-ctl.sh 와 같다: 한 번 적어 두면 기동마다 읽고, 환경변수로 준 값이 이긴다
SERVER_FILE = Path(ENV.get("WIKI_SERVER_FILE") or ROOT / "conf" / "server.env")
SERVER_KEYS = ("WIKI_WEB_HOST", "WIKI_WEB_PORT", "WIKI_TLS", "WIKI_TLS_CERT_MODE", "WIKI_TLS_NAMES")
if SERVER_FILE.is_file():
    try:
        _vals = parse_env_file(SERVER_FILE)
    except (OSError, ValueError, UnicodeDecodeError) as _e:
        print(f"[board-ctl] 오류: 서버 설정 파일을 읽지 못했습니다: {SERVER_FILE}", file=sys.stderr)
        print(f"[board-ctl]   {_e}", file=sys.stderr)
        print("[board-ctl] 대안: 파일을 고치거나(형식: conf/server.env.example) 이름을 바꿔 치우고 다시 실행하세요", file=sys.stderr)
        sys.exit(1)
    for _k in SERVER_KEYS:
        if _vals.get(_k) and not ENV.get(_k):
            ENV[_k] = _vals[_k]

API_PORT = int(ENV.get("WIKI_API_PORT", "8300"))
WEB_PORT = int(ENV.get("WIKI_WEB_PORT", "3300"))
WEB_HOST = ENV.get("WIKI_WEB_HOST", "127.0.0.1")
# 접속 주소 · 인증서 이름은 nginx 설정에 그대로 들어간다 — 따옴표 · ; · { } 가 섞이면 설정 문법을 끼워 넣을 수 있었다
# (보안 점검 3차 후속, board-ctl.sh NAME_RE 와 같다). 주소 · 이름에 쓰는 글자만 받는다
NAME_RE = re.compile(r"[][A-Za-z0-9.:-]+")
for _n in [WEB_HOST, *filter(None, (x.strip() for x in ENV.get("WIKI_TLS_NAMES", "").split(",")))]:
    if not NAME_RE.fullmatch(_n):
        print(f"[board-ctl] 오류: 접속 주소 · 인증서 이름에 쓸 수 없는 글자가 있습니다: {_n!r} (WIKI_WEB_HOST · WIKI_TLS_NAMES)",
              file=sys.stderr)
        print("[board-ctl] 대안: conf\\server.env 나 환경변수에서 IP · 이름(영문 · 숫자 · . : - [ ])으로 고친 뒤 다시 실행하세요",
              file=sys.stderr)
        sys.exit(1)
NEXT_PORT = int(ENV.get("WIKI_NEXT_PORT", "3310"))
COLLAB_PORT = int(ENV.get("WIKI_COLLAB_PORT", "8310"))
NGINX = ENV.get("WIKI_NGINX", "nginx")
DATA_DIR = Path(ENV.get("WIKI_DATA_DIR") or ROOT.parent / f"{ROOT.name}-data").resolve()
RUN_DIR = DATA_DIR / "run"
LOG_DIR = DATA_DIR / "logs"
PID_FILE = RUN_DIR / "board.pid"
STOP_FILE = RUN_DIR / "stop.request"
CONSOLE = RUN_DIR / "console.log"
BODY_MAX = "11m"          # lib/nginx.conf.template 의 client_max_body_size 설명 참고
IMPORT_BODY_MAX = "520m"  # backend/app/policy.py IMPORT_MAX_BYTES(512MB) + multipart 여유분
IP_UPLOAD_MAX = "1030m"   # backend/app/policy.py IP_LOCATION_UPLOAD_MAX_BYTES(1GB) + 여유분
TLS_LEVEL = (ENV.get("WIKI_TLS") or "5").strip()   # HTTPS 키 교환 보안 수준 — 0(끔, 시험 전용) · 3 · 5. 수준마다 scripts/lib/nginx-tls-level<수준>.conf (board-ctl.sh 와 같다)
# 0 · 3 · 5 가 아닌 값 — board-ctl.sh 와 같다 (2026-12-18 요청자 결정): 1 은 예전 '켜기' 라 5, 2 · 4 는 한 단계 아래, 그 밖은 기동하지 않는다
_TLS_FIX = {
    "1": ("5", "WIKI_TLS=1 은 예전 값(HTTPS 켜기)입니다 — 보안 수준 5 로 봅니다. conf\\server.env 의 WIKI_TLS 를 5 로 고치세요"),
    "2": ("0", "WIKI_TLS=2 — 보안 수준은 0 · 3 · 5 입니다. 한 단계 아래인 0(HTTPS 끔, 시험 전용)으로 봅니다. HTTPS 를 쓰려면 3 이나 5 로 고치세요"),
    "4": ("3", "WIKI_TLS=4 — 보안 수준은 0 · 3 · 5 입니다. 한 단계 아래인 3 으로 봅니다. conf\\server.env 의 WIKI_TLS 를 3 이나 5 로 고치세요"),
}
if TLS_LEVEL in _TLS_FIX:
    TLS_LEVEL, _why = _TLS_FIX[TLS_LEVEL]
    print(f"[board-ctl] 경고: {_why}", file=sys.stderr)
elif TLS_LEVEL not in ("0", "3", "5"):
    print(f"[board-ctl] 오류: WIKI_TLS={TLS_LEVEL} — HTTPS 보안 수준은 0(끔) · 3 · 5 중 하나입니다", file=sys.stderr)
    print("[board-ctl] 대안: conf\\server.env 의 WIKI_TLS 를 5 로 고치세요 (수준 5 를 지원하지 않는 브라우저는 수준 3 으로 붙습니다)", file=sys.stderr)
    sys.exit(1)
TLS = TLS_LEVEL != "0"


def _key_dir() -> Path | None:
    """키 폴더 — 위치는 backend/app/config.py 하나가 정한다 (conf/keys.env 의 WIKI_KEY_DIR). 인증서도 여기 tls.crt · tls.key · tls-mldsa-87.crt · tls-mldsa-87.key"""
    sys.path.insert(0, str(ROOT / "backend"))
    try:
        from app.config import load_settings

        return load_settings().key_folder
    except Exception:  # noqa: BLE001 — 설정 오류는 start 가 다시 확인해 까닭을 보여 준다
        return None


KEY_DIR = _key_dir()
TLS_CERT = (KEY_DIR or DATA_DIR) / "tls.crt"
TLS_KEY = (KEY_DIR or DATA_DIR) / "tls.key"
# 양자내성(ML-DSA-87) 인증서 — RSA 인증서와 함께 건다. nginx 가 브라우저가 지원하는 쪽을 골라 내준다 (docs/design/03 §2-8)
TLS_PQ_CERT = (KEY_DIR or DATA_DIR) / "tls-mldsa-87.crt"
TLS_PQ_KEY = (KEY_DIR or DATA_DIR) / "tls-mldsa-87.key"
# 서버 인증서 모드 — both(RSA + ML-DSA, 기본) · mldsa(ML-DSA 만) · rsa(기관 인증서를 넣었을 때). 값 검사는 backend/app/config.py (03 §2-8)
TLS_CERT_MODE = (ENV.get("WIKI_TLS_CERT_MODE") or "both").strip().lower().replace("-", "").replace("_", "")
TLS_CERTS = RUN_DIR / "tls-certs.conf"   # nginx 에 거는 인증서 줄 — ensure_cert 가 모드대로 쓴다
TLS_CA = RUN_DIR / "tls-ca.pem"   # 상태 확인이 믿을 인증서 묶음 (모드가 거는 인증서 전부).
# 상태 확인은 이 스크립트를 돌리는 파이썬의 ssl 로 한다 — 그 파이썬의 OpenSSL 이 ML-DSA 를 모르면(3.5 미만) 실패할 때 node 로 한 번 더 본다 (health_body)
TLS_DAYS = 825            # Apple 기기가 서버 인증서로 받아 주는 최대 유효 기간
START_WAIT = 90           # start 가 응답을 기다리는 최대 초 (Windows 는 첫 기동이 느리다)
STOP_WAIT = 20
BRAND_FILE = Path(ENV.get("WIKI_BRANDING_FILE") or ROOT / "conf" / "branding.env")
DEV = ENV.get("WIKI_DEV", "0") == "1"

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000

USAGE = f"""사용법: board-ctl.bat <명령>

  start [dev] [mldsa|both|rsa]
                 서버를 백그라운드로 띄운다 (nginx · Next.js · FastAPI · 동기화)
                 dev: 개발 모드 — Next.js 를 빌드본 대신 'next dev' 로 (고친 코드가 빌드 없이 바로 반영).
                      운영에는 쓰지 않는다. 끝나면 stop 후 build.bat · start
                 mldsa|both|rsa: 서버 인증서 모드 — 이번 기동에만 WIKI_TLS_CERT_MODE 대신 쓴다 (없으면 그 변수, 기본 both).
                      nginx 의 OpenSSL 이 ML-DSA 를 모르면(3.5 미만) both 로 띄운다. 예) start dev both
  stop           서버를 멈춘다
  restart [dev] [mldsa|both|rsa]
                 stop 후 start (같은 인자)
  status         네 서버의 포트와 상태 (종료코드: 0 돌고 있음 · 3 멈춤 · 1 일부만 돌거나 이상)
  tail [줄수]    콘솔 출력을 따라 본다 (기본 50줄. Ctrl+C 로 빠져나옴. 서버는 계속 돈다)
  help           이 안내

주소   : {WEB_HOST}:{WEB_PORT}
데이터 : {DATA_DIR}
키     : {KEY_DIR or "(모름 — 먼저 build.bat, conf/keys.env 확인)"}
콘솔   : {CONSOLE}
설명   : docs/05. 실행.md"""


def err(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


# CVE-2026-143945 — V8 JSON.parse use-after-free. 영향: Node 26 ~ 26.15.0, 27.0.0-alpha ~ alpha.0.3.0 (22 · 24 는 영향 없음).
# 잘못된 JSON 하나로 Next.js · 동기화 서버가 죽는다(DoS). 권고문: https://nodejs.org/en/blog/vulnerability/december-2026-json-parse-vulnerability
# board-ctl.sh 의 node_vulnerable 과 같은 규칙이다
NODE_ADVISORY = "https://nodejs.org/en/blog/vulnerability/december-2026-json-parse-vulnerability"


def node_vulnerable(version: str) -> bool:
    """'v26.15.0' 같은 node 버전이 CVE-2026-143945 영향 범위인가. 읽지 못하는 형식은 False."""
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)(?:-(.+))?", version.strip())
    if not m:
        return False
    major, minor, patch, pre = int(m[1]), int(m[2]), int(m[3]), m[4]
    if major == 26:
        return (minor, patch) <= (15, 0)
    if major == 27 and (minor, patch) == (0, 0) and pre:
        a = re.fullmatch(r"alpha\.(\d+)\.(\d+)\.(\d+)", pre)
        return bool(a) and (int(a[1]), int(a[2]), int(a[3])) <= (0, 3, 0)
    return False


def node_version_ok() -> bool:
    try:
        ver = subprocess.run(["node", "-v"], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        ver = ""
    if node_vulnerable(ver):
        err(f"node {ver} 는 CVE-2026-143945(JSON.parse 메모리 손상) 영향 버전이라 띄우지 않습니다.")
        err("대안: Node.js 26.15.1 이상(또는 24 · 22 LTS)으로 올린 뒤 다시 시작하세요.")
        err(f"권고문: {NODE_ADVISORY}")
        return False
    return True


# ---------- 프로세스 · 포트 ----------

_k32 = ctypes.WinDLL("kernel32", use_last_error=True) if sys.platform == "win32" else None


def _proc_image(pid: int) -> str | None:
    """살아 있는 프로세스의 실행 파일 경로. 없거나 끝났으면 None"""
    h = _k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        code = ctypes.c_ulong()
        if not _k32.GetExitCodeProcess(h, ctypes.byref(code)) or code.value != 259:  # STILL_ACTIVE
            return None
        buf = ctypes.create_unicode_buffer(1024)
        size = ctypes.c_ulong(len(buf))
        if not _k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return ""
        return buf.value
    finally:
        _k32.CloseHandle(h)


def alive(pid: int) -> bool:
    return _proc_image(pid) is not None


def running_pid() -> int | None:
    """PID 파일의 프로세스가 살아 있고 운영 가상환경 파이썬이면 그 PID (PID 재사용으로 남의 프로세스를 잡지 않게)"""
    try:
        pid = int(PID_FILE.read_text().strip())
    except (OSError, ValueError):
        return None
    img = _proc_image(pid)
    if img is None:
        return None
    if img and Path(img).resolve() != VENV_PY.resolve():
        return None
    return pid


def port_busy(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


def has_ipv6_loopback() -> bool:
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as s:
            s.bind(("::1", 0))
        return True
    except OSError:
        return False


def guard_ipv6_loopback() -> bool:
    """HTTPS 방식이 [::1] 도 함께 잡아야 하는가 — board-ctl.sh guard_ipv6_loopback 과 같다 (6차 F36)"""
    return TLS and WEB_HOST in ("127.0.0.1", "0.0.0.0") and has_ipv6_loopback()


def port_busy6(port: int) -> bool:
    with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        return s.connect_ex(("::1", port)) == 0


def busy_ports() -> list:
    out: list = [p for p in (WEB_PORT, NEXT_PORT, API_PORT, COLLAB_PORT) if port_busy(p)]
    if guard_ipv6_loopback() and port_busy6(WEB_PORT):
        out.append(f"[::1]:{WEB_PORT}")
    return out


def listen_pids() -> dict[int, list[int]]:
    """포트 → 그 포트에서 듣는 PID (netstat)"""
    out: dict[int, list[int]] = {}
    try:
        text = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, errors="replace").stdout
    except OSError:
        return out
    for line in text.splitlines():
        cols = line.split()
        if len(cols) >= 5 and cols[0] == "TCP" and cols[3] == "LISTENING":
            try:
                port = int(cols[1].rsplit(":", 1)[1])
                pid = int(cols[4])
            except (IndexError, ValueError):
                continue
            out.setdefault(port, [])
            if pid not in out[port]:
                out[port].append(pid)
    return out


def _parents() -> dict[int, int]:
    """프로세스 번호 → 부모 번호 (Toolhelp32 스냅샷). 실패하면 빈 표"""
    from ctypes import wintypes

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]

    _k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snap = _k32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if not snap or snap == wintypes.HANDLE(-1).value:
        return {}
    out: dict[int, int] = {}
    try:
        e = PROCESSENTRY32W()
        e.dwSize = ctypes.sizeof(e)
        ok = _k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            out[e.th32ProcessID] = e.th32ParentProcessID
            ok = _k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        _k32.CloseHandle(snap)
    return out


def _started(pid: int) -> int | None:
    """프로세스가 만들어진 시각 (FILETIME 정수). 열지 못하면 None — 다른 계정의 프로세스는 대개 열리지 않는다"""
    from ctypes import wintypes

    _k32.OpenProcess.restype = wintypes.HANDLE
    h = _k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        c, x, k, u = (ctypes.c_ulonglong() for _ in range(4))
        ok = _k32.GetProcessTimes(wintypes.HANDLE(h), ctypes.byref(c), ctypes.byref(x), ctypes.byref(k), ctypes.byref(u))
        return c.value if ok else None
    finally:
        _k32.CloseHandle(wintypes.HANDLE(h))


def _descends(pid: int, root: int, parents: dict[int, int]) -> bool:
    """pid 가 root 의 자손인가. 부모 번호는 부모가 끝난 뒤에도 그대로 남아, 그 번호를 나중에 받은 프로세스를 부모로 잘못 볼 수 있다
    (보안 점검 4차 F8 — 다른 계정이 남긴 고아 프로세스가 우리 자식으로 통과했다). 그래서 단계마다 부모가 자식보다 먼저
    만들어졌는지 본다. 시각을 읽지 못하면 자손이 아니다"""
    for _ in range(10):  # 가상환경 python.exe 는 진짜 파이썬을 자식으로 띄운다 — 자식이 포트를 잡는다
        if pid == root:
            return True
        parent = parents.get(pid, 0)
        if parent in (0, 4):
            return False
        born, parent_born = _started(pid), _started(parent)
        if born is None or parent_born is None or parent_born > born:
            return False
        pid = parent
    return False


def wait_owned(name: str, port: int, proc: subprocess.Popen) -> bool:
    """방금 띄운 프로세스가 자기 포트를 잡을 때까지 기다린다. 다른 프로세스가 잡았으면 False (보안 점검 3차 F14).
    예전에는 넷을 한꺼번에 띄워, FastAPI 가 포트를 잡기 전(기동 처리에 몇 초) 같은 PC 의 다른 계정이 그 포트를 먼저 잡으면
    동기화 서버 · Next.js · nginx 가 collab.key · 로그인 쿠키 · 프록시 표를 그쪽으로 보냈다"""
    for _ in range(START_WAIT * 5):
        if proc.poll() is not None:
            err(f"오류: {name} 이(가) 기동 중에 멈췄습니다 (포트 {port}).")
            err("대안: board-ctl.bat tail 로 콘솔 출력을 확인하세요")
            return False
        if port_busy(port):
            owners = listen_pids().get(port, [])
            parents = _parents()
            if owners and all(_descends(o, proc.pid, parents) for o in owners):
                return True
            err(f"오류: 포트 {port} 를 {name} 이(가) 아닌 프로세스(PID {' · '.join(map(str, owners)) or '?'})가 잡았습니다 — "
                "그쪽으로 비밀값이 가지 않게 기동을 멈춥니다.")
            err(f"대안: 같은 PC 의 다른 계정이 띄운 프로그램일 수 있습니다. 확인: netstat -ano -p TCP | findstr :{port}")
            return False
        time.sleep(0.2)
    err(f"오류: {START_WAIT}초 안에 {name} 이(가) 포트 {port} 를 열지 않았습니다.")
    err("대안: board-ctl.bat tail 로 콘솔 출력을 확인하세요")
    return False


def restrict_dir(path: Path) -> bool:
    """폴더를 띄운 계정 · SYSTEM · Administrators 만 쓰게 한다 — 판정은 backend/app/winacl.py 한 곳 (keys create 도 쓴다)"""
    sys.path.insert(0, str(ROOT / "backend"))
    from app.winacl import AclError
    from app.winacl import restrict_dir as restrict

    try:
        restrict(path)
        return True
    except AclError as e:
        err(f"오류: {e}")
        err(f"대안: {e.hint}")
        return False


def kill_tree(pid: int) -> None:
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)


# ---------- 상태 확인 ----------

def health_url() -> str:
    host = "127.0.0.1" if WEB_HOST == "0.0.0.0" else WEB_HOST
    return f"{'https' if TLS else 'http'}://{host}:{WEB_PORT}/api/health"


# mldsa 모드 상태 확인용 — node 의 OpenSSL 로 접속한다. 인증서는 ca 로 검증한다 (파이썬 쪽과 같다)
_NODE_HEALTH = r"""
const [url, ca, ms] = process.argv.slice(1);
const req = require("https").get(url, { ca: require("fs").readFileSync(ca), timeout: Number(ms) }, (r) => {
  let b = ""; r.setEncoding("utf8"); r.on("data", (d) => (b += d)); r.on("end", () => process.stdout.write(b));
});
req.on("timeout", () => req.destroy(new Error("timeout")));
req.on("error", () => process.exit(1));
"""


def _node_health_body(ca: Path, timeout: float) -> str | None:
    node = shutil.which("node")
    if not node or not ca.is_file():
        return None
    try:
        r = subprocess.run([node, "-e", _NODE_HEALTH, health_url(), str(ca), str(int(timeout * 1000))],
                           capture_output=True, timeout=timeout + 5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 and r.stdout else None


def health_body(timeout: float = 2) -> str | None:
    ca = TLS_CA if TLS_CA.is_file() else TLS_CERT
    ctx = ssl.create_default_context(cafile=str(ca)) if TLS and ca.is_file() else None
    try:
        with urllib.request.urlopen(health_url(), timeout=timeout, context=ctx) as r:
            return r.read().decode("utf-8", "replace")
    except Exception:  # noqa: BLE001 — 응답이 없으면 없다고 본다
        pass
    # 이 파이썬의 OpenSSL 이 3.5 미만이면 ML-DSA 를 몰라 mldsa 모드 서버에 접속하지 못한다 (2026-12-19 실측: Windows 파이썬
    # 3.12.10 · OpenSSL 3.0.16 → handshake failure, 같은 PC node v24 · OpenSSL 3.5.7 → 200). 그때만 node 로 한 번 더 본다.
    # 모드로 가르지 않는다 — 'restart mldsa' 처럼 한 번만 준 모드는 뒤의 status 가 모른다. node 는 기동에 원래 필요하다
    if TLS and ssl.OPENSSL_VERSION_INFO < (3, 5):
        return _node_health_body(ca, timeout)
    return None


def healthy() -> bool:
    b = health_body()
    return bool(b and '"status":"ok"' in b.replace(" ", ""))


def base_url() -> str:
    return health_url().removesuffix("api/health")


def print_instances() -> None:
    lp = listen_pids()
    rows = [("1/4", "nginx", WEB_HOST, WEB_PORT), ("2/4", "Next.js", "127.0.0.1", NEXT_PORT),
            ("3/4", "FastAPI", "127.0.0.1", API_PORT), ("4/4", "동기화 (Hocuspocus)", "127.0.0.1", COLLAB_PORT)]
    total = sum(len(lp.get(p, [])) for *_, p in rows)
    print(f"  인스턴스: 프로그램 4개 · 프로세스 {total}개 (관리 프로세스 PID {running_pid() or '?'} 는 별도)")
    print("    번호 프로그램              주소             PID")
    for no, name, host, port in rows:
        pids = " · ".join(map(str, lp.get(port, []))) or "없음 (포트가 닫혀 있다)"
        print(f"    {no}  {name:<20} {f'{host}:{port}':<16} {pids}")


def print_urls() -> None:
    web = base_url()
    if TLS:
        pwa = f"{web} 에서 '앱 설치' — 브라우저가 인증서를 신뢰할 때만. 자체 서명이면 안 된다"
    else:
        pwa = "설치 안 됨 — https 가 아니다"
    print(f"  웹     : {web}")
    print(f"  PWA    : {pwa}")


# ---------- start ----------

def find_nginx() -> str | None:
    p = Path(NGINX)
    if p.is_file():
        return str(p)
    return shutil.which(NGINX)


def cmd_start() -> int:
    if KEY_DIR is None:  # 설정 오류면 까닭을 보여 준다
        subprocess.run([str(VENV_PY), "-X", "utf8", "-m", "app.keygen", "keydir"], cwd=str(ROOT / "backend"),
                       stdout=subprocess.DEVNULL)
        err("키 폴더를 정하지 못했습니다. 먼저 scripts\\build.bat 를 했는지, conf\\keys.env 가 맞는지 보세요.")
        return 1
    pid = running_pid()
    if pid:
        err(f"이미 돌고 있습니다 (PID {pid}). 다시 띄우려면: board-ctl.bat restart")
        return 1
    busy = busy_ports()
    if busy:
        err(f"포트가 이미 쓰이고 있어 띄우지 않습니다: {' '.join(map(str, busy))}")
        err("다른 프로그램이거나, 이 스크립트 밖에서 띄운 위키 서버일 수 있습니다 (WSL 에서 띄운 서버 포함).")
        lp = listen_pids()
        for p in busy:
            err(f"  {p}: PID {' · '.join(map(str, lp.get(p, []))) or '?'}")
        return 1
    if DEV:
        if not (ROOT / "frontend" / "node_modules" / "next" / "dist" / "bin" / "next").is_file():
            err("frontend 패키지가 없습니다. 먼저 scripts\\build.bat 를 실행하세요.")
            return 1
    elif not (ROOT / "frontend" / ".next" / "standalone" / "server.js").is_file():
        err("frontend 빌드가 없습니다. 먼저 scripts\\build.bat 를 실행하세요.")
        return 1
    else:
        # 빌드본이 /api 를 넘기는 주소가 이 API 포트와 같은가 — 다르면 다른 위키로 요청이 간다 (board-ctl.sh 와 같다)
        from built_api import problem  # 같은 폴더

        p = problem(ROOT, API_PORT, "bat")
        if p:
            err(f"오류: {p[0]}")
            err(f"대안: {p[1]}")
            return 1
    if not (ROOT / "collab" / "node_modules" / "@hocuspocus" / "server").is_dir():
        err("동기화 서버 패키지가 없습니다. 먼저 scripts\\build.bat 를 실행하세요.")
        return 1
    if not find_nginx():
        err(f"nginx 를 찾을 수 없습니다: {NGINX}")
        err("대안: https://nginx.org/en/download.html 의 'nginx/Windows' zip 을 풀고 PATH 에 넣거나 "
            "set WIKI_NGINX=C:\\경로\\nginx.exe")
        return 1
    if not shutil.which("node"):
        err("node 를 찾을 수 없습니다. https://nodejs.org/ 에서 설치하세요.")
        return 1
    if not node_version_ok():
        return 1

    # 데이터 폴더(DB · 로그 · 백업 · 콘솔의 최초 등록 토큰 · 프록시 표)는 띄운 계정만 — 무엇이든 쓰기 전에 (3차 F5 · F7)
    if not restrict_dir(DATA_DIR):
        return 1
    # 키 폴더도 같다 — 안내 예(D:/wiki-keys)처럼 드라이브 바로 아래면 다른 계정이 키를 읽을 수 있었다 (3차 후속)
    if KEY_DIR is not None and not restrict_dir(Path(KEY_DIR)):
        return 1
    backup_dir = ENV.get("WIKI_BACKUP_DIR")
    if backup_dir and not restrict_dir(Path(backup_dir).resolve()):
        return 1
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    STOP_FILE.unlink(missing_ok=True)
    with open(CONSOLE, "wb"):  # 매번 새로 쓴다 — 지난 토큰이 쌓이지 않게
        pass
    env = dict(ENV, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    with open(CONSOLE, "ab") as out:
        proc = subprocess.Popen(
            [str(VENV_PY), "-X", "utf8", str(SELF), "_run"], cwd=str(ROOT), env=env,
            stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, close_fds=True,
            creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW,
        )
    PID_FILE.write_text(str(proc.pid))

    for _ in range(START_WAIT):
        if not running_pid():
            err("기동에 실패했습니다. 콘솔 출력 마지막 부분:")
            err("\n".join(read_console().splitlines()[-30:]))
            PID_FILE.unlink(missing_ok=True)
            return 1
        if healthy():
            break
        time.sleep(1)
    else:
        err(f"{START_WAIT}초 안에 응답이 없습니다. 'board-ctl.bat tail' 로 확인하세요.")
        return 1
    text = read_console()
    for line in text.splitlines():
        # 경고: — 관리 프로세스가 찍는 경고(예: WIKI_TLS=0 HTTPS 끔)는 콘솔에만 남아 화면에 안 보였다 (2026-12-19 실측).
        # 서버 인증서 = · 대안: 도 board-ctl.sh 처럼 보인다
        if re.match(r"^(경고: |대안: |nginx = |서버 인증서 = |branding = |자체 서명 인증서|인증서를 키 폴더로)|.*INFO wiki (audit|password_pepper) = ", line):
            print(line)
    m = re.search(r"=+ 최초 등록 토큰 =+\n.*?\n=+\s*$", text, re.S | re.M)
    if m:
        print(m.group(0))
    print(f"시작했습니다 (PID {proc.pid}) · {base_url()}")
    print_instances()
    print_urls()
    return 0


def read_console() -> str:
    try:
        # 파이썬(FastAPI)은 \r\n, node 는 \n 으로 쓴다 — 줄 단위로 찾으려면 하나로 맞춘다
        return CONSOLE.read_bytes().decode("utf-8", "replace").replace("\r\n", "\n")
    except OSError:
        return ""


# ---------- stop ----------

def cmd_stop() -> int:
    pid = running_pid()
    if not pid:
        PID_FILE.unlink(missing_ok=True)
        busy = busy_ports()
        if busy:
            err(f"이 스크립트로 띄운 서버가 없는데 포트가 쓰이고 있습니다: {' '.join(map(str, busy))} — 직접 확인하세요.")
            return 1
        print("돌고 있는 서버가 없습니다.")
        return 0
    STOP_FILE.write_text("stop\n")  # _run 이 보고 nginx · Next.js · FastAPI · 동기화를 함께 멈춘다
    for _ in range(STOP_WAIT):
        if not alive(pid):
            break
        time.sleep(1)
    if alive(pid):
        err(f"{STOP_WAIT}초 안에 멈추지 않아 강제로 멈춥니다 (PID {pid}).")
        kill_tree(pid)
    PID_FILE.unlink(missing_ok=True)
    STOP_FILE.unlink(missing_ok=True)
    for _ in range(5):
        if not busy_ports():
            break
        time.sleep(1)
    busy = busy_ports()
    if busy:
        err(f"멈췄지만 포트가 아직 쓰이고 있습니다: {' '.join(map(str, busy))}")
        return 1
    print("멈췄습니다.")
    return 0


# ---------- status · tail ----------

def cmd_status() -> int:
    up = 0
    for name, port in (("nginx", WEB_PORT), ("Next.js", NEXT_PORT), ("FastAPI", API_PORT), ("동기화", COLLAB_PORT)):
        if port_busy(port):
            up += 1
            print(f"  {port:<6} 열림  {name}")
        else:
            print(f"  {port:<6} 닫힘  {name}")
    pid = running_pid()
    if pid:
        print(f"  관리 프로세스 PID {pid}")
    if up == 0:
        print("멈춤")
        return 3
    body = health_body(3)
    print(f"  상태   {body or '(응답 없음)'}")
    if up == 4 and body and '"status":"ok"' in body.replace(" ", ""):
        print(f"돌고 있음 · {base_url()}")
        print_urls()
        return 0
    err(f"이상 — 일부만 열려 있거나 상태가 ok 가 아닙니다. 콘솔: {CONSOLE}")
    return 1


def cmd_tail(arg: str | None) -> int:
    lines = arg or "50"
    if not lines.isdigit():
        err(f"줄수는 숫자여야 합니다: {lines}")
        return 1
    if not CONSOLE.is_file():
        err(f"콘솔 출력이 없습니다: {CONSOLE}")
        return 1
    if not running_pid():
        err("(서버가 돌고 있지 않습니다. 마지막 출력입니다)")
    data = CONSOLE.read_bytes()
    print("\n".join(data.decode("utf-8", "replace").splitlines()[-int(lines):]), flush=True)
    pos = len(data)
    try:
        while True:
            time.sleep(1)
            size = CONSOLE.stat().st_size if CONSOLE.exists() else 0
            if size < pos:  # start 가 새로 썼다
                pos = 0
            if size > pos:
                with open(CONSOLE, "rb") as f:
                    f.seek(pos)
                    chunk = f.read()
                pos += len(chunk)
                sys.stdout.write(chunk.decode("utf-8", "replace"))
                sys.stdout.flush()
    except KeyboardInterrupt:
        return 0


# ---------- _run (내부용 — start 가 분리 프로세스로 부른다) ----------

def tls_names() -> list[str]:
    host = socket.gethostname()
    # PC 이름이 이름에 쓰는 글자가 아니면 넣지 않는다 — nginx 설정에 들어간다 (3차 후속)
    names = {"DNS:localhost", "IP:127.0.0.1", f"DNS:{host if NAME_RE.fullmatch(host) else 'localhost'}"}
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            names.add(f"IP:{info[4][0]}")
    except OSError:
        pass
    for n in filter(None, (x.strip() for x in ENV.get("WIKI_TLS_NAMES", "").split(","))):
        names.add(f"IP:{n}" if re.fullmatch(r"[0-9.]+", n) else f"DNS:{n}")
    return sorted(names)


def ensure_cert() -> None:
    # 키 폴더에 없으면 옛 위치(데이터 폴더 tls/)에서 옮기거나 새로 만든다 — 코드는 backend/app/keygen.py ensure_tls
    r = subprocess.run([str(VENV_PY), "-X", "utf8", "-m", "app.keygen", "ensure-tls", str(TLS_DAYS), ",".join(tls_names())],
                       cwd=str(ROOT / "backend"),
                       stdin=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)  # stdin 을 주면 출력 핸들도 넘어간다 (안내 줄이 콘솔에 남게)
    if r.returncode != 0:
        err("인증서를 준비하지 못했습니다.")
        sys.exit(1)
    pairs = ([(TLS_CERT, TLS_KEY)] if TLS_CERT_MODE != "mldsa" else []) + \
            ([(TLS_PQ_CERT, TLS_PQ_KEY)] if TLS_CERT_MODE != "rsa" else [])
    for cert, key in pairs:
        if not (cert.is_file() and key.is_file()):
            err(f"인증서 · 키 중 하나가 없습니다: {cert} · {key}")
            sys.exit(1)
    TLS_CERTS.write_text("".join(f"ssl_certificate {ngx_path(c)};\nssl_certificate_key {ngx_path(k)};\n" for c, k in pairs),
                         encoding="utf-8")
    TLS_CA.write_bytes(b"".join(c.read_bytes() for c, _ in pairs))
    print({"both": "서버 인증서 = both — RSA-2048 + ML-DSA-87 (브라우저가 지원하는 쪽을 준다)",
           "rsa": "서버 인증서 = rsa — RSA-2048 만",
           "mldsa": "서버 인증서 = mldsa — ML-DSA-87 만"}[TLS_CERT_MODE], flush=True)
    if TLS_CERT_MODE == "mldsa":
        err("경고: ML-DSA 를 지원하지 않는 브라우저 · 클라이언트는 경고 화면 없이 접속에 실패합니다 (WIKI_TLS_CERT_MODE=both 면 RSA 로 받는다)")


def ngx_path(p: Path) -> str:
    return p.as_posix()  # nginx for Windows 는 C:/... 형식을 받는다


def write_host_check(names: list[str]) -> None:
    """http 방식에서 이 서버 이름이 아닌 Host 는 421 (board-ctl.sh write_host_check 와 같다, 보안 점검 F37)"""
    alts = "|".join(sorted({re.escape(n.lower()) for n in names if n}))
    (RUN_DIR / "host-check.conf").write_text(
        f'if ($host !~ "^({alts})$") {{ return 421; }}   # 이 서버 이름이 아니다 (보안 점검 F37)\n', encoding="utf-8")


def render_nginx_conf(sigalg: str, server_pq: bool = True) -> None:
    """nginx.conf 를 템플릿에서 만든다. sigalg = /api/tls 의 sigalg 자리에 넣을 값 ($ssl_sigalg 또는 빈 값),
    server_pq = 양자내성 키 교환을 거는가 (old_nginx 가 고전 키 교환으로 바꿨으면 False — 로그인 화면이 서버 쪽 까닭으로 알린다)"""
    conf = (ROOT / "scripts" / "lib" / "nginx.conf.template").read_text(encoding="utf-8")
    for k, v in {"WEB_HOST": WEB_HOST, "WEB_PORT": WEB_PORT, "NEXT_PORT": NEXT_PORT, "COLLAB_PORT": COLLAB_PORT,
                 "RUN_DIR": ngx_path(RUN_DIR), "LOG_DIR": ngx_path(LOG_DIR), "BODY_MAX": BODY_MAX,
                 "IMPORT_BODY_MAX": IMPORT_BODY_MAX, "IP_UPLOAD_MAX": IP_UPLOAD_MAX, "API_PORT": API_PORT,
                 "WORKERS": "auto", "TLS_LEVEL": TLS_LEVEL, "SSL_SIGALG": sigalg,
                 "SERVER_PQ": "true" if server_pq else "false"}.items():
        conf = conf.replace(f"@{k}@", str(v))
    (RUN_DIR / "nginx.conf").write_text(conf, encoding="utf-8")


def old_nginx(nginx: str, r: subprocess.CompletedProcess) -> subprocess.CompletedProcess:
    """오래된 nginx 견디기 — board-ctl.sh old_nginx 와 같다 (2026-12-19 요청자 결정). 배포판 nginx(Ubuntu 24.04: 1.24.0 ·
    OpenSSL 3.0.13 실측)는 $ssl_sigalg 를 모르고(→ /api/tls 의 sigalg 를 빈 값), ML-KEM 키 교환 그룹을 모른다(→ 양자내성 아닌
    그룹만, 로그인 화면이 '수준 0' 으로 알린다). 설정 검사 오류 글로 판정한다. 그 밖의 오류는 그대로 돌려준다"""
    fixed_sig = fixed_kx = False
    for _ in range(2):
        out = r.stdout + r.stderr
        if not fixed_sig and 'unknown "ssl_sigalg" variable' in out:
            fixed_sig = True
            render_nginx_conf("", not fixed_kx)
            ver = subprocess.run([nginx, "-v"], capture_output=True, text=True, errors="replace",
                                 creationflags=CREATE_NO_WINDOW).stderr.strip()
            err(f"경고: nginx 가 $ssl_sigalg 를 몰라 로그인 화면이 서버 인증서 서명(RSA 경고)을 보이지 못합니다 — {ver}")
        elif TLS and not fixed_kx and "SSL_CTX_set1_curves_list" in out:
            listen = RUN_DIR / "listen.conf"
            classic = ngx_path(ROOT / "scripts" / "lib" / "nginx-tls-classic.conf")
            listen.write_text(re.sub(
                rf"include [^\n]*nginx-tls-level{TLS_LEVEL}\.conf;[^\n]*",
                lambda _m: f"include {classic};  # 키 교환 — nginx 가 양자내성 그룹을 몰라 nginx-tls-level{TLS_LEVEL}.conf 대신 건다",
                listen.read_text(encoding="utf-8")), encoding="utf-8")
            fixed_kx = True
            render_nginx_conf("" if fixed_sig else "$ssl_sigalg", False)   # 로그인 화면이 서버 쪽 까닭으로 알린다
            v = subprocess.run([nginx, "-V"], capture_output=True, text=True, errors="replace", creationflags=CREATE_NO_WINDOW)
            found = re.findall(r"OpenSSL [0-9.]+", v.stdout + v.stderr)
            err(f"경고: nginx 의 OpenSSL 이 양자내성 키 교환(ML-KEM)을 몰라 WIKI_TLS={TLS_LEVEL} 대신 양자내성이 아닌 키 교환"
                f"(X25519 · P-384)으로 엽니다 — {found[-1] if found else 'OpenSSL 버전 모름'}")
            err("대안: OpenSSL 3.5 이상으로 빌드된 nginx 로 바꾼 뒤 다시 시작하세요 (확인: nginx -V · docs/11. 서버 인증서 모드.md)")
        else:
            return r
        r = subprocess.run(nginx_args(nginx, "-t", "-q"), cwd=str(RUN_DIR), capture_output=True, text=True, errors="replace",
                           creationflags=CREATE_NO_WINDOW)
        if r.returncode == 0:
            return r
    return r


def old_nginx_http2(nginx: str) -> None:
    """http2 지시어를 모르는 nginx(1.25.1 미만) → listen 의 http2 로, HTTP/2 모듈이 없는 빌드면 HTTP/1.1 — board-ctl.sh old_nginx_http2 와 같다.
    다른 검사보다 먼저 한다: nginx -t 는 첫 오류만 찍어, 이 오류가 남아 있으면 ML-DSA 인증서 오류를 가린다"""
    r = subprocess.run(nginx_args(nginx, "-t", "-q"), cwd=str(RUN_DIR), capture_output=True, text=True, errors="replace", creationflags=CREATE_NO_WINDOW)
    if 'unknown directive "http2"' not in r.stdout + r.stderr:
        return
    v = subprocess.run([nginx, "-V"], capture_output=True, text=True, errors="replace", creationflags=CREATE_NO_WINDOW)
    listen = RUN_DIR / "listen.conf"
    text = re.sub(r"(?m)^http2 on;[^\n]*\n", "", listen.read_text(encoding="utf-8"))
    if "http_v2_module" in v.stdout + v.stderr:
        text = re.sub(r"(?m)^(listen [^;]* ssl);", r"\1 http2;", text)
    else:
        err("경고: nginx 에 HTTP/2 모듈이 없어 HTTP/1.1 로 엽니다 — 먼 거리에서 첫 화면이 느려진다")
    listen.write_text(text, encoding="utf-8")


def prepare_nginx(nginx: str) -> None:
    (RUN_DIR / "stream.conf").write_text("", encoding="utf-8")
    (RUN_DIR / "http-extra.conf").write_text("", encoding="utf-8")
    TLS_CERTS.write_text("", encoding="utf-8")   # 인증서를 쓰는 방식이면 ensure_cert 가 채운다
    (RUN_DIR / "host-check.conf").write_text("", encoding="utf-8")   # http 방식에서만 아래가 채운다
    # nginx 를 거쳤다는 표 (X-Wiki-Proxy) — 기동마다 새로 만든다 (board-ctl.sh 와 같다, 보안 점검 F38).
    # Windows 는 파일 권한(600)을 이 방식으로 걸 수 없다 — cmd_start 가 데이터 폴더를 이 계정 · SYSTEM · Administrators 만 쓰게
    # 좁혀 두었고(restrict_dir, 3차 F5) 그 아래 RUN_DIR 의 파일은 그 권한을 물려받는다
    token = secrets.token_hex(32)
    (RUN_DIR / "proxy-token").write_text(token + "\n", encoding="utf-8")
    (RUN_DIR / "proxy-token.conf").write_text(f"proxy_set_header X-Wiki-Proxy {token};\n", encoding="utf-8")
    ENV["WIKI_PROXY_TOKEN_FILE"] = str(RUN_DIR / "proxy-token")
    if ENV.get("WIKI_LOCAL_PWA", "0") == "1":
        err("내 PC 전용 PWA 모드(WIKI_LOCAL_PWA=1)는 Windows 에서 쓸 수 없습니다 — nginx for Windows 는 unix 소켓을 받지 않습니다.")
        sys.exit(1)
    if TLS:
        ensure_cert()
        scheme = "https"
        listen = "\n".join([
            f"listen {WEB_HOST}:{WEB_PORT} ssl;",
            *([f"listen [::1]:{WEB_PORT} ssl;  # 인증서에 localhost 가 있다 — 다른 계정이 ::1 을 먼저 잡지 못하게 (6차 F36)"]
              if guard_ipv6_loopback() else []),
            f"include {ngx_path(TLS_CERTS)};  # 서버 인증서 — 모드(WIKI_TLS_CERT_MODE)대로 (03 §2-8)",
            f"include {ngx_path(ROOT / 'scripts' / 'lib' / 'nginx-tls.conf')};  # 프로토콜 · 암호 묶음 (CNSA 2.0)",
            f"include {ngx_path(ROOT / 'scripts' / 'lib' / f'nginx-tls-level{TLS_LEVEL}.conf')};  # 키 교환 — 보안 수준 WIKI_TLS",
            "http2 on;  # HTTP/2 — board-ctl.sh 와 같다. 1.25.1 미만 nginx 는 old_nginx_http2 가 listen 의 http2 로 바꾼다",
            "error_page 497 =307 https://$host:$server_port$request_uri;  # http 로 오면 https 로 (임시 리다이렉트)",
        ])
    else:
        scheme = "http"
        print("경고: WIKI_TLS=0 — HTTPS 없이 엽니다. 시험 전용입니다.", file=sys.stderr, flush=True)
        listen = f"listen {WEB_HOST}:{WEB_PORT};"
        write_host_check(["localhost", "127.0.0.1", "[::1]", WEB_HOST] + [n.split(":", 1)[1] for n in tls_names()])
    (RUN_DIR / "listen.conf").write_text(listen + "\n", encoding="utf-8")
    for d in ("client_body", "proxy", "fastcgi", "uwsgi", "scgi", "logs", "temp"):
        (RUN_DIR / d).mkdir(exist_ok=True)
    render_nginx_conf("$ssl_sigalg")   # 모르는 nginx 면 아래 old_nginx 가 빈 값으로 다시 쓴다
    old_nginx_http2(nginx)
    r = subprocess.run(nginx_args(nginx, "-t", "-q"), cwd=str(RUN_DIR), capture_output=True, text=True, errors="replace",
                       creationflags=CREATE_NO_WINDOW)
    # 'ML-DSA 를 읽지 못했다' 는 nginx 오류에 ML-DSA 인증서 · 키 경로가 나올 때만 본다 (board-ctl.sh pq_cert_fails 와 같다).
    # 예전에는 다른 까닭의 실패(오래된 nginx 의 키 교환 그룹 등)에도 RSA 로 바꾸고 이 문구를 찍어 실제 원인을 가렸다
    def pq_cert_fails(res: subprocess.CompletedProcess) -> bool:
        return res.returncode != 0 and any(p in res.stdout + res.stderr for p in
                                           (ngx_path(TLS_PQ_CERT), ngx_path(TLS_PQ_KEY), str(TLS_PQ_CERT), str(TLS_PQ_KEY)))

    if pq_cert_fails(r) and TLS_CERT_MODE == "both" and TLS_CERTS.stat().st_size:
        # 양자내성 인증서를 nginx 의 OpenSSL 이 읽지 못하면(ML-DSA 를 모르는 OpenSSL) RSA 인증서만 걸고 크게 알린다 — 기동은 막지 않는다
        TLS_CERTS.write_text(f"ssl_certificate {ngx_path(TLS_CERT)};\nssl_certificate_key {ngx_path(TLS_KEY)};\n", encoding="utf-8")
        TLS_CA.write_bytes(TLS_CERT.read_bytes())
        v = subprocess.run([nginx, "-V"], capture_output=True, text=True, errors="replace", creationflags=CREATE_NO_WINDOW)
        found = re.findall(r"OpenSSL [0-9.]+", v.stdout + v.stderr)
        err(f"경고: nginx 가 양자내성(ML-DSA-87) 인증서를 읽지 못해 RSA 인증서만 겁니다 — {found[-1] if found else 'OpenSSL 버전 모름'}")
        err("대안: ML-DSA 를 지원하는 OpenSSL 로 빌드된 nginx 로 바꾼 뒤 다시 시작하세요 (확인: nginx -V · docs/design/03. 아키텍처.md §2-8)")
        err(f'대안: 키 파일이 깨졌으면 지우고 다시 시작하면 새로 만듭니다 — del "{TLS_PQ_CERT}" "{TLS_PQ_KEY}" (그 인증서를 신뢰 등록한 PC 는 다시 등록해야 한다)')
        r = subprocess.run(nginx_args(nginx, "-t", "-q"), cwd=str(RUN_DIR), capture_output=True, text=True, errors="replace",
                           creationflags=CREATE_NO_WINDOW)
    if r.returncode != 0:
        r = old_nginx(nginx, r)
    if TLS_CERT_MODE == "mldsa" and pq_cert_fails(r):
        err("오류: mldsa 모드인데 nginx 설정 검사에 실패했습니다 — nginx 가 ML-DSA-87 인증서를 읽지 못했을 수 있습니다 (nginx -V 로 OpenSSL 확인)")
        err(f'대안: WIKI_TLS_CERT_MODE=both 로 기동하거나(RSA 로 받는다), 키 파일이 깨졌으면 del "{TLS_PQ_CERT}" "{TLS_PQ_KEY}" 후 다시 시작')
    if r.returncode != 0:
        err(f"nginx 설정 검사에 실패했습니다:\n{r.stdout}{r.stderr}")
        sys.exit(1)
    ver = subprocess.run([nginx, "-v"], capture_output=True, text=True, errors="replace",
                         creationflags=CREATE_NO_WINDOW).stderr.strip()
    print(f"nginx = {ver} · {scheme}://{WEB_HOST}:{WEB_PORT} → Next.js 127.0.0.1:{NEXT_PORT}", flush=True)


def nginx_args(nginx: str, *extra: str) -> list[str]:
    # RUN_DIR 에서 실행하고(cwd=RUN_DIR) 경로는 상대로 넘긴다. nginx for Windows 는 명령줄 인자를 ANSI 로 받아, 데이터 폴더가
    # 한글 경로(예: 사용자 이름이 한글)면 -p · -c · -e 의 파일을 열지 못했다 — CreateFile 오류 1113 (2027-01-01 nginx 1.31.11 실측).
    # 설정 파일 안의 경로(include · 인증서 · 로그 · 임시 폴더)는 UTF-8 로 읽어 한글이어도 열린다 (같은 날 실측)
    err_log = Path(os.path.relpath(LOG_DIR / "nginx-error.log", RUN_DIR)).as_posix()
    return [nginx, "-p", "./", "-c", "nginx.conf", "-e", err_log, *extra]


_BRAND_KEYS = ("WIKI_BRAND_NAME", "WIKI_BRAND_LOGO", "WIKI_BRAND_FAVICON", "WIKI_BRAND_FONT")


def load_branding(env: dict[str, str]) -> None:
    if not BRAND_FILE.is_file():
        print(f"branding = 없음 (기본 로그인 화면) · {BRAND_FILE}", flush=True)
        return
    try:
        values = parse_env_file(BRAND_FILE)
    except (OSError, ValueError) as e:
        err(f"[board-ctl] 오류: 회사 이름 · 로고 설정 파일을 읽지 못했습니다: {BRAND_FILE}")
        err(f"[board-ctl]   {e}")
        err("[board-ctl] 대안: 파일을 고치거나(형식: conf/branding.env.example) 이름을 바꿔 치우고 다시 시작하세요")
        sys.exit(1)
    for k in _BRAND_KEYS:
        v = values.get(k, "")
        if k != "WIKI_BRAND_NAME" and v:
            p = Path(os.path.expanduser(v))
            v = str(p if p.is_absolute() else (BRAND_FILE.parent / p).resolve())
        env[k] = v
    print(f"branding = {BRAND_FILE} (이름 {env['WIKI_BRAND_NAME'] or '없음'} · 로고 {env['WIKI_BRAND_LOGO'] or '없음'} · "
          f"파비콘 {env['WIKI_BRAND_FAVICON'] or '없음'} · 글꼴 {env['WIKI_BRAND_FONT'] or '없음'})", flush=True)


def cmd_run() -> int:
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    nginx = find_nginx()
    prepare_nginx(nginx)
    env = dict(ENV, PYTHONIOENCODING="utf-8", PYTHONUTF8="1", WIKI_DATA_DIR=str(DATA_DIR), WIKI_KEY_DIR=str(KEY_DIR),
               WIKI_API_PORT=str(API_PORT), WIKI_COLLAB_PORT=str(COLLAB_PORT))
    load_branding(env)

    flags = CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    common = dict(env=env, stdin=subprocess.DEVNULL, stdout=None, stderr=None, creationflags=flags)
    procs: dict[str, subprocess.Popen] = {}
    procs["FastAPI"] = subprocess.Popen(
        [str(VENV_PY), "-X", "utf8", "-m", "uvicorn", "app.main:create_app", "--factory",
         "--host", "127.0.0.1", "--port", str(API_PORT),
         # 접속 주소는 app/proxy_trust.py 가 X-Wiki-Proxy 표를 보고 정한다 — uvicorn 이 먼저 X-Forwarded-For 를 믿지 않게 (5차 F10)
         "--no-proxy-headers"], cwd=str(ROOT / "backend"), **common)
    # 뒤에 띄우는 것들이 이 포트로 비밀값 · 쿠키를 보낸다 — FastAPI 가 포트를 잡은 것을 확인한 뒤에 띄운다 (3차 F14)
    if not wait_owned("FastAPI", API_PORT, procs["FastAPI"]):
        kill_tree(procs["FastAPI"].pid)
        return 1
    if DEV:
        print("Next.js = 개발 모드 (next dev, 빌드 없이 반영)", flush=True)
        if WEB_HOST != "127.0.0.1":  # board-ctl.sh 와 같은 안내
            print(f"주의: 개발 모드(next dev)를 {WEB_HOST} 에 엽니다 — 개발용 기능(HMR · 소스맵)이 그 망에 보입니다. "
                  "운영은 dev 없이 띄우세요.", flush=True)
        # 개발 모드는 next.config.ts 의 rewrites 를 실행할 때 읽는다 — API 포트를 바꿨으면 그 주소를 넘겨야 한다
        # (빌드본은 빌드 때 고정 — docs/04 §3-3). 넘기지 않으면 기본 8300 으로 가서 ECONNREFUSED (2026-11-29 실측)
        procs["Next.js"] = subprocess.Popen(
            ["node", str(ROOT / "frontend" / "node_modules" / "next" / "dist" / "bin" / "next"), "dev",
             "--port", str(NEXT_PORT), "--hostname", "127.0.0.1"], cwd=str(ROOT / "frontend"),
            **{**common, "env": dict(env, WIKI_BACKEND_URL=f"http://127.0.0.1:{API_PORT}")})
    else:
        procs["Next.js"] = subprocess.Popen(
            ["node", "server.js"], cwd=str(ROOT / "frontend" / ".next" / "standalone"),
            **{**common, "env": dict(env, PORT=str(NEXT_PORT), HOSTNAME="127.0.0.1")})
    procs["동기화"] = subprocess.Popen(["node", "server.mjs"], cwd=str(ROOT / "collab"), **common)
    # nginx 가 이 두 포트로 로그인 쿠키 · 프록시 표를 보낸다 — 각자 자기 포트를 잡은 뒤에 nginx 를 띄운다 (3차 F14)
    for name, port in (("Next.js", NEXT_PORT), ("동기화", COLLAB_PORT)):
        if not wait_owned(name, port, procs[name]):
            for p in procs.values():
                kill_tree(p.pid)
            return 1
    procs["nginx"] = subprocess.Popen(nginx_args(nginx, "-g", "daemon off;"), cwd=str(RUN_DIR), **common)

    reason = ""
    try:
        while True:
            if STOP_FILE.exists():
                reason = "stop"
                break
            gone = [n for n, p in procs.items() if p.poll() is not None]
            if gone:
                reason = " ".join(gone)
                break
            # 0.05초마다 본다 — 죽은 프로그램의 포트가 비면 다른 계정이 잡을 수 있고, 알아채기 전까지 nginx · Next.js 가
            # 그쪽으로 로그인 쿠키를 보냈다. 예전에는 1초 (보안 점검 5차 F4, board-ctl.sh 와 같다). 알아채면 아래가 nginx 부터 끈다
            time.sleep(0.05)
    finally:
        # nginx 는 자기 신호(-s stop)로 멈춘다 — master 만 죽이면 worker 가 포트를 쥔 채 남을 수 있다
        if procs["nginx"].poll() is None:
            subprocess.run(nginx_args(nginx, "-s", "stop"), cwd=str(RUN_DIR), capture_output=True, creationflags=CREATE_NO_WINDOW)
            try:
                procs["nginx"].wait(5)
            except subprocess.TimeoutExpired:
                pass
        # 띄운 반대 순서로 — FastAPI 를 마지막에 꺼, 다른 것이 아직 FastAPI 포트로 보내는 동안 그 포트가 비지 않게 (보안 점검 4차 F4)
        for p in reversed(list(procs.values())):
            if p.poll() is None:
                kill_tree(p.pid)
        STOP_FILE.unlink(missing_ok=True)
    if reason == "stop":
        print(f"{time.strftime('%F %T')} 멈춤 요청으로 멈췄습니다.", flush=True)
        return 0
    err(f"{time.strftime('%F %T')} 서버 하나가 멈춰 나머지도 멈춥니다. 멈춘 것: {reason}")
    return 1


def main(argv: list[str]) -> int:
    if sys.platform != "win32":
        err("Windows 전용입니다. Linux · macOS 에서는 ./scripts/board-ctl.sh")
        return 1
    cmd = argv[1] if len(argv) > 1 else ""
    global DEV, TLS_CERT_MODE
    if cmd in ("start", "restart"):
        # 뒤의 인자 (순서 무관): dev(개발 모드) · mldsa|both|rsa(서버 인증서 모드 — board-ctl.sh start_mode 와 같다). 그 밖의 값은 오류
        for mode in argv[2:]:
            if mode == "dev":
                DEV = True
                os.environ["WIKI_DEV"] = "1"
            elif mode in ("mldsa", "both", "rsa"):
                TLS_CERT_MODE = mode
                os.environ["WIKI_TLS_CERT_MODE"] = mode  # 따로 뜨는 프로세스 · FastAPI 가 같이 보게
            elif mode != "--no-tail":
                err(f"알 수 없는 방식: {mode} (start · restart 뒤에는 dev 와 인증서 모드 mldsa · both · rsa 만 올 수 있습니다)\n")
                err(USAGE)
                return 1
        if cmd == "restart":
            r = cmd_stop()
            if r:
                return r
        return cmd_start()
    if cmd == "stop":
        return cmd_stop()
    if cmd == "status":
        return cmd_status()
    if cmd == "tail":
        return cmd_tail(argv[2] if len(argv) > 2 else None)
    if cmd in ("help", "-h", "--help"):
        print(USAGE)
        return 0
    if cmd == "_run":
        return cmd_run()
    if cmd:
        err(f"알 수 없는 명령: {cmd}\n")
    err(USAGE)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
