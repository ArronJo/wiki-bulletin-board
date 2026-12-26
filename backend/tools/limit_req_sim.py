"""nginx 접근 로그로 요청 속도 상한(limit_req)을 미리 재 본다 — docs/design/17. 요청 속도 상한.md

    python3 backend/tools/limit_req_sim.py <nginx-access.log> [...]

- 표준 라이브러리만 쓴다 (운영 가상환경 없이 돈다)
- 로그 형식 두 가지를 읽는다: wiki 형식(시각 $msec 밀리초 · lr=$limit_req_status, 2026-12-27 부터)과
  그 전의 combined 형식(시각이 초 단위 — 1초 최대값은 대략값)
- 판정은 nginx ngx_http_limit_req_module 과 같은 셈법: 남은 양(excess) = max(0, excess - rate * 지난 시간 + 1),
  burst 를 넘으면 거절이고 거절된 요청은 남은 양에 더하지 않는다. nodelay 기준 (기다리게 하는 경우는 보지 않는다)
- 인증 상한(wiki_auth)은 nginx.conf.template 의 map 과 같은 경로의 POST 만 센다
"""

from __future__ import annotations

import collections
import re
import sys
from datetime import datetime

LINE = re.compile(r'^(\S+) .*?\[([^\]]+)\] (?:(\d+\.\d+) )?"(\S+) (\S+)[^"]*" (\d{3})(?: \d+ lr=(\S+))?')
AUTH = re.compile(r"^/api/(auth/login|auth/password|setup|setup/token|signup)$")  # nginx.conf.template map $wiki_auth_key
REQ_CASES = ((5, 50), (10, 50), (10, 100), (20, 100), (30, 200))  # (초당 건수, burst)
AUTH_CASES = ((30, 10), (60, 20))  # (분당 건수, burst)


def load(path: str) -> list[tuple[float, str, str, str, str | None]]:
    out = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = LINE.match(line.lstrip("\0"))
            if not m:
                continue
            ip, local, msec, method, uri, _status, lr = m.groups()
            t = float(msec) if msec else datetime.strptime(local, "%d/%b/%Y:%H:%M:%S %z").timestamp()
            out.append((t, ip, method, uri.split("?")[0], lr))
    out.sort()
    return out


def rejects(reqs, rate_per_s: float, burst: int) -> int:
    state: dict[str, tuple[float, float]] = {}
    n = 0
    for t, ip, *_ in reqs:
        excess, last = state.get(ip, (0.0, t))
        e = max(0.0, excess - rate_per_s * (t - last) + 1)
        if e > burst:
            n += 1
        else:
            state[ip] = (e, t)
    return n


def peak(reqs, window: float) -> int:
    best = 0
    seen: dict[str, collections.deque] = collections.defaultdict(collections.deque)
    for t, ip, *_ in reqs:
        d = seen[ip]
        d.append(t)
        while d[0] <= t - window:
            d.popleft()
        best = max(best, len(d))
    return best


def report(path: str) -> None:
    reqs = load(path)
    auth = [r for r in reqs if r[2] == "POST" and AUTH.match(r[3])]
    print(f"== {path}")
    print(f"  요청 {len(reqs)} · 접속 주소 {len({r[1] for r in reqs})} · 인증 POST {len(auth)}")
    print("  주소 하나의 최대 요청 수: " + " · ".join(f"{w}초 {peak(reqs, w)}" for w in (1, 5, 10, 60)))
    print(f"  인증 POST 최대: 1초 {peak(auth, 1)} · 60초 {peak(auth, 60)}")
    lr = collections.Counter(r[4] for r in reqs if r[4])
    if lr:
        print("  nginx 판정(lr=): " + " · ".join(f"{k} {v}" for k, v in sorted(lr.items())))
    print("  wiki_req 거절 수 (초당/burst): " + " · ".join(f"{r}/{b}={rejects(reqs, r, b)}" for r, b in REQ_CASES))
    print("  wiki_auth 거절 수 (분당/burst): " + " · ".join(f"{r}/{b}={rejects(auth, r / 60, b)}" for r, b in AUTH_CASES))


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__.strip().splitlines()[2].strip(), file=sys.stderr)
        return 2
    code = 0
    for path in sys.argv[1:]:
        try:
            report(path)
        except OSError as e:
            print(f"오류: 로그를 읽지 못했습니다 — {path} ({e.strerror})", file=sys.stderr)
            code = 1
    return code


if __name__ == "__main__":
    sys.exit(main())
