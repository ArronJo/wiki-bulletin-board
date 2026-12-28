"""파일 관리 (FR-167, 2026-11-30 요청자 지시) — 페이지에 올린 파일(images 표) 목록 · 다운로드 · 삭제 · 되살리기.

| 무엇 | 누가 | 감사 로그 |
|---|---|---|
| 페이지의 파일 목록 (`GET /api/pages/{id}/files`) | 그 페이지를 볼 수 있는 사람 | — |
| 전체 파일 목록 (`GET /api/admin/files`) | owner 이상. 남의 개인 스페이스 파일은 빼고 (FR-145) | — |
| 다운로드 (`POST /api/files/{id}/download` → `GET /api/files/download/{ticket}`) | 볼 수 있는 사람. 삭제한 파일은 owner 이상만 | `file.download` (사유) · 내용이 해시와 다르면 `file.integrity_fail` 로 막는다 |
| 삭제 (`POST /api/files/{id}/delete`) | 그 페이지를 편집할 수 있는 사람 + owner 이상. 사유 + 비밀번호 | `file.delete` · 비밀번호 틀림 `file.delete_fail` |
| 되살리기 (`POST /api/admin/files/{id}/restore`) | owner 이상 | `file.restore` |
| 영구 삭제 (정리 작업) | 서버 — 보관 기간(retention.py)이 지난 삭제 파일 | `file.purge` |

- 삭제는 바로 숨긴다: 본문 · 지난 버전에서 그 이미지는 '볼 수 없음' 자리표시로 보인다 (GET /api/images/{name} 이 410).
- 다운로드는 두 단계다. 먼저 사유를 받아 감사 로그에 남기고 표(ticket)를 준다. 화면은 그 표로 조각(Range)을 나눠 받는다.
  표는 그 세션에서만 · FILE_DOWNLOAD_TICKET_TTL 동안 쓸 수 있다. 서버 메모리에 둔다 — 서버가 하나라는 전제 (docs/design/13 §1-2).
- 표를 줄 때 디스크의 파일을 올릴 때의 SHA-256(images.sha256)과 비교한다. 다르면 내주지 않는다 — 바뀐 파일을 받지 않게.
  화면도 받은 조각을 모아 같은 해시인지 다시 확인한다.
"""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from . import audit, file_store, image_store, locks, pages_api, privacy
from .secret_store import FileSealError
from .access import can_edit
from .auth_api import confirm_password, open_for_user
from .db import iso, parse_iso, tx
from .deps import client_ip, get_conn, now
from .errors import ApiError
from .pages_api import load_page
from .password_transport import Envelope
from .policy import (
    FILE_DOWNLOAD_CHUNK_BYTES,
    FILE_DOWNLOAD_TICKET_TTL,
    FILE_LIST_LIMIT,
    FILE_REASON_MAX,
    FILE_REASON_MIN,
)
from .retention import retention
from .sessions import CurrentUser, admin_user, current_user

router = APIRouter(prefix="/api")

_SELECT = """SELECT i.id, i.page_id, i.stored_name, i.original_name, i.mime_type, i.size_bytes, i.sha256, i.uploaded_at,
                    i.deleted_at, i.delete_reason, up.display_name AS uploaded_by_name, dl.display_name AS deleted_by_name,
                    p.title AS page_title, p.deleted_at AS page_deleted_at, p.project_id, pr.name AS project_name,
                    pr.personal_of, pr.lock_job, pr.lock_kind, pr.import_job
             FROM images i
             JOIN pages p ON p.id = i.page_id
             JOIN projects pr ON pr.id = p.project_id
             LEFT JOIN users up ON up.id = i.uploaded_by
             LEFT JOIN users dl ON dl.id = i.deleted_by"""


def _out(r: sqlite3.Row, keep=None) -> dict:
    d = {"id": r["id"], "page_id": r["page_id"], "page_title": r["page_title"], "page_deleted": r["page_deleted_at"] is not None,
         "project_id": r["project_id"], "project_name": r["project_name"], "name": r["original_name"], "mime_type": r["mime_type"],
         "size": r["size_bytes"], "sha256": r["sha256"], "uploaded_at": r["uploaded_at"], "uploaded_by_name": r["uploaded_by_name"],
         "deleted_at": r["deleted_at"], "deleted_by_name": r["deleted_by_name"], "delete_reason": r["delete_reason"],
         "url": f"/api/images/{r['stored_name']}"}
    if r["deleted_at"] and keep is not None:
        d["purge_at"] = iso(parse_iso(r["deleted_at"]) + keep)
    return d


