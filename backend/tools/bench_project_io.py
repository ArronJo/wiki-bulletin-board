"""프로젝트 내보내기 · 가져오기 크기 시험 — 운영 데이터와 무관한 임시 폴더에서 돈다.

    cd backend && .venv-test/bin/python -m tools.bench_project_io --pages 1000 --versions 3 --filler 20 --images 5

- 페이지 · 버전은 DB 에 바로 넣는다(API 로 넣으면 시험 준비가 오래 걸린다). 본문은 tests/complex_sample.py 로 만들고
  content.clean_body 를 거친다 — 화면으로 저장한 것과 같은 모양
- 이미지는 API 로 올린다 (약 4MB 잡음 PNG — 압축이 거의 안 된다)
- 내보내기 · 가져오기는 실제 API 로 부른다 (nginx · Next.js 는 거치지 않는다)
- 메모리는 tracemalloc 의 파이썬 할당 최고치 (프로세스 RSS 가 아니다)
- 가져오는 동안 다른 사용자가 저장하면 어떻게 되는지 함께 본다
"""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import threading
import time
from datetime import datetime, timezone
import tracemalloc
import zipfile
from dataclasses import replace
from pathlib import Path

from tests.pwenv import SealingClient as TestClient

from app.config import load_settings
from app.content import clean_body
from app.db import connect, iso
from app.main import create_app
from tests import complex_sample
from tests.conftest import ORIGIN, Console, FakeClock, do_setup
from tests.helpers import add_user, export_bytes, login, run_import


def mb(n: int) -> str:
    return f"{n / 1024 / 1024:,.1f}MB"


