"""내보내기 · 가져오기 백그라운드 작업 (docs/design/05. API 명세.md §2-14, FR-127 ~ 131, D-47 · 48). 관리자.

- 요청은 작업을 만들고 바로 돌아온다. 화면은 GET /api/data-jobs/{id} 로 진행률을 본다 — 오래 걸려도 nginx 대기 한도에 끊기지 않는다
- 한 번에 하나만 돈다 (data_jobs.active 유일 색인)
- 작업 중에는 해당 프로젝트를 잠근다 (locks.py). 편집 중이던 연결은 동기화 서버에 끊으라고 알린다
- 서버가 도중에 꺼지면 다음 기동 때 recover() 가 넣다 만 것을 지우고 잠금을 푼다 — 잠긴 채 남지 않게
- 내보낸 zip 은 data/jobs/ 에 두고 policy.DATA_JOB_KEEP 이 지나면 지운다
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel
from starlette.datastructures import UploadFile

from . import audit, collab, i18n, project_io
from .db import connect, iso, tx
from .deps import client_ip, get_conn, now
from .errors import ApiError
from .i18n import Msg
from .policy import DATA_JOB_KEEP, EXPORT_DOWNLOAD_CHUNK_BYTES, IMPORT_MAX_BYTES
from .sessions import CurrentUser, admin_user

log = logging.getLogger("wiki.data_jobs")
router = APIRouter()
_CHUNK = 1024 * 1024
_PLAN_MAX_BYTES = 1024 * 1024  # plan(JSON) 같은 글자 칸 하나의 상한 — 파일 칸에는 적용되지 않는다 (메모리에 통째로 올라온다)
_PROGRESS_EVERY = 0.5  # 초 — 진행률을 DB 에 이보다 자주 쓰지 않는다


@dataclass
class Actor:
    id: int
    login_id: str
    ip: str | None


def jobs_dir(settings) -> Path:
    d = settings.data_dir / "jobs"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------- 작업 기록 ----------

def _has_personal(conn: sqlite3.Connection, project_ids: list[int]) -> int:
    """개인 스페이스가 하나라도 들었으면 1 (보안 점검 2차 F8) — 만들 때 남겨 두고 나중에 다시 판정하지 않는다"""
    if not project_ids:
        return 0
    marks = ",".join("?" * len(project_ids))
    return int(conn.execute(f"SELECT EXISTS (SELECT 1 FROM projects WHERE id IN ({marks}) AND personal_of IS NOT NULL)",
                            tuple(project_ids)).fetchone()[0])


def _start(conn: sqlite3.Connection, kind: str, user: CurrentUser, project_ids: list[int], at: datetime) -> str:
    job = uuid.uuid4().hex
    try:
        conn.execute(
            """INSERT INTO data_jobs (id, kind, state, active, phase, project_ids, created_by, created_at, updated_at, has_personal)
               VALUES (?, ?, 'running', 1, '준비', ?, ?, ?, ?, ?)""",
            (job, kind, json.dumps(project_ids), user.id, iso(at), iso(at), _has_personal(conn, project_ids)))
    except sqlite3.IntegrityError:
        raise ApiError(409, "JOB_RUNNING", "다른 내보내기 · 가져오기가 진행 중입니다. 끝난 뒤 다시 하세요.") from None
    return job


class _Progress:
    """진행률을 자주 쓰지 않는다 (짧은 트랜잭션, _PROGRESS_EVERY 마다)."""

    def __init__(self, settings, job: str):
        self.conn = connect(settings.db_path)
        self.job = job
        self.last = 0.0
        self.phase = ""

    def __call__(self, phase: str | Msg, done: int, total: int) -> None:
        t = time.monotonic()
        text = str(phase)
        if text == self.phase and t - self.last < _PROGRESS_EVERY:
            return
        self.phase, self.last = text, t
        with tx(self.conn):
            self.conn.execute("UPDATE data_jobs SET phase = ?, phase_i18n = ?, done = ?, total = ?, updated_at = ? WHERE id = ?",
                              (text, _dump(phase), done, total, iso(datetime.now(timezone.utc)), self.job))

    def close(self) -> None:
        self.conn.close()


def _dump(m: str | Msg | None) -> str | None:
    """화면 언어로 바꿀 수 있게 원문 + 자리 값을 남긴다 (schema_037). 그냥 문자열이면 원문 그대로"""
    if m is None:
        return None
    return json.dumps((m if isinstance(m, Msg) else Msg(m)).to_json(), ensure_ascii=False)


def _load(raw: str | None, korean: str | None, locale: str) -> str | None:
    if raw:
        try:
            return Msg.from_json(json.loads(raw)).render(locale)
        except Exception:  # noqa: BLE001 — 저장된 문장 하나가 깨져도 작업 목록 전체가 500 이 되지 않게 (보안 점검 2차 F2)
            pass
    return i18n.translate(korean, None, locale) if korean else korean


def _finish(conn: sqlite3.Connection, job: str, state: str, at: datetime, message: str | Msg | None = None,
            result: dict | None = None, file_name: str | None = None) -> None:
    with tx(conn):
        _finish_row(conn, job, state, at, message, result, file_name)


def _finish_row(conn: sqlite3.Connection, job: str, state: str, at: datetime, message: str | Msg | None = None,
                result: dict | None = None, file_name: str | None = None) -> None:
    """_finish 의 내용 — 이미 연 트랜잭션 안에서 부른다."""
    phase = Msg("끝") if state == "done" else Msg("실패")
    conn.execute(
        """UPDATE data_jobs SET state = ?, active = NULL, message = ?, message_i18n = ?, result_json = ?, file_name = ?,
                  phase = ?, phase_i18n = ?, updated_at = ? WHERE id = ?""",
        (state, str(message) if message is not None else None, _dump(message),
         json.dumps(result, ensure_ascii=False) if result is not None else None, file_name,
         str(phase), _dump(phase), iso(at), job))


def _kick(settings, secret: str | None, conn: sqlite3.Connection, project_ids: list[int]) -> None:
    """잠근 프로젝트의 페이지를 편집 중인 연결을 끊는다 (초안은 동기화 서버가 맡긴다 — 잠겨 있어도 받는다)."""
    if not secret or not project_ids:
        return
    marks = ",".join("?" * len(project_ids))
    ids = [r[0] for r in conn.execute(f"SELECT id FROM pages WHERE project_id IN ({marks}) AND deleted_at IS NULL", project_ids)]
    collab.notify_kick(settings, secret, ids)


# ---------- 내보내기 ----------

def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _run_export(settings, job: str, project_ids: list[int], at: datetime, by_login: str,
                parts: dict[int, set[str]] | None = None) -> None:
    conn = connect(settings.db_path)
    progress = _Progress(settings, job)
    part = jobs_dir(settings) / f"{job}.zip.part"
    reader = connect(settings.db_path)  # 한 읽기 트랜잭션을 길게 쓰는 연결 — 다른 쓰기를 막지 않는다 (WAL)
    try:
        top = project_io.export_to_file(settings, reader, project_ids, at, by_login, part, progress, parts)
        final = jobs_dir(settings) / f"{job}.zip"
        part.rename(final)
        # sha256 — 화면이 조각으로 받은 뒤 같은 파일인지 확인한다 (FR-167 과 같은 방식)
        _finish(conn, job, "done", datetime.now(timezone.utc), result={"download_name": f"{top}.zip",
                                                                         "bytes": final.stat().st_size,
                                                                         "sha256": _sha256(final)},
                file_name=final.name)
    except Exception as exc:  # noqa: BLE001 — 무엇이든 작업을 실패로 남기고 잠금을 푼다
        log.exception("export job %s failed", job)
        part.unlink(missing_ok=True)
        _finish(conn, job, "failed", datetime.now(timezone.utc), message=Msg("내보내지 못했습니다: {error}", error=type(exc).__name__))
    finally:
        with tx(conn):
            conn.execute("UPDATE projects SET lock_job = NULL, lock_kind = NULL WHERE lock_job = ?", (job,))
        progress.close()
        reader.close()
        conn.close()


class ExportBody(BaseModel):
    project_ids: list[int]
    # 스페이스마다 넣을 내용 (2026-12-03) — {스페이스 번호: ["pages", "timelines"]}. 없는 스페이스는 둘 다
    parts: dict[int, list[str]] = {}


@router.post("/api/projects/export")
def start_export(body: ExportBody, request: Request, user: CurrentUser = Depends(admin_user),
                 conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    ids = list(dict.fromkeys(body.project_ids))
    if not ids:
        raise ApiError(400, "INVALID_INPUT", "내보낼 스페이스를 고르세요.")
    try:
        parts = {pid: project_io.clean_parts(body.parts.get(pid)) for pid in ids}
    except project_io.ImportRejected:
        raise ApiError(400, "INVALID_INPUT", "넣을 내용(페이지 · 타임라인)을 하나 이상 고르세요.") from None
    if set(body.parts) - set(ids):
        raise ApiError(400, "INVALID_INPUT", "입력값이 올바르지 않습니다.")
    with tx(conn):
        job = _start(conn, "export", user, ids, at)
        marks = ",".join("?" * len(ids))
        # 남의 개인 스페이스는 내보낼 수 없다 — 없는 것과 같다 (FR-145)
        rows = conn.execute(f"SELECT id, name, lock_job, import_job, personal_of FROM projects WHERE id IN ({marks})"
                            " AND (personal_of IS NULL OR personal_of = ?)", (*ids, user.id)).fetchall()
        if len(rows) != len(ids) or any(r["import_job"] for r in rows):
            raise ApiError(404, "PROJECT_NOT_FOUND", "스페이스를 찾을 수 없습니다.")
        if any(r["lock_job"] for r in rows):
            raise ApiError(423, "PROJECT_LOCKED", "작업 중인 스페이스가 있습니다. 끝난 뒤 다시 하세요.")
        conn.execute(f"UPDATE projects SET lock_job = ?, lock_kind = 'export' WHERE id IN ({marks})", (job, *ids))
        for r in rows:
            audit.append(conn, at=at, action="project.export", actor_user_id=user.id, actor_login_id=user.login_id,
                         target_type="project", target_id=r["id"],
                         detail={**({"personal": True} if r["personal_of"] else {"name": r["name"]}), "job": job, "with": len(ids),
                                 "parts": sorted(parts[r["id"]])},
                         client_ip=client_ip(request))
    _kick(request.app.state.settings, getattr(request.app.state, "collab_secret", None), conn, ids)
    threading.Thread(target=_run_export, args=(request.app.state.settings, job, ids, at, user.login_id, parts),
                     name=f"export-{job[:8]}", daemon=True).start()
    return {"job_id": job}


# ---------- 가져오기 ----------

def _safe_rel(name: str) -> str:
    """'고른 폴더/안의/경로' → '안의/경로'. 위로 올라가는 경로 · 절대 경로는 거부한다."""
    parts = PurePosixPath(name.replace("\\", "/")).parts[1:]
    # ':' — Windows 에서 'D:/x' 는 다른 드라이브, 'a:b' 는 숨은 스트림이 된다. 제어 문자 · NUL 도 받지 않는다.
    # 어느 OS 에서 돌든 같은 규칙으로 막는다 (내보낸 파일 이름에는 이런 글자가 없다)
    if not parts or any(p in ("", ".", "..") or p.startswith("/") or ":" in p or any(ord(ch) < 32 for ch in p)
                        for p in parts):
        raise ApiError(400, "INVALID_INPUT", "파일 경로가 올바르지 않습니다: {name}", params={"name": name})
    return "/".join(parts)


def _under(base: Path, rel: str) -> Path:
    """base 아래의 경로. 풀어 보니 밖이면 거부한다 (_safe_rel 이 놓친 것이 있어도 여기서 막는다)."""
    path = base / rel
    if not path.resolve().is_relative_to(base.resolve()):
        raise ApiError(400, "INVALID_INPUT", "파일 경로가 올바르지 않습니다: {name}", params={"name": rel})
    return path


def _run_import(settings, job: str, upload: Path | None, plan: list[dict], at: datetime, actor: Actor, secret: str | None,
                source: project_io.Source | None = None) -> None:
    """upload: 화면에서 받아 둔 폴더 (끝나면 지운다). source: 서버에 이미 있는 폴더 (cli import-space — 지우지 않는다)."""
    conn = connect(settings.db_path)
    progress = _Progress(settings, job)
    written: list[Path] = []
    try:
        if source is not None:
            src = source
        else:
            assert upload is not None
            archive = upload / "upload.zip"
            src = project_io.zip_source(archive) if archive.exists() else project_io.dir_source(upload / "files")
        groups = project_io.split_groups(src.names)
        by_folder = {i.get("folder"): i for i in plan if isinstance(i, dict)}
        if set(by_folder) != set(groups):
            raise project_io.ImportRejected("폴더마다 넣을 곳을 정해야 합니다.")
        checked = []
        for folder in groups:  # ① 모두 검사한다 — 아직 아무것도 잠그거나 넣지 않았다
            try:
                checked.append(project_io.check_group(src, folder, progress))
            except project_io.ImportRejected as e:
                raise project_io.ImportRejected("[{space}] {detail}", space=folder or Msg("스페이스"), detail=e.msg) from None
        targets = []
        for g in checked:  # ② 넣을 곳을 잡고 잠근다
            try:
                targets.append(project_io.claim_target(conn, g, job, at, actor, by_folder[g.folder]))
            except project_io.ImportRejected as e:
                raise project_io.ImportRejected("[{space}] {detail}", space=g.space, detail=e.msg) from None
        _kick(settings, secret, conn, targets)
        ready = [project_io.insert_pages(settings, conn, src, g, target, job, at, actor, written, progress)
                 for g, target in zip(checked, targets)]  # ③ 짧은 트랜잭션으로 나눠 넣는다 (프로젝트는 잠겨 있다). 번호를 모두 정한 뒤 본문
        results = []
        for g, target in zip(ready, targets):
            try:
                r = project_io.insert_group(settings, conn, src, g, target, job, at, actor, written, progress, ready)
            except project_io.ImportRejected as e:
                raise project_io.ImportRejected("[{space}] {detail}", space=g.space, detail=e.msg) from None
            results.append((g, r, str(by_folder[g.folder].get("mode"))))
        with tx(conn):  # ④ 한 번에 공개하고 잠금을 풀고 '끝' 으로 적는다
            project_io.publish(conn, job, results, at, actor)
            _finish_row(conn, job, "done", datetime.now(timezone.utc), result={"projects": [r for _, r, _ in results]})
    except Exception as exc:  # noqa: BLE001
        if conn.execute("SELECT state FROM data_jobs WHERE id = ?", (job,)).fetchone()[0] == "done":
            log.exception("import job %s published, but a step after commit failed", job)
            return  # 이미 공개했다 — 아래 정리는 공개한 타임라인의 문서 파일을 지운다
        reason = exc.msg if isinstance(exc, project_io.ImportRejected) else Msg("내부 오류 ({error})", error=type(exc).__name__)
        if not isinstance(exc, project_io.ImportRejected):
            log.exception("import job %s failed", job)
        project_io.discard(settings, conn, job, written)
        with tx(conn):
            audit.append(conn, at=at, action="project.import_rejected", actor_user_id=actor.id, actor_login_id=actor.login_id,
                         target_type="project", detail={"job": job, "plan": _plan_brief(plan), "reason": str(reason)[:300]}, client_ip=actor.ip)
        _finish(conn, job, "failed", datetime.now(timezone.utc), message=reason)
    finally:
        if upload is not None:
            shutil.rmtree(upload, ignore_errors=True)
        progress.close()
        conn.close()


def _plan_brief(plan) -> list[dict]:
    """감사 로그에 남길 가져오기 계획 — 정해진 칸만 짧게. 화면이 보낸 값을 통째로 남기면 실패할 때마다 최대 1MB 가
    지울 수 없는 감사 로그에 쌓였다 (6차 F23)"""
    out = []
    for x in plan[:20] if isinstance(plan, list) else []:
        if isinstance(x, dict):
            pid = x.get("project_id")
            out.append({"folder": str(x.get("folder"))[:100], "mode": str(x.get("mode"))[:20],
                        "project_id": pid if isinstance(pid, int) else None})
    return out


@router.post("/api/projects/import")
async def start_import(request: Request, user: CurrentUser = Depends(admin_user), at: datetime = Depends(now)):
    """multipart — files(고른 폴더 안 경로) 또는 archive(zip 그대로) · plan(JSON: 폴더마다 {folder, mode, name?, project_id?}).
    받은 것은 디스크(data/jobs/<작업>/)에 두고 작업을 시작한 뒤 바로 돌아온다."""
    try:
        declared = int(request.headers["content-length"])
    except (KeyError, ValueError):
        raise ApiError(411, "LENGTH_REQUIRED", "요청 길이(Content-Length)가 필요합니다.") from None
    if declared > IMPORT_MAX_BYTES:
        raise ApiError(413, "IMPORT_TOO_LARGE", "가져올 폴더가 너무 큽니다.")
    settings = request.app.state.settings
    conn = connect(settings.db_path)
    try:
        with tx(conn):
            job = _start(conn, "import", user, [], at)  # 자리를 먼저 잡는다 — 다른 작업이 돌면 올라온 것을 받지 않는다
    finally:
        conn.close()
    upload = jobs_dir(settings) / job
    try:
        plan = None
        got = 0
        async with request.form(max_files=100_000, max_fields=10, max_part_size=_PLAN_MAX_BYTES) as form:
            raw_plan = form.get("plan")
            try:
                plan = json.loads(raw_plan) if isinstance(raw_plan, str) else None
            except ValueError:
                plan = None
            if not isinstance(plan, list):
                raise ApiError(400, "INVALID_INPUT", "plan 이 올바르지 않습니다.")
            # 있는 프로젝트에 추가하면 검사를 시작하기 전에 잠근다 — 가져오기 내내 아무도 열지 못하게 (FR-127)
            targets = sorted({i["project_id"] for i in plan if isinstance(i, dict) and i.get("mode") == "existing"
                              and isinstance(i.get("project_id"), int) and not isinstance(i.get("project_id"), bool)})
            if targets:
                c = connect(settings.db_path)
                try:
                    with tx(c):
                        marks = ",".join("?" * len(targets))
                        n = c.execute(f"""UPDATE projects SET lock_job = ?, lock_kind = 'import'
                                          WHERE id IN ({marks}) AND lock_job IS NULL AND import_job IS NULL
                                            AND (personal_of IS NULL OR personal_of = ?)""",
                                      (job, *targets, user.id)).rowcount
                        if n != len(targets):
                            raise ApiError(423, "PROJECT_LOCKED", "추가할 스페이스가 없거나 다른 작업으로 잠겨 있습니다.")
                        c.execute("UPDATE data_jobs SET project_ids = ?, has_personal = MAX(COALESCE(has_personal, 0), ?) WHERE id = ?",
                                  (json.dumps(targets), _has_personal(c, targets), job))
                    _kick(settings, getattr(request.app.state, "collab_secret", None), c, targets)
                finally:
                    c.close()
            archive = form.get("archive")
            items = [(upload / "upload.zip", archive)] if isinstance(archive, UploadFile) else [
                (_under(upload / "files", _safe_rel(f.filename or "")), f) for f in form.getlist("files") if isinstance(f, UploadFile)]
            if isinstance(archive, UploadFile) and form.getlist("files"):
                raise ApiError(400, "INVALID_INPUT", "폴더와 zip 중 하나만 올리세요.")
            if not items:
                raise ApiError(400, "INVALID_INPUT", "올린 파일이 없습니다.")
            for path, f in items:  # 디스크에 조금씩 옮긴다 (메모리에 다 올리지 않는다)
                path.parent.mkdir(parents=True, exist_ok=True)
                with open(path, "wb") as out:
                    while chunk := await f.read(_CHUNK):
                        got += len(chunk)
                        if got > IMPORT_MAX_BYTES:
                            raise ApiError(413, "IMPORT_TOO_LARGE", "가져올 폴더가 너무 큽니다.")
                        out.write(chunk)
    except BaseException as exc:
        shutil.rmtree(upload, ignore_errors=True)
        c = connect(settings.db_path)
        try:
            with tx(c):
                c.execute("UPDATE projects SET lock_job = NULL, lock_kind = NULL WHERE lock_job = ?", (job,))
            _finish(c, job, "failed", at, message=exc.msg if isinstance(exc, ApiError) else Msg("올리지 못했습니다."))
        finally:
            c.close()
        raise
    actor = Actor(user.id, user.login_id, client_ip(request))
    threading.Thread(target=_run_import,
                     args=(settings, job, upload, plan, at, actor, getattr(request.app.state, "collab_secret", None)),
                     name=f"import-{job[:8]}", daemon=True).start()
    return {"job_id": job}


# ---------- 조회 · 내려받기 ----------

def _can_see(conn: sqlite3.Connection, user: CurrentUser, r: sqlite3.Row) -> bool:
    """작업 번호를 안다고 보여 주지 않는다. 개인 스페이스가 든 작업은 만든 사람만 본다 (FR-145).
    대상 스페이스가 지워져 공개 여부를 DB 로 확인할 수 없으면 만든 사람만 본다."""
    if r["created_by"] == user.id:
        return True
    if r["has_personal"]:  # 만들 때 개인 스페이스가 들어 있었다 — 그 번호를 나중에 다른 스페이스가 다시 써도 그대로 (2차 F8)
        return False
    ids = set(json.loads(r["project_ids"] or "[]"))
    if not ids:
        return True
    rows = conn.execute(f"SELECT personal_of FROM projects WHERE id IN ({','.join('?' * len(ids))})", tuple(ids)).fetchall()
    return len(rows) == len(ids) and all(row["personal_of"] is None for row in rows)


def _view(conn: sqlite3.Connection, r: sqlite3.Row, locale: str) -> dict:
    ids = json.loads(r["project_ids"] or "[]")
    names = [n for (n,) in conn.execute(
        f"SELECT name FROM projects WHERE id IN ({','.join('?' * len(ids)) or 'NULL'})", ids)] if ids else []
    by = conn.execute("SELECT display_name FROM users WHERE id = ?", (r["created_by"],)).fetchone()
    return {"id": r["id"], "kind": r["kind"], "state": r["state"], "phase": _load(r["phase_i18n"], r["phase"], locale), "done": r["done"],
            "total": r["total"], "message": _load(r["message_i18n"], r["message"], locale),
            "result": json.loads(r["result_json"]) if r["result_json"] else None,
            "projects": names, "created_at": r["created_at"], "updated_at": r["updated_at"],
            "created_by_name": by[0] if by else None,
            "download": r["kind"] == "export" and r["state"] == "done" and bool(r["file_name"]),
            "download_chunk": EXPORT_DOWNLOAD_CHUNK_BYTES}


@router.get("/api/data-jobs")
def list_jobs(request: Request, user: CurrentUser = Depends(admin_user), conn: sqlite3.Connection = Depends(get_conn)):
    rows = conn.execute("SELECT * FROM data_jobs ORDER BY created_at DESC, rowid DESC LIMIT 10").fetchall()
    locale = i18n.locale_of(request)
    jobs = [_view(conn, r, locale) for r in rows if _can_see(conn, user, r)]
    return {"active": next((j for j in jobs if j["state"] == "running"), None), "recent": jobs}


@router.get("/api/data-jobs/{job_id}")
def get_job(job_id: str, request: Request, user: CurrentUser = Depends(admin_user), conn: sqlite3.Connection = Depends(get_conn)):
    r = conn.execute("SELECT * FROM data_jobs WHERE id = ?", (job_id,)).fetchone()
    if r is None or not _can_see(conn, user, r):
        raise ApiError(404, "JOB_NOT_FOUND", "작업을 찾을 수 없습니다.")
    return _view(conn, r, i18n.locale_of(request))


@router.get("/api/data-jobs/{job_id}/download")
def download(job_id: str, request: Request, user: CurrentUser = Depends(admin_user),
             conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    r = conn.execute("SELECT * FROM data_jobs WHERE id = ? AND kind = 'export' AND state = 'done'", (job_id,)).fetchone()
    if r is not None and not _can_see(conn, user, r):
        r = None
    path = jobs_dir(request.app.state.settings) / (r["file_name"] or "") if r else None
    if r is None or not r["file_name"] or not path.is_file():
        raise ApiError(404, "JOB_FILE_GONE", "내려받을 파일이 없습니다 (보관 기간이 지났을 수 있습니다). 다시 내보내세요.")
    name = (json.loads(r["result_json"] or "{}")).get("download_name") or "projects.zip"
    # 조각(Range)으로 받는다 (206). 감사 로그는 처음 조각(또는 한 번에 받기) 때 한 번만 — 조각마다 남기지 않는다.
    # 건너뛰는 것은 '이어 받기' 로 확실한 모양(bytes=N- 또는 bytes=N-M, N>0, 조각 하나, If-Range 없음)뿐이다.
    # 그 밖의 모양(bytes=00- · BYTES=0- · bytes=-큰수 · 여러 조각 · If-Range 불일치)은 Starlette 가 파일 전체를 줄 수 있어
    # 머리글 글자로 '처음이 아님' 을 가리면 기록 없이 전체를 가져갈 수 있었다 (2026-12-07 보안 점검 F22)
    m = re.fullmatch(r"bytes=([0-9]+)-([0-9]*)", request.headers.get("range", ""))
    resumed = m is not None and int(m.group(1)) > 0 and "if-range" not in request.headers
    # 이어 받기는 이 사람이 이 파일을 받은 기록이 이미 있을 때만 — 'bytes=1-' 하나로 처음부터 기록 없이 거의 전부를 받을 수 있었다 (6차 F22)
    if resumed and conn.execute("SELECT 1 FROM audit_logs WHERE action = 'project.export_download' AND target_id = ? AND actor_user_id = ? LIMIT 1",
                                (job_id, user.id)).fetchone() is None:
        resumed = False
    if not resumed:
        with tx(conn):
            audit.append(conn, at=at, action="project.export_download", actor_user_id=user.id, actor_login_id=user.login_id,
                         target_type="data_job", target_id=job_id,
                         detail={"file": name, "bytes": path.stat().st_size, "projects": json.loads(r["project_ids"] or "[]")},
                         client_ip=client_ip(request))
    return FileResponse(path, media_type="application/zip", filename=name, headers={"Cache-Control": "no-store"})


# ---------- 기동 때 정리 · 오래된 파일 지우기 ----------

def recover(settings, conn: sqlite3.Connection, at: datetime) -> int:
    """서버가 작업 도중에 꺼졌다 — 넣다 만 것을 지우고 잠금을 풀고 실패로 남긴다."""
    rows = conn.execute("SELECT id, kind, created_by FROM data_jobs WHERE active = 1").fetchall()
    for r in rows:
        if r["kind"] == "import":
            project_io.discard(settings, conn, r["id"])
            with tx(conn):
                audit.append(conn, at=at, action="project.import_rejected", actor_user_id=r["created_by"],
                             target_type="project", detail={"job": r["id"], "reason": "서버가 다시 시작되어 중단"})
        if r["kind"] == "ip_location":  # 넣다 만 작업용 표 (FR-159-3)
            from . import ip_location_load
            ip_location_load.discard(conn)
            with tx(conn):
                audit.append(conn, at=at, action="ip_location.load_rejected", actor_user_id=r["created_by"],
                             target_type="ip_location", detail={"job": r["id"], "reason": "서버가 다시 시작되어 중단"})
        with tx(conn):
            conn.execute("UPDATE projects SET lock_job = NULL, lock_kind = NULL WHERE lock_job = ?", (r["id"],))
        _finish(conn, r["id"], "failed", at, message=Msg("서버가 다시 시작되어 중단되었습니다. 다시 하세요."))
        shutil.rmtree(jobs_dir(settings) / r["id"], ignore_errors=True)
        (jobs_dir(settings) / f"{r['id']}.zip.part").unlink(missing_ok=True)
    return len(rows)


def prune(settings, conn: sqlite3.Connection, at: datetime) -> int:
    """보관 기간이 지난 내보내기 zip 을 지운다. 기록(data_jobs 행)은 남긴다."""
    n = 0
    for r in conn.execute("SELECT id, file_name FROM data_jobs WHERE file_name IS NOT NULL AND updated_at < ?",
                          (iso(at - DATA_JOB_KEEP),)).fetchall():
        (jobs_dir(settings) / r["file_name"]).unlink(missing_ok=True)
        with tx(conn):
            conn.execute("UPDATE data_jobs SET file_name = NULL WHERE id = ?", (r["id"],))
        n += 1
    return n