def _reason(raw: str) -> str:
    text = " ".join((raw or "").split())
    if not FILE_REASON_MIN <= len(text) <= FILE_REASON_MAX:
        raise ApiError(400, "INVALID_REASON", "사유를 {min}~{max}자로 적으세요.", params={"min": FILE_REASON_MIN, "max": FILE_REASON_MAX})
    return text


def _load_file(conn: sqlite3.Connection, user: CurrentUser, file_id: int) -> sqlite3.Row:
    """파일 행 + 볼 수 있는지. 못 보면 없는 것으로 (남의 개인 스페이스 · 휴지통의 페이지는 owner 이상만)."""
    r = conn.execute(f"{_SELECT} WHERE i.id = ?", (file_id,)).fetchone()
    if r is None or not privacy.can_view(user, r["personal_of"]) or (
            r["page_deleted_at"] and not user.is_admin and not pages_api.image_in_live_page(conn, user, file_id)):
        raise ApiError(404, "FILE_NOT_FOUND", "파일을 찾을 수 없습니다.")
    locks.ensure_open(r)
    return r


def _private_name(r: sqlite3.Row) -> dict:
    """감사 로그는 owner 도 읽는다 — 개인 스페이스 파일은 이름 대신 표시만 남긴다 (images_api 등 다른 기록과 같다, 보안 점검 F16)"""
    return {"personal": True} if r["personal_of"] is not None else {"name": r["original_name"]}


def _detail(r: sqlite3.Row, **extra) -> dict:
    if r["personal_of"] is not None:
        extra.pop("reason", None)  # 사람이 적은 까닭도 개인 스페이스면 남기지 않는다 (F16)
    return {"file_id": r["id"], **_private_name(r), "page_id": r["page_id"], "project_id": r["project_id"],
            "size": r["size_bytes"], "sha256": r["sha256"], **extra}


# ---------- 목록 ----------

@router.get("/pages/{page_id}/files")
def page_files(page_id: int, user: CurrentUser = Depends(current_user), conn: sqlite3.Connection = Depends(get_conn),
               at: datetime = Depends(now)):
    """이 페이지에 올린 파일 (삭제한 것은 빼고). can_delete — 이 사람이 지울 수 있는가 (편집 가능자 + owner 이상)"""
    page = load_page(conn, page_id, viewer=user)
    rows = conn.execute(f"{_SELECT} WHERE i.page_id = ? AND i.deleted_at IS NULL ORDER BY i.id", (page_id,)).fetchall()
    deleted = conn.execute("SELECT COUNT(*) FROM images WHERE page_id = ? AND deleted_at IS NOT NULL", (page_id,)).fetchone()[0]
    others = privacy.is_others_personal(user, page["personal_of"])
    if others:
        # primary-owner 가 남의 개인 스페이스 파일 목록을 봤다 — 페이지 열람(page.view_private)과 같이 남긴다 (보안 점검 F21)
        with tx(conn):
            audit.append(conn, at=at, action="file.view_private", actor_user_id=user.id, actor_login_id=user.login_id,
                         target_type="page", target_id=page_id, detail={"owner_user_id": page["personal_of"], "files": len(rows)})
    return {"files": [_out(r) for r in rows], "deleted_count": deleted,
            "can_delete": not others and (user.is_admin or can_edit(conn, user, page)), "reason_max": FILE_REASON_MAX}


@router.get("/admin/files")
def admin_files(status: Literal["active", "deleted", "all"] = "active", q: str = "", project_id: int | None = None,
                before_id: int | None = None, user: CurrentUser = Depends(admin_user),
                conn: sqlite3.Connection = Depends(get_conn)):
    """전체 파일 — 최신순 FILE_LIST_LIMIT 줄씩. q 는 파일 이름 · 페이지 제목에 든 글자. 남의 개인 스페이스는 뺀다 (FR-145)"""
    where, args = ["(pr.personal_of IS NULL OR pr.personal_of = ?)"], [user.id]
    if status == "active":
        where.append("i.deleted_at IS NULL")
    elif status == "deleted":
        where.append("i.deleted_at IS NOT NULL")
    if q.strip():
        like = "%" + q.strip()[:100].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append("(i.original_name LIKE ? ESCAPE '\\' OR p.title LIKE ? ESCAPE '\\')")
        args += [like, like]
    if project_id is not None:
        where.append("p.project_id = ?")
        args.append(project_id)
    if before_id is not None:
        where.append("i.id < ?")
        args.append(before_id)
    rows = conn.execute(f"{_SELECT} WHERE {' AND '.join(where)} ORDER BY i.id DESC LIMIT ?",
                        (*args, FILE_LIST_LIMIT + 1)).fetchall()
    keep = retention(conn)
    more = len(rows) > FILE_LIST_LIMIT
    rows = rows[:FILE_LIST_LIMIT]
    totals = conn.execute(
        """SELECT COUNT(*) FILTER (WHERE i.deleted_at IS NULL), COUNT(*) FILTER (WHERE i.deleted_at IS NOT NULL),
                  COALESCE(SUM(i.size_bytes) FILTER (WHERE i.deleted_at IS NULL), 0)
           FROM images i JOIN pages p ON p.id = i.page_id JOIN projects pr ON pr.id = p.project_id
           WHERE pr.personal_of IS NULL OR pr.personal_of = ?""", (user.id,)).fetchone()
    return {"files": [_out(r, keep) for r in rows], "next_before_id": rows[-1]["id"] if more else None,
            "totals": {"active": totals[0], "deleted": totals[1], "active_bytes": totals[2]},
            "retention_days": keep.days, "reason_max": FILE_REASON_MAX}