def bulk(settings, project_id: int, pages: int, versions: int, filler: int, srcs: list[str], depth: int = 6) -> None:
    conn = connect(settings.db_path)
    now = iso(datetime.now(timezone.utc))
    conn.execute("BEGIN IMMEDIATE")
    ids: list[int] = []
    for i in range(pages):
        parent = None if i % depth == 0 else ids[i - 1]
        ids.append(conn.execute(
            "INSERT INTO pages (project_id, parent_id, position, title, author_id, created_at, updated_at, updated_by) VALUES (?, ?, ?, ?, 1, ?, ?, 1)",
            (project_id, parent, i, f"페이지 {i:05d}", now, now)).lastrowid)
    for i, pid in enumerate(ids):
        last = None
        for v in range(1, versions + 1):
            _, raw, plain = clean_body(complex_sample.body_for(i + v, ids, srcs, None, filler))
            last = conn.execute(
                "INSERT INTO page_versions (page_id, version_no, title, body_json, body_text, created_at, created_by) VALUES (?, ?, ?, ?, ?, ?, 1)",
                (pid, v, f"페이지 {i:05d}", raw, plain, now)).lastrowid
        conn.execute("UPDATE pages SET current_version_id = ? WHERE id = ?", (last, pid))
        conn.execute("INSERT INTO pages_fts (rowid, title, body_text) VALUES (?, ?, ?)", (pid, f"페이지 {i:05d}", plain))
    conn.execute("COMMIT")
    conn.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", type=int, default=500)
    ap.add_argument("--versions", type=int, default=3)
    ap.add_argument("--filler", type=int, default=10, help="본문마다 덧붙일 긴 문단 수 (문단 하나 약 0.9KB)")
    ap.add_argument("--images", type=int, default=3, help="약 4MB 잡음 PNG 개수")
    a = ap.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "src"
        src.mkdir()
        settings = replace(load_settings(env={"WIKI_DATA_DIR": f"{tmp}/data", "WIKI_KEY_DIR": f"{tmp}/keys"}, source_root=src),
                           cookie_secure=False, jobs_enabled=False, request_guard_ms=0)
        console = Console()
        app = create_app(settings, clock=FakeClock(), console=console)
        with TestClient(app, headers={"Origin": ORIGIN}) as client, TestClient(app, headers={"Origin": ORIGIN}, raise_server_exceptions=False) as other:
            do_setup(client, console)
            add_user(settings, "kim", role="owner")
            pid = client.post("/api/projects", json={"name": "큰 프로젝트"}).json()["id"]
            holder = client.post("/api/pages", json={"title": "이미지 자리", "project_id": pid}).json()["id"]
            srcs = []
            for k in range(a.images):
                data = complex_sample._img("PNG", (1400, 1000), noise=True)
                srcs.append(client.post(f"/api/pages/{holder}/images", files={"file": (f"n{k}.png", data, "image/png")}).json()["url"])
            t0 = time.perf_counter()
            bulk(settings, pid, a.pages, a.versions, a.filler, srcs)
            print(f"준비: 페이지 {a.pages} × 버전 {a.versions} · 문단 덧붙임 {a.filler} · 이미지 {a.images} ({time.perf_counter() - t0:.1f}초)")

            tracemalloc.start()
            t0 = time.perf_counter()
            data = export_bytes(client, pid)
            t_exp = time.perf_counter() - t0
            _, peak_exp = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            z = zipfile.ZipFile(io.BytesIO(data))
            sizes = {i.filename.split("/", 2)[-1]: i.file_size for i in z.infolist()}
            folder = sum(sizes.values())
            print(f"내보내기: {t_exp:.1f}초 · zip {mb(len(data))} · 푼 크기 {mb(folder)} · 파이썬 메모리 최고 {mb(peak_exp)}")
            for n in ("page_versions.jsonl", "pages.jsonl"):
                print(f"  {n}: {mb(sizes[n])}")
            print(f"  images/: {mb(sum(v for k, v in sizes.items() if k.startswith('images/')))}")
            folder_name = next(n.split("/")[1] for n in z.namelist() if n.endswith("/manifest.json"))

            # 가져오는 동안 다른 관리자가 저장한다
            login(other, "kim")
            victim = other.post("/api/pages", json={"title": "다른 사람 글", "project_id": pid}).json()["id"]
            result: dict = {}

            stop = threading.Event()

            def save_during_import() -> None:
                """가져오는 동안 0.2초마다 저장한다 — 가장 오래 기다린 시간 · 실패한 횟수를 센다."""
                waits, fails, read_fails, n = [], [], 0, 0
                base = None
                while not stop.is_set():
                    g = other.get(f"/api/pages/{victim}")  # 읽기도 세션 시각을 고치므로(쓰기) 막힐 수 있다
                    if g.status_code != 200:
                        read_fails += 1
                        time.sleep(0.2)
                        continue
                    base = g.json()["version_no"]
                    p = {"version_no": base}
                    t = time.perf_counter()
                    rr = other.put(f"/api/pages/{victim}", json={"base_version_no": p["version_no"], "title": "다른 사람 글",
                                                                 "body": {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": str(n)}]}]}})
                    waits.append(time.perf_counter() - t)
                    if rr.status_code != 200:
                        fails.append(rr.status_code)
                    n += 1
                    time.sleep(0.2)
                result.update(saves=n, max_wait=max(waits or [0]), fails=fails, read_fails=read_fails)

            th = threading.Thread(target=save_during_import)
            tracemalloc.start()
            t0 = time.perf_counter()
            th.start()
            r = run_import(client, [{"folder": folder_name, "mode": "new", "name": "큰 프로젝트 사본"}], archive=data)
            t_imp = time.perf_counter() - t0
            _, peak_imp = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            stop.set()
            th.join()
            assert r.status_code == 200, r.text
            got = r.json()["projects"][0]
            print(f"가져오기: {t_imp:.1f}초 · 페이지 {got['pages']} · 버전 {got['versions']} · 이미지 {got['images']} · 파이썬 메모리 최고 {mb(peak_imp)}")
            print(f"  가져오는 동안 다른 사람 저장 {result['saves']}번 · 가장 오래 기다림 {result['max_wait']:.1f}초 · 저장 실패 {len(result['fails'])}번 {sorted(set(result['fails']))} · 페이지 읽기 실패 {result['read_fails']}번")


if __name__ == "__main__":
    main()
