"""빌드본 Next.js 가 /api 를 넘기는 FastAPI 주소가 지금 띄울 API 포트와 같은지 본다.

Next.js 는 그 주소를 빌드할 때 고정한다 (frontend/next.config.ts rewrites → .next/standalone/.next/routes-manifest.json,
docs/04. 설치와 빌드.md §3-3). 다르면 화면의 /api 요청이 이 위키가 아니라 그 포트에서 듣는 다른 위키(같은 PC 의 운영 서버 등)로
가는데, 기동은 정상으로 보였다 (2026-12-16 내려받은 소스 시험에서 발견). 그래서 다르면 기동을 멈춘다.

부르는 곳: scripts/board-ctl.sh (명령), scripts/lib/board_ctl_win.py (함수). 개발 모드(next dev)는 실행할 때 주소를 넘기므로 보지 않는다.

    python built_api.py <저장소 폴더> <API 포트> <sh|bat>   # 같으면 0, 다르거나 읽지 못하면 오류 · 대안을 찍고 1
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

API_ROUTE = "/api/:path*"


def built_url(root: Path) -> str | None:
    """빌드본이 /api 를 넘기는 주소 (끝의 /api/:path* 를 뺀 것). 읽지 못하면 None"""
    try:
        m = json.loads((root / "frontend/.next/standalone/.next/routes-manifest.json").read_text(encoding="utf-8"))
        rewrites = m.get("rewrites") or {}
        items = rewrites if isinstance(rewrites, list) else [r for k in ("beforeFiles", "afterFiles", "fallback")
                                                             for r in rewrites.get(k, [])]
        for r in items:
            if r.get("source") == API_ROUTE and str(r.get("destination", "")).endswith(API_ROUTE):
                return r["destination"][: -len(API_ROUTE)]
    except (OSError, ValueError, AttributeError, TypeError):
        return None
    return None


def problem(root: Path, port: int, shell: str) -> tuple[str, str] | None:
    """다르면 (오류, 대안). 같으면 None"""
    want = f"http://127.0.0.1:{port}"
    got = built_url(root)
    rebuild = (f"WIKI_BACKEND_URL={want} ./scripts/build.sh" if shell == "sh"
               else f"set WIKI_BACKEND_URL={want} 한 뒤 scripts\\build.bat")
    if got is None:
        return (f"빌드본에서 API 주소를 읽지 못했습니다 ({root / 'frontend/.next/standalone/.next/routes-manifest.json'})",
                f"다시 빌드하세요 — {rebuild}")
    if got != want:
        return (f"빌드본의 API 주소({got})가 지금 띄울 API 포트({want})와 다릅니다 — 그대로 띄우면 화면의 요청이 "
                f"그 주소의 다른 서버로 갑니다",
                f"같은 포트로 다시 빌드하세요 — {rebuild}  (또는 빌드 때 쓴 포트로 띄우세요: WIKI_API_PORT={got.rsplit(':', 1)[-1]})")
    return None


if __name__ == "__main__":
    p = problem(Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3])
    if p:
        print(f"오류: {p[0]}", file=sys.stderr)
        print(f"대안: {p[1]}", file=sys.stderr)
        sys.exit(1)