# ---------- 다운로드 (사유 → 표 → 조각) ----------

@dataclass(frozen=True)
class _Ticket:
    user_id: int
    session_hash: str
    file_id: int
    path: Path
    name: str
    mime: str
    expires: datetime


_tickets: dict[str, _Ticket] = {}
_tickets_lock = threading.Lock()


def _sha256_of(path: Path) -> str | None:
    """풀어 낸 내용의 해시 (올릴 때 DB 에 남긴 값과 비교한다). 열 수 없으면(위변조 · 다른 키) None."""
    try:
        return hashlib.sha256(file_store.read(path)).hexdigest()
    except FileSealError:
        return None


class ReasonBody(BaseModel):
    reason: str


@router.post("/files/{file_id}/download")
def start_download(file_id: int, body: ReasonBody, request: Request, user: CurrentUser = Depends(current_user),
                   conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    reason = _reason(body.reason)
    r = _load_file(conn, user, file_id)
    pages_api.audit_after_reset(conn, user, r["personal_of"], "file", file_id, at)  # 6차 F31
    if r["deleted_at"] and not user.is_admin:
        raise ApiError(410, "FILE_DELETED", "삭제된 파일입니다.")
    path = image_store.locate(request.app.state.settings.uploads_dir, r["project_id"], r["page_id"], r["stored_name"])
    if path is None:
        raise ApiError(404, "FILE_NOT_FOUND", "파일을 찾을 수 없습니다.")
    actual = _sha256_of(path)
    ip = client_ip(request)
    if actual != r["sha256"]:
        with tx(conn):
            audit.append(conn, at=at, action="file.integrity_fail", actor_user_id=user.id, actor_login_id=user.login_id,
                         target_type="file", target_id=r["id"], detail=_detail(r, actual_sha256=actual, reason=reason), client_ip=ip)
        raise ApiError(409, "FILE_INTEGRITY", "파일 내용이 올릴 때와 달라 내려받을 수 없습니다. 관리자에게 알리세요.")
    with tx(conn):
        audit.append(conn, at=at, action="file.download", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="file", target_id=r["id"], detail=_detail(r, reason=reason), client_ip=ip)
    ticket = secrets.token_urlsafe(32)
    with _tickets_lock:
        for k in [k for k, v in _tickets.items() if v.expires <= at]:
            del _tickets[k]
        _tickets[ticket] = _Ticket(user.id, user.session_hash, r["id"], path, r["original_name"], r["mime_type"],
                                   at + FILE_DOWNLOAD_TICKET_TTL)
    return {"ticket": ticket, "name": r["original_name"], "size": r["size_bytes"], "sha256": r["sha256"],
            "mime_type": r["mime_type"], "chunk_size": FILE_DOWNLOAD_CHUNK_BYTES}


@router.get("/files/download/{ticket}")
def download_chunk(ticket: str, request: Request, user: CurrentUser = Depends(current_user),
                   conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    """표로 파일을 받는다 — Range 헤더로 조각을 나눠 받을 수 있다 (206). 표는 그 세션에서만, 시간 안에만"""
    with _tickets_lock:
        t = _tickets.get(ticket)
    if t is None or t.expires <= at or t.user_id != user.id or t.session_hash != user.session_hash:
        raise ApiError(404, "DOWNLOAD_EXPIRED", "다운로드 시간이 지났습니다. 다시 받으세요.")
    # 표를 받은 뒤에 파일이 지워졌거나 · 페이지가 휴지통으로 갔거나 · 스페이스가 잠겼으면 조각도 주지 않는다
    r = _load_file(conn, user, t.file_id)
    if r["deleted_at"] and not user.is_admin:
        raise ApiError(410, "FILE_DELETED", "삭제된 파일입니다.")
    try:
        data = file_store.read(t.path)  # 디스크에는 암호문 — 풀어서 요청한 조각만 준다 (파일 하나 최대 UPLOAD_MAX_BYTES)
    except FileNotFoundError:
        raise ApiError(404, "FILE_NOT_FOUND", "파일을 찾을 수 없습니다.") from None
    except FileSealError:
        raise ApiError(409, "FILE_INTEGRITY", "파일 내용이 올릴 때와 달라 내려받을 수 없습니다. 관리자에게 알리세요.") from None
    return file_store.range_response(request, data, t.mime, {
        "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store", "Content-Disposition": file_store.disposition(t.name)})


# ---------- 삭제 · 되살리기 · 영구 삭제 ----------

class DeleteBody(BaseModel):
    reason: str
    password_envelope: Envelope  # {password} 를 담은 봉투 (FR-134) — 지우기 전 본인 재확인


@router.post("/files/{file_id}/delete")
def delete_file(file_id: int, body: DeleteBody, request: Request, user: CurrentUser = Depends(current_user),
                conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    reason = _reason(body.reason)
    password = open_for_user(request, body.password_envelope, "reauth", user, at)["password"]
    r = _load_file(conn, user, file_id)
    if r["deleted_at"]:
        raise ApiError(409, "FILE_DELETED", "이미 삭제된 파일입니다.")
    page = load_page(conn, r["page_id"], include_deleted=user.is_admin, viewer=user)
    # 남의 개인 스페이스는 primary-owner 에게도 읽기 전용이다 (FR-145) — 관리자 예외보다 먼저 본다 (보안 점검 F11)
    if privacy.is_others_personal(user, r["personal_of"]) or not (user.is_admin or can_edit(conn, user, page)):
        raise ApiError(403, "FORBIDDEN", "이 파일을 삭제할 권한이 없습니다.")
    ip = client_ip(request)
    confirm_password(conn, user, password, at, ip, "file.delete_fail")
    with tx(conn):
        conn.execute("UPDATE images SET deleted_at = ?, deleted_by = ?, delete_reason = ? WHERE id = ? AND deleted_at IS NULL",
                     (iso(at), user.id, reason, file_id))
        audit.append(conn, at=at, action="file.delete", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="file", target_id=file_id, detail=_detail(r, reason=reason), client_ip=ip)
    keep = retention(conn)
    return {"ok": True, "purge_at": iso(at + keep)}


@router.post("/admin/files/{file_id}/restore")
def restore_file(file_id: int, request: Request, user: CurrentUser = Depends(admin_user),
                 conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now)):
    r = _load_file(conn, user, file_id)
    if privacy.is_others_personal(user, r["personal_of"]):  # 읽기 전용 (FR-145, 보안 점검 F12) — 휴지통 복구(trash_api)와 같다
        raise ApiError(403, "FORBIDDEN", "다른 사람의 개인 스페이스 파일은 되살릴 수 없습니다.")
    if not r["deleted_at"]:
        raise ApiError(409, "FILE_NOT_DELETED", "삭제되지 않은 파일입니다.")
    with tx(conn):
        conn.execute("UPDATE images SET deleted_at = NULL, deleted_by = NULL, delete_reason = NULL WHERE id = ?", (file_id,))
        audit.append(conn, at=at, action="file.restore", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="file", target_id=file_id, detail=_detail(r, deleted_at=r["deleted_at"]), client_ip=client_ip(request))
    return {"ok": True}


def purge_deleted(conn: sqlite3.Connection, uploads_dir: Path, cutoff: datetime, at: datetime) -> int:
    """보관 기간이 지난 삭제 파일을 지운다 (정리 작업). 행을 먼저 지우고 파일은 뒤에 — 파일 삭제가 실패해도
    고아 파일 정리(trash.orphan_files)가 다시 지운다."""
    with tx(conn):  # 고르기부터 한 트랜잭션 — 고른 뒤 되살린 파일을 지우지 않게
        rows = conn.execute(
            """SELECT i.id, i.stored_name, i.page_id, i.original_name, i.size_bytes, i.sha256, i.deleted_at, p.project_id, pr.personal_of
               FROM images i JOIN pages p ON p.id = i.page_id JOIN projects pr ON pr.id = p.project_id
               WHERE i.deleted_at IS NOT NULL AND i.deleted_at < ?""",
            (iso(cutoff),)).fetchall()
        for r in rows:
            conn.execute("DELETE FROM images WHERE id = ?", (r["id"],))
            audit.append(conn, at=at, action="file.purge", target_type="file", target_id=r["id"],
                         detail={"file_id": r["id"], **_private_name(r), "page_id": r["page_id"], "project_id": r["project_id"],
                                 "size": r["size_bytes"], "sha256": r["sha256"], "deleted_at": r["deleted_at"]})
    for r in rows:
        image_store.remove(uploads_dir, r["project_id"], r["page_id"], r["stored_name"])
    return len(rows)
