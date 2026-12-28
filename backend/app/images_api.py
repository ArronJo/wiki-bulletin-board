"""이미지 · 첨부 파일 업로드 · 내려주기 (FR-23 · NFR-06 · NFR-10).

- 형식은 확장자가 아니라 내용으로 판정한다 — pillow 로 열어 PNG · JPEG · GIF · WebP 면 이미지(본문에 그림으로 보인다)
- 그 밖의 파일은 첨부 파일로 받는다 (2026-12-17). 실행 파일만 막는다 (attachments.py). 저장 이름 .bin · 형식 octet-stream,
  이 주소(GET /api/images/…)로는 내주지 않고 파일 관리의 내려받기(files_api — 사유 · 감사 로그 · 무결성 확인)로만 준다
- 디스크 이름은 보안 난수. 올린 파일 이름은 표시용으로만 DB 에 둔다
- 내려줄 때도 로그인을 확인한다. 휴지통 페이지의 이미지는 관리자만
"""

from __future__ import annotations

import hashlib
import logging
import io
import secrets
import sqlite3
from datetime import datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from PIL import Image
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from . import attachments, audit, doc_types, file_store, image_store, locks, privacy, upload_quota
from .secret_store import FileSealError
from .db import iso, tx
from .deps import client_ip, get_conn, now
from .errors import ApiError
from .access import can_edit
from .pages_api import image_in_live_page, load_page

log = logging.getLogger("wiki.images")
from .policy import ATTACHMENT_EXT, ATTACHMENT_MIME, UPLOAD_FORMATS, UPLOAD_MAX_BYTES, UPLOAD_MAX_PIXELS
from .sessions import CurrentUser, current_user

router = APIRouter(prefix="/api")

_CHUNK = 1024 * 1024
_MULTIPART_OVERHEAD = 64 * 1024  # 파일 앞뒤의 multipart 경계 · 헤더 몫


async def _read_limited(upload: UploadFile) -> bytes:
    buf = bytearray()
    while chunk := await upload.read(_CHUNK):
        buf += chunk
        if len(buf) > UPLOAD_MAX_BYTES:
            raise ApiError(413, "FILE_TOO_LARGE", "파일이 너무 큽니다.")
    return bytes(buf)


def _detect(data: bytes) -> tuple[str, str]:
    """(mime, 확장자). 허용 형식이 아니거나 깨진 이미지면 415."""
    try:
        with Image.open(io.BytesIO(data)) as im:
            fmt = im.format
            width, height = im.size
            im.verify()
    except Exception as exc:  # noqa: BLE001 — pillow 는 형식마다 다른 예외를 낸다
        raise ApiError(415, "UNSUPPORTED_IMAGE", "PNG · JPEG · GIF · WebP 이미지만 올릴 수 있습니다.") from exc
    if fmt not in UPLOAD_FORMATS:
        raise ApiError(415, "UNSUPPORTED_IMAGE", "PNG · JPEG · GIF · WebP 이미지만 올릴 수 있습니다.")
    if width * height > UPLOAD_MAX_PIXELS:
        raise ApiError(413, "IMAGE_TOO_MANY_PIXELS", "이미지 해상도가 너무 큽니다.")
    return UPLOAD_FORMATS[fmt]


def detect_upload(data: bytes, filename: str | None, groups: set[str] | None = None) -> tuple[str, str]:
    """(mime, 확장자). 허용 이미지면 이미지로, 아니면 첨부 파일(ATTACHMENT_MIME, ATTACHMENT_EXT)로.
    groups — 시스템 설정에서 켠 형식 묶음 (doc_types.enabled_groups). 주면 첨부는 그 묶음의 형식만, 내용 검사(doc_types.detect)를
    거쳐 받는다 (2026-12-17 요청자 지시 — 업로드 형식 설정을 위키 전체에). None 이면 실행 파일만 막는다 — 스페이스 가져오기가 쓴다
    (예전에 올린 첨부를 되살릴 수 있게). 본문 이미지(_detect)는 설정과 상관없이 받는다 (편집기 기본 기능).
    해상도가 너무 큰 이미지는 첨부로 돌리지 않고 거절한다 (413 — 이미지로 올리려던 것이다)"""
    try:
        return _detect(data)
    except ApiError as e:
        if e.code != "UNSUPPORTED_IMAGE":
            raise
    if groups is None:
        attachments.check(data, filename)
    else:
        doc_types.detect(data, filename or "", groups)  # 실행 파일 판정(attachments.check)도 이 안에서 한다
    return ATTACHMENT_MIME, ATTACHMENT_EXT


