"""업로드 이미지 파일의 위치를 정하는 한 곳. 파일 내용은 암호문이다 (file_store.py, 2026-12-04).

위치: uploads/spaces/<스페이스 번호>/pages/<페이지 번호>/<무작위 이름>

- 본문의 주소(/api/images/<이름>)는 위치와 상관없다. 위치는 DB 의 페이지 · 스페이스 번호로 계산한다.
- 페이지가 다른 스페이스로 옮겨지면 DB 커밋 뒤에 파일을 옮긴다 (settle).
- 그 사이 서버가 꺼져 파일이 예전 자리에 남아도 locate 가 찾아 제자리로 옮긴다.
  예전 방식(uploads 바로 아래)의 파일과 그 시절 백업을 복원한 경우도 같은 길로 정리된다.
"""

from __future__ import annotations

import logging
import os
import shutil
import sqlite3
from pathlib import Path
from typing import Callable, Iterable

log = logging.getLogger("wiki.image_store")

LAYOUT = "spaces/<space>/pages/<page>/<file>"
_BATCH = 500


def page_dir(uploads: Path, project_id: int, page_id: int) -> Path:
    return uploads / "spaces" / str(int(project_id)) / "pages" / str(int(page_id))


def path_for(uploads: Path, project_id: int, page_id: int, name: str) -> Path:
    return page_dir(uploads, project_id, page_id) / name


def timeline_path(uploads: Path, project_id: int, name: str) -> Path:
    """타임라인 일정에 붙인 문서 (timeline_files, schema_041)."""
    return uploads / "spaces" / str(int(project_id)) / "timeline" / name


def import_dir(uploads: Path, project_id: int, job: str) -> Path:
    """가져오기 중 페이지 번호가 정해지기 전에 파일을 두는 곳. 끝나면 settle 이 페이지 폴더로 옮긴다."""
    return uploads / "spaces" / str(int(project_id)) / f"importing-{job}"


def prune(uploads: Path, directory: Path) -> None:
    """비어 있는 폴더를 uploads 바로 아래까지 거슬러 지운다. uploads 자체는 지우지 않는다."""
    d = directory
    while d != uploads and d.is_relative_to(uploads):
        try:
            d.rmdir()
        except OSError:
            return
        d = d.parent


def _in_dir(path: Path, action: Callable[[], None]) -> None:
    """다른 요청이 빈 폴더를 막 지웠을 수 있으므로 한 번 더 시도한다."""
    for attempt in range(2):
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            action()
            return
        except FileNotFoundError:
            if attempt == 1 or path.parent.exists():  # 폴더가 있는데 실패했으면 원본이 없는 것이다
                raise


def write(path: Path, data: bytes) -> Path:
    """암호문으로 쓴다 (file_store). copy · backfill · 백업은 암호문을 그대로 복사한다 — 풀 필요가 없다."""
    from . import file_store  # file_store → secret_store → config 순환을 피한다
    _in_dir(path, lambda: file_store.write(path, data))
    return path


def copy(src: Path, path: Path) -> Path:
    _in_dir(path, lambda: shutil.copyfile(src, path) and None)
    return path


def _find(uploads: Path, name: str) -> Path | None:
    flat = uploads / name
    if flat.is_file():
        return flat
    return next((f for f in uploads.rglob(name) if f.is_file()), None)


def _move(uploads: Path, found: Path, want: Path) -> Path:
    try:
        _in_dir(want, lambda: os.replace(found, want))
    except FileNotFoundError:  # 다른 요청이 먼저 옮겼다
        return want if want.is_file() else found
    except OSError as exc:
        log.warning("image move failed: %s (%s)", want.name, type(exc).__name__)
        return found
    prune(uploads, found.parent)
    return want


def locate(uploads: Path, project_id: int, page_id: int, name: str) -> Path | None:
    """파일의 실제 경로. 제자리에 없으면 찾아서 제자리로 옮긴다. 어디에도 없으면 None."""
    want = path_for(uploads, project_id, page_id, name)
    if want.is_file():
        return want
    found = _find(uploads, name)
    return _move(uploads, found, want) if found else None


def remove(uploads: Path, project_id: int, page_id: int, name: str) -> None:
    path = locate(uploads, project_id, page_id, name)
    if path is not None:
        path.unlink(missing_ok=True)
        prune(uploads, path.parent)


def drop_import(uploads: Path, job: str) -> None:
    """가져오기가 실패했을 때 페이지 폴더로 옮기기 전의 파일을 지운다."""
    for d in uploads.glob(f"spaces/*/importing-{job}"):
        shutil.rmtree(d, ignore_errors=True)
        prune(uploads, d.parent)


def settle(conn: sqlite3.Connection, uploads: Path, page_ids: Iterable[int] | None = None) -> dict:
    """DB 가 말하는 자리로 파일을 옮긴다. 여러 번 돌려도 결과가 같다."""
    sql = "SELECT i.stored_name, i.page_id, p.project_id FROM images i JOIN pages p ON p.id = i.page_id"
    if page_ids is None:
        rows = conn.execute(sql).fetchall()
    else:
        ids = list(page_ids)
        rows = []
        for start in range(0, len(ids), _BATCH):
            part = ids[start:start + _BATCH]
            rows += conn.execute(f"{sql} WHERE i.page_id IN ({','.join('?' * len(part))})", part).fetchall()
    away = [r for r in rows if not path_for(uploads, r["project_id"], r["page_id"], r["stored_name"]).is_file()]
    if not away:
        return {"moved": 0, "missing": 0}
    index = {f.name: f for f in uploads.rglob("*") if f.is_file()}  # 파일마다 폴더 전체를 뒤지지 않게 한 번만 훑는다
    moved = missing = 0
    for r in away:
        found = index.get(r["stored_name"])
        if found is None:
            missing += 1
            continue
        want = path_for(uploads, r["project_id"], r["page_id"], r["stored_name"])
        if _move(uploads, found, want) == want:
            moved += 1
    return {"moved": moved, "missing": missing}


def backfill(backup_db: sqlite3.Connection, uploads: Path, copied: Path) -> int:
    """백업 복사에서 빠진 파일을 DB 기준으로 채운다 (도중의 페이지 이동 · 복사 오류). 복원 뒤 settle · 열 때 제자리로 옮기므로 폴더
    바로 아래에 둔다. 채우다 실패하면 예외 — 파일이 빠진 백업을 완성본으로 남기지 않는다. 원본도 없는 파일은 경고만 남긴다."""
    have = {f.name for f in copied.rglob("*") if f.is_file()}
    n = missing = 0
    for (name,) in backup_db.execute("SELECT stored_name FROM images UNION ALL SELECT stored_name FROM timeline_files"):
        if name in have:
            continue
        for attempt in range(2):  # 찾은 뒤 복사하기 전에 또 옮겨졌으면 한 번 더 찾는다
            src = _find(uploads, name)
            if src is None:
                missing += 1
                break
            try:
                shutil.copyfile(src, copied / name)
                n += 1
                break
            except FileNotFoundError:
                if attempt == 1:
                    raise
    if missing:
        log.warning("backup: %d file(s) in DB have no file on disk", missing)
    return n
