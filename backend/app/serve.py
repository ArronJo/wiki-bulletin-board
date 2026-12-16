"""FastAPI 를 127.0.0.1 포트와 유닉스 소켓 두 곳에서 듣게 띄운다 (macOS · Linux — scripts/board-ctl.sh 가 부른다).

포트는 Next.js 가 쓴다 (Next 의 주소 다시 쓰기 · fetch 는 유닉스 소켓을 받지 않는다). 소켓은 동기화 서버 · nginx 가 쓴다 —
collab.key · 로그인 쿠키 · 프록시 표가 가는 길이라, 같은 PC 의 다른 계정이 먼저 잡을 수 있는 포트 대신 이 계정만 들어가는
0700 폴더 안의 소켓으로 보낸다 (보안 점검 4차 F3 · F4). uvicorn 명령은 둘 중 하나만 받아, 소켓을 직접 만들어 넘긴다.
Windows 는 이것을 쓰지 않고 uvicorn 으로 포트만 연다 (scripts/lib/board_ctl_win.py).

    python -m app.serve --port 8300 --uds <소켓 경로>
"""
from __future__ import annotations

import argparse
import os
import socket

import uvicorn


def main() -> None:
    ap = argparse.ArgumentParser(prog="app.serve")
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--uds", required=True)
    a = ap.parse_args()
    # 기동 처리(lifespan) 전에 자리를 잡는다 — 듣기(listen)는 uvicorn 이 기동 처리를 마친 뒤 시작한다
    tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    tcp.bind(("127.0.0.1", a.port))
    if os.path.exists(a.uds):  # 지난 실행이 남긴 소켓 (0700 폴더 안이라 이 계정의 것이다)
        os.unlink(a.uds)
    uds = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    uds.bind(a.uds)
    os.chmod(a.uds, 0o600)
    # proxy_headers=False: X-Forwarded-For 를 uvicorn 이 먼저 믿지 않게 한다 — 접속 주소는 app/proxy_trust.py 가 X-Wiki-Proxy 표를
    # 보고 정한다. 켜 두면 127.0.0.1 에서 온 X-Forwarded-For 를 그대로 받아 같은 PC 의 프로그램이 IP 를 위조했다 (보안 점검 5차 F9)
    uvicorn.Server(uvicorn.Config("app.main:create_app", factory=True, proxy_headers=False)).run(sockets=[tcp, uds])


if __name__ == "__main__":
    main()