@router.post("/pages/{page_id}/images")
async def upload_image(
    page_id: int, request: Request, user: CurrentUser = Depends(current_user),
    conn: sqlite3.Connection = Depends(get_conn), at: datetime = Depends(now),
):
    # 파일을 함수 인자(UploadFile)로 받으면 FastAPI 가 로그인 확인보다 먼저 본문 전체를 디스크에 받는다.
    # 그래서 본문은 로그인 · 권한 · 크기를 확인한 뒤에 직접 읽는다.
    page = load_page(conn, page_id, viewer=user)
    if not can_edit(conn, user, page):
        raise ApiError(403, "FORBIDDEN", "이 페이지에 파일을 올릴 권한이 없습니다.")
    try:
        declared = int(request.headers["content-length"])
    except (KeyError, ValueError):
        raise ApiError(411, "LENGTH_REQUIRED", "요청 길이(Content-Length)가 필요합니다.") from None
    if declared > UPLOAD_MAX_BYTES + _MULTIPART_OVERHEAD:  # 서버(uvicorn)는 이 길이보다 많이 받지 않는다
        raise ApiError(413, "FILE_TOO_LARGE", "파일이 너무 큽니다.")
    async with request.form(max_files=1, max_fields=1) as form:  # 나가면서 임시 파일을 지운다
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise ApiError(400, "INVALID_INPUT", "입력값이 올바르지 않습니다.", {"fields": ["file"]})
        data = await _read_limited(file)
        filename = file.filename
    # 내용 검사는 오래 걸릴 수 있다 — 다른 요청이 기다리지 않게 스레드에서 기다린다 (6차 F7)
    mime, ext = await run_in_threadpool(detect_upload, data, filename, doc_types.enabled_groups(conn))  # 관리자가 켠 형식만
    name = f"{secrets.token_urlsafe(24)}.{ext}"
    uploads = request.app.state.settings.uploads_dir
    upload_quota.check(conn, uploads, user.id, len(data))  # 사람별 용량 · 남은 디스크 (보안 점검 2차 F6)
    path = image_store.write(image_store.path_for(uploads, page["project_id"], page_id, name), data)
    original = (filename or ("file" if ext == ATTACHMENT_EXT else "image"))[-200:]
    try:
        with tx(conn):
            # 올리는 사이 페이지가 지워졌거나 권한이 바뀌었을 수 있다
            if not can_edit(conn, user, load_page(conn, page_id, viewer=user)):
                raise ApiError(403, "FORBIDDEN", "이 페이지에 파일을 올릴 권한이 없습니다.")
            cur = conn.execute(
                """INSERT INTO images (page_id, stored_name, original_name, mime_type, size_bytes, sha256,
                                       uploaded_at, uploaded_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (page_id, name, original, mime, len(data), hashlib.sha256(data).hexdigest(), iso(at), user.id),
            )
            audit.append(conn, at=at, action="image.upload", actor_user_id=user.id, actor_login_id=user.login_id,
                         target_type="page", target_id=page_id,
                         detail={"image_id": cur.lastrowid, "size": len(data), "mime": mime,
                                 # 개인 스페이스면 파일 이름을 남기지 않는다 (감사 로그는 관리자가 본다, FR-145)
                                 **({"personal": True} if page["personal_of"] is not None else {"name": original})},
                         client_ip=client_ip(request))
    except BaseException:
        path.unlink(missing_ok=True)  # DB 에 못 넣었으면 파일도 남기지 않는다
        image_store.prune(uploads, path.parent)
        raise
    return {"image_id": cur.lastrowid, "url": f"/api/images/{name}", "kind": "file" if ext == ATTACHMENT_EXT else "image",
            "name": original, "size": len(data)}


@router.get("/images/{name}")
def get_image(name: str, request: Request, user: CurrentUser = Depends(current_user),
              conn: sqlite3.Connection = Depends(get_conn)):
    row = conn.execute(
        """SELECT i.id, i.stored_name, i.page_id, p.project_id, i.mime_type, i.sha256, i.deleted_at AS file_deleted_at, p.deleted_at,
                  pr.lock_job, pr.lock_kind, pr.import_job, pr.personal_of
           FROM images i JOIN pages p ON p.id = i.page_id JOIN projects pr ON pr.id = p.project_id
           WHERE i.stored_name = ?""",
        (name,),
    ).fetchone()
    if row is None or not privacy.can_view(user, row["personal_of"]) or (
            row["deleted_at"] and not user.is_admin and not image_in_live_page(conn, user, row["id"])):
        raise ApiError(404, "IMAGE_NOT_FOUND", "이미지를 찾을 수 없습니다.")  # 남의 개인 스페이스 이미지도 없는 것으로 (FR-145)
    if row["mime_type"] == ATTACHMENT_MIME:
        # 첨부 파일은 이 주소로 열지 않는다 — 브라우저가 html 등을 위키 주소에서 열면 스크립트가 돈다. 파일 관리의 내려받기로만
        raise ApiError(404, "IMAGE_NOT_FOUND", "이미지를 찾을 수 없습니다.")
    if row["file_deleted_at"]:  # 지운 파일 (FR-167) — 본문 · 지난 버전에는 '볼 수 없음' 자리표시가 보인다
        raise ApiError(410, "FILE_DELETED", "삭제된 파일입니다.")
    locks.ensure_open(row)  # 잠긴 프로젝트의 이미지 (FR-127)
    path = image_store.locate(request.app.state.settings.uploads_dir, row["project_id"], row["page_id"], row["stored_name"])
    if path is None:
        raise ApiError(404, "IMAGE_NOT_FOUND", "이미지를 찾을 수 없습니다.")
    # no-cache: 저장해 두되 쓸 때마다 서버에 다시 묻는다. 지운 파일(FR-167)이 브라우저 캐시에 남아 계속 보이지 않게 —
    # 예전 max-age=3600 은 지운 뒤에도 최대 1시간 보였다. 바뀌지 않았으면 본문 없이 304 (ETag = 올릴 때의 내용 해시)
    etag = f'"{row["sha256"]}"'
    headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-cache", "ETag": etag}
    if etag in [t.strip() for t in request.headers.get("if-none-match", "").split(",")]:
        return Response(status_code=304, headers=headers)
    try:
        data = file_store.read(path)  # 디스크에는 암호문 (file_store)
    except FileSealError:
        log.warning("image open failed: %s", row["stored_name"])
        raise ApiError(409, "FILE_INTEGRITY", "파일을 열 수 없습니다. 관리자에게 알려 주세요.") from None
    return Response(data, media_type=row["mime_type"], headers=headers)
