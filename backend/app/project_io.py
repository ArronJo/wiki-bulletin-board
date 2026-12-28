"""프로젝트 내보내기 · 가져오기 — 흘려 쓰고 흘려 읽는다 (FR-120 ~ 131, D-41 ~ 48). 관리자.

메모리에 프로젝트 전체를 올리지 않는다 (2026-11-19 크기 시험에서 파일 크기의 7~10배를 쓴 것을 바꿨다).
- 내보내기: DB 를 한 행씩 읽어 zip 에 바로 쓴다. 버전 본문은 DB 에 저장된 JSON 글자를 그대로 옮긴다 (풀었다 다시 만들지 않는다)
- 가져오기: 올라온 것은 디스크에 두고 두 번 훑는다 — ① 검사(구조 · 본문 · 이미지) ② 짧은 트랜잭션으로 나눠 넣기
  넣는 동안 그 프로젝트는 잠겨 있어(locks.py) 아무도 보지 못한다. 실패하면 이 작업이 넣은 것(import_job)을 지운다
작업을 돌리고 진행률을 남기는 것은 data_jobs.py.

폴더 — <스페이스이름>[-외N개]-<UTC시각>/<순번-이름>/ 마다
    manifest.json          형식 · 만든 사람 · 프로젝트 이름 · 행 수 · 파일마다 sha256 (서명 없음, D-44)
    pages.jsonl            살아 있는 페이지. 사람은 아이디(login_id)로 적는다 — 번호는 서버마다 다르다
    page_versions.jsonl    모든 버전 (D-43)
    images.jsonl · images/ 첨부 이미지
    page_editors.jsonl     페이지별 편집 권한
    project_editors.jsonl  프로젝트 편집자
    page_comments.jsonl    댓글 · 답글 (이 파일이 없는 예전 내보내기도 그대로 가져온다)
    timelines.jsonl · timeline_items.jsonl · timeline_files.jsonl · timeline_files/
                           스페이스 타임라인 · 일정 · 첨부 문서 (2026-12-03 — 없는 예전 내보내기도 그대로 가져온다)
    무엇을 넣을지는 스페이스마다 고른다 (parts: pages · timelines). 고르지 않은 쪽은 빈 파일 · 없는 파일이다.
    휴지통 · 저장하지 않은 공동 초안은 넣지 않는다
JSONL: 한 줄에 한 행, UTF-8, \\n 에서만 자른다. U+2028 · U+2029 · U+0085 는 \\uXXXX 로 적는다.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
import string
import unicodedata
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import IO, Callable, Iterator

from . import audit, file_store, image_store, project_avatar, project_labels, search_index
from .comments_api import _clean as clean_comment
from .content import clean_body, image_names
from .db import iso, parse_iso, tx
from .errors import ApiError
from .i18n import Msg, MsgError
from .images_api import _detect, detect_upload
from . import doc_types, timeline_api
from .pages_api import clean_title, link_images, load_project
from .policy import (ATTACHMENT_EXT, IMPORT_MAX_BYTES, IMPORT_ROWS_MAX, PAGE_WIDTH_MODES, PROJECT_NAME_MAX_LENGTH, SOURCE_AUTHOR_MAX, TIMELINE_DEPTH_MAX,
                     TIMELINE_FILES_PER_ITEM, TIMELINE_ITEMS_MAX, TIMELINES_PER_SPACE, UPLOAD_MAX_BYTES)

FORMAT = "wiki-project"
FORMAT_VERSION = 1
TABLES = ["pages", "page_versions", "images", "page_editors", "project_editors"]  # 반드시 있어야 하는 파일
COMMENTS_FILE = "page_comments.jsonl"  # 선택 — 댓글 기능 전에 만든 내보내기에는 없다 (형식 버전은 그대로)
TIMELINE_TABLES = ["timelines", "timeline_items", "timeline_files"]  # 선택 — 타임라인 내보내기 전(2026-12-03)에 만든 것에는 없다
PARTS = ("pages", "timelines")  # 스페이스마다 고르는 내용
_TL_FILE = re.compile(r"^[A-Za-z0-9_-]{16,64}\.[a-z0-9]{1,5}$")
BATCH = 200                     # 가져올 때 한 트랜잭션에 넣는 행 수 — 다른 사람의 쓰기가 오래 기다리지 않게
_CHUNK = 1024 * 1024
_MANIFEST_MAX = 16 * 1024 * 1024
_LINE_MAX_BYTES = 16 * 1024 * 1024  # JSONL 한 줄 (본문 JSON 상한 2MB 가 글자 이스케이프로 늘어나도 들어간다)
_PAGE_LINK = re.compile(r"^/pages/(\d+)(/.*)?$")
_IMAGE_SRC = re.compile(r"^/api/images/([A-Za-z0-9_-]{16,64}\.(?:png|jpg|gif|webp|bin))$")  # bin = 첨부 파일 (2026-12-17)
# 운영체제가 몰래 만드는 파일 — 폴더 · zip 어느 쪽이든 건너뛴다 (macOS Finder 의 .DS_Store 가 흔하다)
_OS_JUNK = re.compile(r"(^|/)(\.DS_Store|Thumbs\.db|desktop\.ini|\._[^/]*)$|(^|/)__MACOSX(/|$)")
# JSON 은 이 글자들을 그대로 둘 수 있지만 여러 도구(파이썬 splitlines · 일부 편집기)가 줄바꿈으로 본다
_LINE_BREAKERS = {" ": "\\u2028", " ": "\\u2029", "\u0085": "\\u0085"}

Progress = Callable[[str, int, int], None]  # (단계, 한 것, 전체)


class ImportRejected(MsgError, ValueError):
    """가져오기를 거부한 이유 (사용자에게 그대로 보여 준다). 원문 + 자리 값 — 화면 언어로 바꾼다 (i18n.MsgError)."""


def _escape_breakers(s: str) -> str:
    for ch, esc in _LINE_BREAKERS.items():
        s = s.replace(ch, esc)
    return s


def _line(obj) -> bytes:
    return (_escape_breakers(json.dumps(obj, ensure_ascii=False, separators=(",", ":"))) + "\n").encode("utf-8")


# ======================================================================
# 내보내기
# ======================================================================

def _safe_name(name: str) -> str:
    """파일 이름에 못 쓰는 글자는 '_' 로 (Windows · macOS · Linux 공통), 60자까지"""
    return (re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip(" .") or "project")[:60]


def _folder_name(n: int, name: str) -> str:
    """'01-이름' — 순번을 붙여 이름이 겹쳐도 폴더는 겹치지 않는다."""
    return f"{n:02d}-{_safe_name(name)}"


def export_name(names: list[str], at: datetime) -> str:
    """내보내기 파일 이름(확장자 빼고) · zip 안 맨 위 폴더 이름 — 어느 스페이스인지 보이게.
    하나면 '이름-시각', 여럿이면 '첫이름-외N개-시각'. 시각은 UTC"""
    head = _safe_name(names[0]) if names else "projects"
    if len(names) > 1:
        head += f"-외{len(names) - 1}개"
    return f"{head}-{at.strftime('%Y%m%dT%H%M%SZ')}"


def _write_entry(z: zipfile.ZipFile, arcname: str, chunks: Iterator[bytes]) -> dict:
    """zip 안 파일 하나를 흘려 쓰며 sha256 · 크기를 센다."""
    h, n = hashlib.sha256(), 0
    with z.open(arcname, "w", force_zip64=True) as fh:
        for c in chunks:
            fh.write(c)
            h.update(c)
            n += len(c)
    return {"sha256": h.hexdigest(), "bytes": n}


def export_total(conn: sqlite3.Connection, project_ids: list[int]) -> int:
    """진행률의 '전체' — 페이지 + 버전 + 이미지 행 수."""
    marks = ",".join("?" * len(project_ids))
    return conn.execute(
        f"""SELECT (SELECT COUNT(*) FROM pages WHERE project_id IN ({marks}) AND deleted_at IS NULL)
                 + (SELECT COUNT(*) FROM page_versions v JOIN pages p ON p.id = v.page_id
                    WHERE p.project_id IN ({marks}) AND p.deleted_at IS NULL)
                 + (SELECT COUNT(*) FROM images i JOIN pages p ON p.id = i.page_id
                    WHERE p.project_id IN ({marks}) AND p.deleted_at IS NULL AND i.deleted_at IS NULL)""",
        [*project_ids] * 3).fetchone()[0]


def clean_parts(raw) -> set[str]:
    """고른 내용 — 없으면 둘 다. 모르는 값 · 빈 목록은 거부"""
    if raw is None:
        return set(PARTS)
    if not isinstance(raw, list) or not raw or any(x not in PARTS for x in raw):
        raise ImportRejected("넣을 내용(페이지 · 타임라인)을 하나 이상 고르세요.")
    return set(raw)


def export_to_file(settings, conn: sqlite3.Connection, project_ids: list[int], at: datetime, by_login: str,
                   out: Path, progress: Progress, parts: dict[int, set[str]] | None = None) -> str:
    """프로젝트들을 out(zip)에 흘려 쓴다. zip 안 맨 위 폴더 이름을 돌려준다.
    conn 은 이 함수만 쓰는 연결 — 한 읽기 트랜잭션으로 모든 프로젝트를 같은 시점의 모습으로 읽는다."""
    names = [r[0] for pid in project_ids for r in conn.execute("SELECT name FROM projects WHERE id = ?", (pid,))]
    top = export_name(names, at)
    total = export_total(conn, project_ids)
    done = 0

    def tick() -> None:
        nonlocal done
        done += 1
        if done % 500 == 0:
            progress(Msg("내보내는 중"), done, total)

    login = {r[0]: r[1] for r in conn.execute("SELECT id, login_id FROM users")}
    conn.execute("BEGIN")
    try:
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for i, pid in enumerate(project_ids, 1):
                project = load_project(conn, pid, include_locked=True, viewer=None)
                sub = f"{top}/{_folder_name(i, project['name'])}"
                files: dict[str, dict] = {}
                rows: dict[str, int] = {}
                want = (parts or {}).get(pid) or set(PARTS)
                pages_on = "pages" in want
                no_pages = "" if pages_on else " AND 0"  # 고르지 않았으면 빈 파일 (가져오기의 필수 파일은 그대로 있다)

                def pages() -> Iterator[bytes]:
                    n = 0
                    for p in conn.execute(
                            f"""SELECT p.*, v.version_no AS current_version_no FROM pages p
                               JOIN page_versions v ON v.id = p.current_version_id
                               WHERE p.project_id = ? AND p.deleted_at IS NULL{no_pages} ORDER BY p.id""", (pid,)):
                        n += 1
                        tick()
                        yield _line({"id": p["id"], "parent_id": p["parent_id"], "position": p["position"],
                                     "author": login.get(p["author_id"]), "created_at": p["created_at"],
                                     "updated_at": p["updated_at"], "updated_by": login.get(p["updated_by"]),
                                     "current_version_no": p["current_version_no"], "width_mode": p["width_mode"],
                                     "source_author": p["source_author"]})
                    rows["pages"] = n

                def versions() -> Iterator[bytes]:
                    n = 0
                    for v in conn.execute(
                            f"""SELECT v.page_id, v.version_no, v.title, v.body_json, v.created_at, v.created_by, v.source_author,
                                      r.version_no AS restored_from_no
                               FROM page_versions v JOIN pages p ON p.id = v.page_id
                               LEFT JOIN page_versions r ON r.id = v.restored_from_version_id
                               WHERE p.project_id = ? AND p.deleted_at IS NULL{no_pages} ORDER BY v.page_id, v.version_no""", (pid,)):
                        n += 1
                        tick()
                        # 본문은 저장된 JSON 글자를 그대로 넣는다 (clean_body 가 만든 올바른 JSON) — 풀었다 다시 만들지 않는다
                        head = json.dumps({"page_id": v["page_id"], "version_no": v["version_no"], "title": v["title"]},
                                          ensure_ascii=False, separators=(",", ":"))[:-1]
                        tail = json.dumps({"created_at": v["created_at"], "created_by": login.get(v["created_by"]),
                                           "source_author": v["source_author"],
                                           "restored_from_version_no": v["restored_from_no"]},
                                          ensure_ascii=False, separators=(",", ":"))[1:]
                        yield (_escape_breakers(f'{head},"body":{v["body_json"]},{tail}') + "\n").encode("utf-8")
                    rows["page_versions"] = n

                images = conn.execute(
                    f"""SELECT i.* FROM images i JOIN pages p ON p.id = i.page_id
                       WHERE p.project_id = ? AND p.deleted_at IS NULL AND i.deleted_at IS NULL{no_pages} ORDER BY i.id""", (pid,)).fetchall()  # 지운 파일은 내보내지 않는다 (FR-167)
                image_paths = {im["stored_name"]: image_store.locate(settings.uploads_dir, pid, im["page_id"], im["stored_name"])
                               for im in images}
                present = [im for im in images if image_paths[im["stored_name"]] is not None]

                def image_rows() -> Iterator[bytes]:
                    for im in present:  # 파일이 없는 이미지는 본문에서도 깨져 보인다 — 넣지 않는다
                        yield _line({"page_id": im["page_id"], "file": im["stored_name"], "original_name": im["original_name"],
                                     "uploaded_at": im["uploaded_at"], "uploaded_by": login.get(im["uploaded_by"])})

                def page_editors() -> Iterator[bytes]:
                    n = 0
                    for e in conn.execute(
                            f"""SELECT e.* FROM page_editors e JOIN pages p ON p.id = e.page_id
                               WHERE p.project_id = ? AND p.deleted_at IS NULL{no_pages}""", (pid,)):
                        n += 1
                        yield _line({"page_id": e["page_id"], "user": login.get(e["user_id"]),
                                     "granted_by": login.get(e["granted_by"]), "granted_at": e["granted_at"]})
                    rows["page_editors"] = n

                def project_editors() -> Iterator[bytes]:
                    n = 0
                    for e in conn.execute(f"SELECT * FROM project_editors WHERE project_id = ?{no_pages}", (pid,)):
                        n += 1
                        yield _line({"user": login.get(e["user_id"]), "granted_by": login.get(e["granted_by"]),
                                     "granted_at": e["granted_at"]})
                    rows["project_editors"] = n

                def page_comments() -> Iterator[bytes]:
                    n = 0
                    for c in conn.execute(  # 번호 순 — 원 댓글이 항상 답글보다 먼저 나온다
                            f"""SELECT c.* FROM page_comments c JOIN pages p ON p.id = c.page_id
                               WHERE p.project_id = ? AND p.deleted_at IS NULL{no_pages} ORDER BY c.id""", (pid,)):
                        n += 1
                        yield _line({"id": c["id"], "page_id": c["page_id"], "parent_id": c["parent_id"],
                                     "author": login.get(c["author_id"]), "source_author": c["source_author"], "body": c["body"],
                                     "created_at": c["created_at"],
                                     "updated_at": c["updated_at"], "deleted_at": c["deleted_at"]})
                    rows["page_comments"] = n

                def file_chunks(path: Path) -> Iterator[bytes]:
                    data = file_store.read(path)  # 디스크에는 암호문 — 내보내기 파일에는 풀어서 넣는다 (다른 위키에서 가져올 수 있게)
                    for i in range(0, len(data), _CHUNK):
                        yield data[i:i + _CHUNK]
                    tick()

                files["pages.jsonl"] = _write_entry(z, f"{sub}/pages.jsonl", pages())
                files["page_versions.jsonl"] = _write_entry(z, f"{sub}/page_versions.jsonl", versions())
                files["images.jsonl"] = _write_entry(z, f"{sub}/images.jsonl", image_rows())
                files["page_editors.jsonl"] = _write_entry(z, f"{sub}/page_editors.jsonl", page_editors())
                files["project_editors.jsonl"] = _write_entry(z, f"{sub}/project_editors.jsonl", project_editors())
                files[COMMENTS_FILE] = _write_entry(z, f"{sub}/{COMMENTS_FILE}", page_comments())
                for im in present:
                    files[f"images/{im['stored_name']}"] = _write_entry(
                        z, f"{sub}/images/{im['stored_name']}", file_chunks(image_paths[im["stored_name"]]))
                rows["images"] = len(present)
                if "timelines" in want:
                    _export_timelines(settings, conn, z, sub, pid, login, files, rows, file_chunks)
                manifest = {"format": FORMAT, "format_version": FORMAT_VERSION, "created_at": iso(at), "parts": sorted(want),
                            "created_by": by_login, "project": {"name": project["name"], "avatar": project_avatar.as_dict(project),
                                        "labels": project_labels.get(conn, project["id"])},
                            "rows": {k: rows[k] for k in ("pages", "page_versions", "images", "page_editors", "project_editors", "page_comments",
                                                          *TIMELINE_TABLES) if k in rows},
                            "files": dict(sorted(files.items()))}
                z.writestr(f"{sub}/manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    finally:
        conn.execute("COMMIT")
    progress(Msg("내보내는 중"), total, total)
    return top


def _export_timelines(settings, conn: sqlite3.Connection, z: zipfile.ZipFile, sub: str, pid: int, login: dict,
                      files: dict, rows: dict, file_chunks) -> None:
    """스페이스 타임라인 · 일정 · 첨부 문서 (2026-12-03). 가져오는 중인 것(import_job)은 넣지 않는다"""
    live = "t.project_id = ? AND t.import_job IS NULL"

    def timelines() -> Iterator[bytes]:
        n = 0
        for t in conn.execute(f"SELECT t.* FROM timelines t WHERE {live} ORDER BY t.position, t.id", (pid,)):
            n += 1
            yield _line({"id": t["id"], "parent_id": t["parent_id"], "name": t["name"], "position": t["position"],
                         "created_by": login.get(t["created_by"]), "created_at": t["created_at"], "updated_at": t["updated_at"]})
        rows["timelines"] = n

    def items() -> Iterator[bytes]:
        n = 0
        for i in conn.execute(f"""SELECT i.* FROM timeline_items i JOIN timelines t ON t.id = i.timeline_id
                                  WHERE {live} ORDER BY i.id""", (pid,)):
            n += 1
            yield _line({"id": i["id"], "timeline_id": i["timeline_id"], "title": i["title"], "body": i["body"],
                         "start_date": i["start_date"], "end_date": i["end_date"], "status": i["status"], "position": i["position"],
                         "author": login.get(i["author_id"]), "created_at": i["created_at"], "updated_at": i["updated_at"],
                         "updated_by": login.get(i["updated_by"])})
        rows["timeline_items"] = n

    docs = conn.execute(f"""SELECT f.* FROM timeline_files f JOIN timeline_items i ON i.id = f.item_id
                            JOIN timelines t ON t.id = i.timeline_id WHERE {live} ORDER BY f.id""", (pid,)).fetchall()
    paths = {f["stored_name"]: image_store.timeline_path(settings.uploads_dir, pid, f["stored_name"]) for f in docs}
    present = [f for f in docs if paths[f["stored_name"]].is_file()]  # 파일이 없는 문서는 넣지 않는다

    def doc_rows() -> Iterator[bytes]:
        for f in present:
            yield _line({"item_id": f["item_id"], "file": f["stored_name"], "original_name": f["original_name"],
                         "uploaded_at": f["uploaded_at"], "uploaded_by": login.get(f["uploaded_by"])})

    files["timelines.jsonl"] = _write_entry(z, f"{sub}/timelines.jsonl", timelines())
    files["timeline_items.jsonl"] = _write_entry(z, f"{sub}/timeline_items.jsonl", items())
    files["timeline_files.jsonl"] = _write_entry(z, f"{sub}/timeline_files.jsonl", doc_rows())
    for f in present:
        files[f"timeline_files/{f['stored_name']}"] = _write_entry(z, f"{sub}/timeline_files/{f['stored_name']}",
                                                                   file_chunks(paths[f["stored_name"]]))
    rows["timeline_files"] = len(present)


# ======================================================================
# 가져오기 — 올라온 것 읽기
# ======================================================================

class Source:
    """고른 폴더 안의 경로로 파일을 연다 (zip 이면 디스크의 zip 에서, 폴더면 디스크에 받은 파일에서).
    읽은 양의 합이 한도를 넘으면 멈춘다 — zip 머리말의 크기는 거짓일 수 있다 (zip 폭탄)."""

    def __init__(self, names: list[str], opener: Callable[[str], IO[bytes]], budget: int = IMPORT_MAX_BYTES * 3):
        self.names = names
        self._open = opener
        self._left = budget  # 같은 파일을 여러 번(해시 · 검사 · 넣기) 읽으므로 상한의 세 배
        # 읽는 JSONL 줄 수의 합 — 짧은 줄 수백만 개로 검사 단계가 줄마다 들고 있는 값이 메모리를 채우지 못하게 (보안 점검 2차 F23).
        # 검사 · 넣기에서 같은 줄을 다시 읽으므로 상한의 세 배
        self.rows_left = IMPORT_ROWS_MAX * 3

    def open(self, name: str) -> "_Budgeted":
        return _Budgeted(self._open(name), self)

    def take(self, n: int) -> None:
        self._left -= n
        if self._left < 0:
            raise ImportRejected("푼 크기가 가져오기 상한을 넘습니다.")


class _Budgeted:
    def __init__(self, fh: IO[bytes], src: Source):
        self.fh, self.src = fh, src

    def read(self, n: int = -1) -> bytes:
        b = self.fh.read(n)
        self.src.take(len(b))
        return b

    def lines(self) -> Iterator[bytes]:
        # 한 줄 상한 — 줄바꿈 없는 큰 파일 하나가 통째로 메모리에 올라오지 않게 (json 으로 풀면 몇 배가 된다)
        while line := self.fh.readline(_LINE_MAX_BYTES + 1):
            self.src.take(len(line))
            if len(line) > _LINE_MAX_BYTES:
                raise ImportRejected("한 줄이 너무 깁니다 (내보낸 파일이 맞는지 확인하세요).")
            yield line

    def __enter__(self) -> "_Budgeted":
        return self

    def __exit__(self, *a) -> None:
        self.fh.close()


def _strip_single_top(names: list[str]) -> list[str]:
    """전체가 폴더 하나로 싸여 있으면(내보내기가 만든 zip) 그 폴더를 고른 것처럼 맨 앞 이름을 뗀다."""
    tops = {n.split("/", 1)[0] for n in names}
    if len(tops) == 1 and "manifest.json" not in names and all("/" in n for n in names):
        return [n.split("/", 1)[1] for n in names]
    return names


_ZIP_ENTRIES_MAX = 100_000


def _zip_entries_declared(path: Path) -> int:
    """zip 끝머리(EOCD · zip64)가 적은 항목 수. ZipFile 은 열 때 목록 전체를 메모리에 만들어, 상한을 보기 전에 512MB 짜리
    목록(수백만 항목)으로 서버 메모리를 다 쓰게 할 수 있었다 (6차 F38). 표준 zipfile 의 끝머리 읽기(_EndRecData)를 쓴다 —
    파이썬 2 부터 같은 이름 · 모양이다"""
    with open(path, "rb") as f:
        end = zipfile._EndRecData(f)
    if not end:
        return 0  # zip 이 아니다 — ZipFile 이 BadZipFile 로 거절한다
    return max(end[zipfile._ECD_ENTRIES_TOTAL], end[zipfile._ECD_SIZE] // 46)  # 목록 한 줄은 46바이트 이상


def zip_source(path: Path) -> Source:
    if _zip_entries_declared(path) > _ZIP_ENTRIES_MAX:
        raise ImportRejected("zip 안의 파일이 너무 많습니다.")
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise ImportRejected("zip 파일을 열 수 없습니다.") from None
    real = [i.filename for i in z.infolist() if not i.is_dir() and not _OS_JUNK.search(i.filename.replace("\\", "/"))]
    if len(real) > _ZIP_ENTRIES_MAX:
        raise ImportRejected("zip 안의 파일이 너무 많습니다.")
    names = _strip_single_top([n.replace("\\", "/") for n in real])
    by_name = dict(zip(names, real))

    def opener(name: str) -> IO[bytes]:
        try:
            return z.open(by_name[name])
        except (RuntimeError, NotImplementedError, zipfile.BadZipFile):
            raise ImportRejected("zip 안의 {name} 을(를) 풀 수 없습니다 (깨졌거나 암호가 걸렸습니다).", name=name) from None

    return Source(names, opener)


def dir_source(root: Path, budget: int = IMPORT_MAX_BYTES * 3) -> Source:
    """폴더로 올라온 것 — data_jobs 가 '고른 폴더 안의 경로' 그대로 root 아래에 받아 둔다.
    budget: 읽을 양의 상한. 서버에서 직접 넣는 cli import-space 는 폴더 크기로 정한다 (화면 업로드 상한과 무관)."""
    names = sorted(str(p.relative_to(root)).replace("\\", "/") for p in root.rglob("*") if p.is_file())
    return Source([n for n in names if not _OS_JUNK.search(n)], lambda n: open(root / n, "rb"), budget)


def split_groups(names: list[str]) -> list[str]:
    """프로젝트 폴더들 — 바로 아래 manifest.json 이면 [''], 아니면 '<하위 폴더>/manifest.json' 마다."""
    if "manifest.json" in names:
        return [""]
    groups = sorted(n.split("/")[0] for n in names if n.count("/") == 1 and n.endswith("/manifest.json"))
    if not groups:
        raise ImportRejected("manifest.json 이 없습니다. 스페이스 내보내기로 만든 폴더나 zip 을 고르세요.")
    stray = [n for n in names if n.split("/")[0] not in groups]
    if stray:
        raise ImportRejected("스페이스 폴더 밖의 파일이 있습니다: {name}", name=stray[0])
    return groups


def _path(folder: str, name: str) -> str:
    return f"{folder}/{name}" if folder else name


def _jsonl_rows(src: Source, path: str) -> Iterator[tuple[int, dict]]:
    """한 줄씩 읽는다. \\n 에서만 자른다 — splitlines() 는 U+2028 등에서도 잘라 한 행을 반쪽으로 만든다."""
    with src.open(path) as fh:
        for i, raw in enumerate(fh.lines(), 1):
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                raise ImportRejected("{path} 이 UTF-8 이 아닙니다.", path=path) from None
            if not text.strip():
                continue
            src.rows_left -= 1
            if src.rows_left < 0:
                raise ImportRejected("가져오기 파일의 줄이 너무 많습니다 ({max}줄까지).", max=IMPORT_ROWS_MAX)
            try:
                row = json.loads(text)
            except ValueError:
                raise ImportRejected("{path} {line}번째 줄을 읽을 수 없습니다.", path=path, line=i) from None
            if not isinstance(row, dict):
                raise ImportRejected("{path} {line}번째 줄 형식이 맞지 않습니다.", path=path, line=i)
            yield i, row


def _int(v, what: Msg) -> int:
    if isinstance(v, bool) or not isinstance(v, int):
        raise ImportRejected("{what} 값이 올바르지 않습니다.", what=what)
    return v


def _time_or_none(v) -> str | None:
    """파일에 적힌 시각. 이 서버가 쓰는 모양(iso)이고 지금보다 뒤가 아닐 때만 받는다 — 아니면 None (가져온 시각을 쓴다).
    파일은 고칠 수 있다: 먼 앞날을 적어 최근 목록 맨 위에 붙이거나 날짜 아닌 글자를 넣지 못하게."""
    if not isinstance(v, str):
        return None
    try:
        when = parse_iso(v)
    except ValueError:
        return None
    return v if when <= datetime.now(timezone.utc) else None


def _clean_name(name: str) -> str:
    n = " ".join(unicodedata.normalize("NFC", name or "").split())
    if not (1 <= len(n) <= PROJECT_NAME_MAX_LENGTH):
        raise ImportRejected("스페이스 이름은 1~{max}자여야 합니다.", max=PROJECT_NAME_MAX_LENGTH)
    return n


_ASCII_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)


def _db_lower(text: str) -> str:
    """SQLite lower() 와 같은 비교 — 영문 A~Z 만 내린다. str.lower() 는 Ü 도 내려, DB 에는 함께 있던 두 제목을 같다고 거부했다."""
    return text.translate(_ASCII_LOWER)


def _rewrite(node, page_map: dict[int, int], image_map: dict[str, str]):
    """본문 속 위키 링크 · 이미지 주소를 새 번호로. 파일 밖 페이지를 가리키는 링크는 그대로 둔다."""
    if isinstance(node, list):
        return [_rewrite(n, page_map, image_map) for n in node]
    if not isinstance(node, dict):
        return node
    out = dict(node)
    # 이미지 · 지도 캡처 이미지(googleMap.image) — 본문 이미지 목록(content.image_names)과 같은 범위
    key = {"image": "src", "googleMap": "image", "fileAttachment": "src"}.get(node.get("type"))
    if key and isinstance(node.get("attrs"), dict):
        m = _IMAGE_SRC.fullmatch(str(node["attrs"].get(key, "")))
        if m and m.group(1) in image_map:
            out["attrs"] = node["attrs"] | {key: f"/api/images/{image_map[m.group(1)]}"}
    if isinstance(node.get("marks"), list):
        marks = []
        for mk in node["marks"]:
            if isinstance(mk, dict) and mk.get("type") == "link" and isinstance(mk.get("attrs"), dict):
                m = _PAGE_LINK.fullmatch(str(mk["attrs"].get("href", "")))
                if m and int(m.group(1)) in page_map:
                    mk = mk | {"attrs": mk["attrs"] | {"href": f"/pages/{page_map[int(m.group(1))]}{m.group(2) or ''}"}}
            marks.append(mk)
        out["marks"] = marks
    if "content" in node:
        out["content"] = _rewrite(node["content"], page_map, image_map)
    return out


class Group:
    """프로젝트 폴더 하나를 검사한 결과 — 본문은 들고 있지 않는다 (번호 · 제목 · 관계만)."""

    def __init__(self, folder: str):
        self.folder = folder
        self.manifest: dict = {}
        self.pages: dict[int, dict] = {}
        self.order: list[int] = []
        self.versions: dict[int, dict[int, dict]] = {}
        self.titles: dict[int, str] = {}
        self.images: list[dict] = []
        self.page_editors: list[dict] = []
        self.project_editors: list[dict] = []
        self.n_versions = 0
        self.has_comments = False
        self.timelines: dict[int, dict] = {}   # 번호 → {parent, name, position, …}
        self.tl_order: list[int] = []          # 부모 먼저
        self.tl_items: dict[int, dict] = {}    # 번호 → 손질한 일정
        self.tl_files: list[dict] = []
        self.want: set[str] = set(PARTS)       # 가져올 내용 (claim_target 이 plan 에서 정한다)
        self.page_map: dict[int, int] = {}     # 파일의 페이지 번호 → 새 번호 (insert_pages)
        self.image_map: dict[str, str] = {}    # 파일의 이미지 이름 → 새 이름 (insert_pages)
        self.outside_images: set[tuple[int, str]] = set()  # (새 페이지 번호, 이 묶음 밖 이미지) — publish 가 image_refs 에 남긴다
        self.done = 0                          # 넣은 줄 수 (진행 표시)
        self.people: _People | None = None     # 파일에 적힌 아이디 (insert_pages)

    @property
    def space(self) -> str | Msg:
        """화면 단계 · 실패 사유 앞에 붙는 '[이름] ' 의 이름 — 이름도 폴더도 없으면 '스페이스' (화면 언어로)"""
        # 파일에 적힌 이름은 짧은 글자일 때만 쓴다 — 사전 등을 넘기면 문장 자리 값으로 저장됐다 (보안 점검 2차 F2)
        project = self.manifest.get("project")
        name = project.get("name") if isinstance(project, dict) else None
        if not (isinstance(name, str) and len(name) <= PROJECT_NAME_MAX_LENGTH):
            name = None
        return name or self.folder or Msg("스페이스")


IMPORT_EDITOR_ROWS_MAX = 100_000  # page_editors · project_editors 줄 수 상한 (보안 점검 F33)


def _name(v) -> str | None:
    """파일에 적힌 아이디 · 작성자 글자 — 짧은 글자만 들고 있는다. 그 밖의 값(긴 글자 · 목록 · 객체)은 버린다.
    파일은 고칠 수 있다 — 값 그대로 들고 있으면 작은 압축 파일로 큰 메모리를 쓰게 할 수 있었다 (보안 점검 F33)"""
    return v if isinstance(v, str) and len(v) <= SOURCE_AUTHOR_MAX else None


def _small_int(v) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _editor_rows(src: Source, path: str) -> list[dict]:
    """권한 줄 — 필요한 칸만, 모양이 맞는 것만, IMPORT_EDITOR_ROWS_MAX 줄까지 (F33)."""
    out: list[dict] = []
    for _, e in _jsonl_rows(src, path):
        if not isinstance(e, dict):
            continue
        if len(out) >= IMPORT_EDITOR_ROWS_MAX:
            raise ImportRejected("권한 목록이 너무 깁니다 ({max}줄까지).", max=IMPORT_EDITOR_ROWS_MAX)
        out.append({"page_id": _small_int(e.get("page_id")), "user": _name(e.get("user")),
                    "granted_by": _name(e.get("granted_by")), "granted_at": _name(e.get("granted_at"))})
    return out


def check_group(src: Source, folder: str, progress: Progress) -> Group:
    """① 파일이 manifest 와 맞는가(sha256) ② 구조 ③ 본문 · 이미지를 직접 올릴 때와 같은 규칙으로. 실패하면 ImportRejected."""
    g = Group(folder)
    with src.open(_path(folder, "manifest.json")) as fh:
        raw = fh.read(_MANIFEST_MAX + 1)
    if len(raw) > _MANIFEST_MAX:
        raise ImportRejected("manifest.json 이 너무 큽니다.")
    try:
        g.manifest = json.loads(raw)
    except ValueError:
        raise ImportRejected("manifest.json 을 읽을 수 없습니다.") from None
    m = g.manifest
    if not isinstance(m, dict) or m.get("format") != FORMAT or m.get("format_version") != FORMAT_VERSION:
        raise ImportRejected("이 위키의 스페이스 내보내기 형식이 아닙니다.")
    listed = m.get("files")
    if not isinstance(listed, dict):
        raise ImportRejected("manifest.json 에 파일 목록이 없습니다.")
    prefix = folder + "/" if folder else ""
    present = {n[len(prefix):] for n in src.names if n.startswith(prefix)} - {"manifest.json"}
    missing, unknown = sorted(set(listed) - present), sorted(present - set(listed))
    if missing or unknown:
        raise ImportRejected("파일이 manifest 와 다릅니다. 빠짐: {missing} · 모름: {unknown}", missing=str(missing[:5]), unknown=str(unknown[:5]))
    for t in TABLES:
        if f"{t}.jsonl" not in listed:
            raise ImportRejected("빠진 파일이 있습니다: {name}", name=f"{t}.jsonl")
    for n, meta in listed.items():  # 흘려 읽으며 sha256 — 깨진 파일을 거른다
        h = hashlib.sha256()
        with src.open(_path(folder, n)) as fh:
            while c := fh.read(_CHUNK):
                h.update(c)
        if not isinstance(meta, dict) or h.hexdigest() != meta.get("sha256"):
            raise ImportRejected("내용이 깨진 파일이 있습니다: {name}", name=n)

    for _, p in _jsonl_rows(src, _path(folder, "pages.jsonl")):
        pid = _int(p.get("id"), Msg("페이지 id"))
        if pid in g.pages:
            raise ImportRejected("페이지 id {pid} 가 두 번 나옵니다.", pid=pid)
        parent = p.get("parent_id")
        g.pages[pid] = {"parent": None if parent is None else _int(parent, Msg("parent_id")),
                        "position": _int(p.get("position", 0), Msg("position")), "author": _name(p.get("author")),
                        "created_at": _time_or_none(p.get("created_at")), "updated_at": _time_or_none(p.get("updated_at")),
                        "updated_by": _name(p.get("updated_by")), "current": _small_int(p.get("current_version_no")),
                        "source_author": _name(p.get("source_author")) or _name(p.get("author")),
                        # 이 값이 없는 예전 내보내기 · 모르는 값은 기본(좁게)으로 넣는다
                        "width_mode": p.get("width_mode") if p.get("width_mode") in PAGE_WIDTH_MODES else "narrow"}
    for pid, p in g.pages.items():
        if p["parent"] is not None and p["parent"] not in g.pages:
            raise ImportRejected("페이지 {pid} 의 상위 페이지가 파일에 없습니다.", pid=pid)
    state: dict[int, int] = {}
    for pid in sorted(g.pages):  # 부모 먼저 넣을 순서 · 고리 확인 (반복문 — 깊은 트리에서 재귀 한도에 걸리지 않게)
        chain: list[int] = []
        cur: int | None = pid
        while cur is not None and state.get(cur) != 2:
            if state.get(cur) == 1:
                raise ImportRejected("페이지의 상하 관계가 고리로 이어져 있습니다.")
            state[cur] = 1
            chain.append(cur)
            cur = g.pages[cur]["parent"]
        for x in reversed(chain):
            state[x] = 2
            g.order.append(x)

    g.versions = {pid: {} for pid in g.pages}
    for i, v in _jsonl_rows(src, _path(folder, "page_versions.jsonl")):
        pid, no = _int(v.get("page_id"), Msg("버전의 page_id")), _int(v.get("version_no"), Msg("version_no"))
        if pid not in g.versions:
            raise ImportRejected("버전이 없는 페이지 {pid} 를 가리킵니다.", pid=pid)
        if no in g.versions[pid]:
            raise ImportRejected("페이지 {pid} 의 버전 {no} 가 두 번 나옵니다.", pid=pid, no=no)
        try:
            clean_body(v.get("body"))  # 직접 저장할 때와 같은 검사 (넣을 때 링크를 바꾼 뒤 한 번 더 한다)
            title = clean_title(str(v.get("title", "")))
        except ApiError as e:
            raise ImportRejected("페이지 {pid} 버전 {no}: {detail}", pid=pid, no=no, detail=e.msg) from None
        rf = v.get("restored_from_version_no")
        g.versions[pid][no] = {"title": title, "restored_from": rf if isinstance(rf, int) and not isinstance(rf, bool) else None,
                               "created_at": _time_or_none(v.get("created_at")), "created_by": _name(v.get("created_by")),
                               "source_author": _name(v.get("source_author")) or _name(v.get("created_by"))}
        g.n_versions += 1
        if i % 500 == 0:
            progress(Msg("[{space}] 검사하는 중", space=g.space), i, 0)
    for pid, p in g.pages.items():
        if not g.versions[pid] or p["current"] not in g.versions[pid]:
            raise ImportRejected("페이지 {pid} 의 현재 버전이 파일에 없습니다.", pid=pid)
        for no, v in g.versions[pid].items():
            if v["restored_from"] is not None and v["restored_from"] not in g.versions[pid]:
                raise ImportRejected("페이지 {pid} 버전 {no} 의 되돌린 원본 버전이 없습니다.", pid=pid, no=no)
        g.titles[pid] = g.versions[pid][p["current"]]["title"]
    seen: set[str] = set()
    for t in g.titles.values():
        if _db_lower(t) in seen:
            raise ImportRejected("파일 안에 같은 제목 '{title}' 의 페이지가 둘 있습니다.", title=t)
        seen.add(_db_lower(t))

    names_seen: set[str] = set()
    for _, im in _jsonl_rows(src, _path(folder, "images.jsonl")):
        pid, name = _int(im.get("page_id"), Msg("이미지의 page_id")), im.get("file")
        if pid not in g.pages or not isinstance(name, str) or not _IMAGE_SRC.fullmatch(f"/api/images/{name}"):
            raise ImportRejected("이미지 목록 형식이 맞지 않습니다.")
        if name in names_seen or f"images/{name}" not in listed:
            raise ImportRejected("이미지 파일 {name} 이 없거나 두 번 나옵니다.", name=name)
        names_seen.add(name)
        with src.open(_path(folder, f"images/{name}")) as fh:
            data = fh.read(UPLOAD_MAX_BYTES + 1)
        if len(data) > UPLOAD_MAX_BYTES:
            raise ImportRejected("이미지 {name} 이 너무 큽니다.", name=name)
        try:
            # 직접 올릴 때와 같은 검사. 이미지 이름(.png 등)은 내용도 그 이미지여야 하고 — 본문이 그림으로 가리킨다 —
            # 첨부 파일 이름(.bin)만 첨부 규칙(실행 파일 거절)으로 본다
            if name.endswith(f".{ATTACHMENT_EXT}"):
                mime, ext = detect_upload(data, str(im.get("original_name") or ""))
                if ext != ATTACHMENT_EXT:
                    raise ImportRejected("이미지 목록 형식이 맞지 않습니다.")
            else:
                mime, ext = _detect(data)
        except ApiError as e:
            raise ImportRejected("이미지 {name}: {detail}", name=name, detail=e.msg) from None
        # 행 전체가 아니라 넣을 때 쓰는 칸만 들고 있는다 (F33)
        g.images.append({"page_id": pid, "file": name, "original_name": str(im.get("original_name") or "image")[-200:],
                         "uploaded_at": _name(im.get("uploaded_at")), "uploaded_by": _name(im.get("uploaded_by")),
                         "mime": mime, "ext": ext, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    stray = {n[len("images/"):] for n in listed if n.startswith("images/")} - names_seen
    if stray:
        raise ImportRejected("목록에 없는 이미지 파일이 있습니다: {names}", names=str(sorted(stray)[:5]))
    g.page_editors = _editor_rows(src, _path(folder, "page_editors.jsonl"))
    g.project_editors = _editor_rows(src, _path(folder, "project_editors.jsonl"))
    if COMMENTS_FILE in listed:
        g.has_comments = True
        _check_comments(src, folder, g)
    if "timelines.jsonl" in listed:
        _check_timelines(src, folder, g, listed)
    elif any(n.startswith("timeline_") for n in listed):
        raise ImportRejected("빠진 파일이 있습니다: {name}", name="timelines.jsonl")
    if not g.pages and not g.timelines:
        raise ImportRejected("가져올 페이지 · 타임라인이 없습니다.")
    return g


def _check_timelines(src: Source, folder: str, g: Group, listed: dict) -> None:
    """타임라인 검사 — 직접 만들 때와 같은 규칙 (이름 · 단계 · 일정 · 문서 종류). 2026-12-03"""
    for t in TIMELINE_TABLES:
        if f"{t}.jsonl" not in listed:
            raise ImportRejected("빠진 파일이 있습니다: {name}", name=f"{t}.jsonl")
    names: set[str] = set()
    for _, t in _jsonl_rows(src, _path(folder, "timelines.jsonl")):
        tid = _int(t.get("id"), Msg("타임라인 id"))
        if tid in g.timelines:
            raise ImportRejected("타임라인 id {tid} 가 두 번 나옵니다.", tid=tid)
        try:
            name = timeline_api._clean_name(str(t.get("name", "")))
        except ApiError as e:
            raise ImportRejected("타임라인 {tid}: {detail}", tid=tid, detail=e.msg) from None
        if _db_lower(name) in names:
            raise ImportRejected("파일 안에 같은 이름 '{name}' 의 타임라인이 둘 있습니다.", name=name)
        names.add(_db_lower(name))
        parent = t.get("parent_id")
        g.timelines[tid] = {"parent": None if parent is None else _int(parent, Msg("parent_id")), "name": name,
                            "position": _int(t.get("position", 0), Msg("position")), "created_by": _name(t.get("created_by")),
                            "created_at": _time_or_none(t.get("created_at")), "updated_at": _time_or_none(t.get("updated_at"))}
    if len(g.timelines) > TIMELINES_PER_SPACE:
        raise ImportRejected("타임라인은 스페이스 하나에 {max}개까지 만들 수 있습니다.", max=TIMELINES_PER_SPACE)
    depth: dict[int, int] = {}
    for tid in sorted(g.timelines, key=lambda x: (g.timelines[x]["position"], x)):  # 부모 먼저 · 고리 · 단계
        chain: list[int] = []
        cur: int | None = tid
        while cur is not None and cur not in depth:
            if cur in chain:
                raise ImportRejected("타임라인의 상하 관계가 고리로 이어져 있습니다.")
            if cur not in g.timelines:
                raise ImportRejected("타임라인 {tid} 의 상위 타임라인이 파일에 없습니다.", tid=chain[-1])
            chain.append(cur)
            cur = g.timelines[cur]["parent"]
        for x in reversed(chain):
            parent = g.timelines[x]["parent"]
            depth[x] = 1 if parent is None else depth[parent] + 1
            if depth[x] > TIMELINE_DEPTH_MAX:
                raise ImportRejected("타임라인은 {max}단계까지 내려 만들 수 있습니다.", max=TIMELINE_DEPTH_MAX)
            g.tl_order.append(x)

    per_timeline: dict[int, int] = {}
    for _, i in _jsonl_rows(src, _path(folder, "timeline_items.jsonl")):
        iid = _int(i.get("id"), Msg("일정 id"))
        tid = _int(i.get("timeline_id"), Msg("일정의 timeline_id"))
        if iid in g.tl_items:
            raise ImportRejected("일정 id {iid} 가 두 번 나옵니다.", iid=iid)
        if tid not in g.timelines:
            raise ImportRejected("일정 {iid} 이 파일에 없는 타임라인을 가리킵니다.", iid=iid)
        try:
            body = timeline_api.ItemBody.model_validate({k: i.get(k) for k in ("title", "body", "start_date", "end_date", "status")
                                                         if i.get(k) is not None})
            title, text, start, end, status = timeline_api._clean(body)
        except (ApiError, ValueError) as e:
            raise ImportRejected("일정 {iid}: {detail}", iid=iid, detail=getattr(e, "msg", Msg("입력값이 올바르지 않습니다."))) from None
        per_timeline[tid] = per_timeline.get(tid, 0) + 1
        if per_timeline[tid] > TIMELINE_ITEMS_MAX:
            raise ImportRejected("타임라인 하나에 일정은 {max}개까지 넣을 수 있습니다.", max=TIMELINE_ITEMS_MAX)
        g.tl_items[iid] = {"timeline": tid, "title": title, "body": text, "start": start, "end": end, "status": status,
                           # 순서 칸이 생기기 전(2026-12-21) 파일에는 없다 — 그때 보이던 순서(시작일 → 종료일 → 번호)로 매긴다
                           "position": _int(i["position"], Msg("position")) if i.get("position") is not None else None,
                           "author": _name(i.get("author")), "updated_by": _name(i.get("updated_by")),
                           "created_at": _time_or_none(i.get("created_at")), "updated_at": _time_or_none(i.get("updated_at"))}

    seen: set[str] = set()
    per_item: dict[int, int] = {}
    for _, f in _jsonl_rows(src, _path(folder, "timeline_files.jsonl")):
        iid, name = _int(f.get("item_id"), Msg("문서의 item_id")), f.get("file")
        original = f.get("original_name")
        if iid not in g.tl_items or not isinstance(name, str) or not _TL_FILE.fullmatch(name) or not isinstance(original, str):
            raise ImportRejected("타임라인 문서 목록 형식이 맞지 않습니다.")
        if name in seen or f"timeline_files/{name}" not in listed:
            raise ImportRejected("타임라인 문서 파일 {name} 이 없거나 두 번 나옵니다.", name=name)
        seen.add(name)
        per_item[iid] = per_item.get(iid, 0) + 1
        if per_item[iid] > TIMELINE_FILES_PER_ITEM:
            raise ImportRejected("문서는 일정 하나에 {max}개까지 올릴 수 있습니다.", max=TIMELINE_FILES_PER_ITEM)
        with src.open(_path(folder, f"timeline_files/{name}")) as fh:
            data = fh.read(UPLOAD_MAX_BYTES + 1)
        if not data or len(data) > UPLOAD_MAX_BYTES:
            raise ImportRejected("타임라인 문서 {name} 의 크기가 맞지 않습니다.", name=name)
        original = unicodedata.normalize("NFC", original.replace("\\", "/").rsplit("/", 1)[-1]).strip()[-200:]
        try:
            ext, mime = doc_types.detect(data, original)  # 직접 올릴 때와 같은 종류 · 매크로 검사
        except ApiError as e:
            raise ImportRejected("타임라인 문서 {name}: {detail}", name=original, detail=e.msg) from None
        g.tl_files.append({"item": iid, "file": name, "original": original, "ext": ext, "mime": mime, "size": len(data),
                           "sha256": hashlib.sha256(data).hexdigest(), "uploaded_at": _time_or_none(f.get("uploaded_at")),
                           "uploaded_by": _name(f.get("uploaded_by"))})  # 짧은 글자만 (2차 F23)
    stray = {n[len("timeline_files/"):] for n in listed if n.startswith("timeline_files/")} - seen
    if stray:
        raise ImportRejected("목록에 없는 타임라인 문서 파일이 있습니다: {names}", names=str(sorted(stray)[:5]))


def _check_comments(src: Source, folder: str, g: Group) -> None:
    """댓글 검사 — 직접 쓸 때와 같은 글자 규칙. 답글은 앞에 나온 같은 페이지의 최상위 댓글만 가리킨다."""
    seen: set[int] = set()
    roots: dict[int, int] = {}  # 최상위 댓글 → 페이지
    blanks: set[int] = set()    # 내용을 지우고 자리만 남은 댓글
    replied: set[int] = set()
    for _, c in _jsonl_rows(src, _path(folder, COMMENTS_FILE)):
        cid, pid = _int(c.get("id"), Msg("댓글 id")), _int(c.get("page_id"), Msg("댓글의 page_id"))
        if cid in seen:
            raise ImportRejected("댓글 id {cid} 가 두 번 나옵니다.", cid=cid)
        seen.add(cid)
        if pid not in g.pages:
            raise ImportRejected("댓글 {cid} 이 파일에 없는 페이지를 가리킵니다.", cid=cid)
        parent = c.get("parent_id")
        if parent is None:
            roots[cid] = pid
        else:
            parent = _int(parent, Msg("댓글의 parent_id"))
            if roots.get(parent) != pid:
                raise ImportRejected("답글 {cid} 의 원 댓글이 파일에 없습니다.", cid=cid)
            replied.add(parent)
        if c.get("deleted_at") is not None:
            if parent is not None or c.get("body") != "" or not isinstance(c.get("deleted_at"), str):
                raise ImportRejected("삭제된 댓글 {cid} 의 형식이 맞지 않습니다.", cid=cid)
            blanks.add(cid)
            continue
        if not isinstance(c.get("body"), str):
            raise ImportRejected("댓글 {cid} 의 내용 형식이 맞지 않습니다.", cid=cid)
        try:
            clean_comment(c["body"])
        except ApiError as e:
            raise ImportRejected("댓글 {cid}: {detail}", cid=cid, detail=e.msg) from None
    if blanks - replied:
        raise ImportRejected("답글이 없는 삭제된 댓글이 있습니다.")


# ======================================================================
# 가져오기 — 넣기 (짧은 트랜잭션으로 나눠서)
# ======================================================================

def claim_target(conn: sqlite3.Connection, g: Group, job: str, at: datetime, user, item: dict) -> int:
    """넣을 곳을 잡고 잠근다. 새 프로젝트면 숨긴 채 만든다(import_job). 있는 프로젝트면 잠근 뒤 제목을 본다."""
    mode = str(item.get("mode", ""))
    g.want = clean_parts(item.get("parts"))
    if not ((g.pages and "pages" in g.want) or (g.timelines and "timelines" in g.want)):
        raise ImportRejected("고른 내용(페이지 · 타임라인)이 파일에 없습니다.")
    with tx(conn):
        if mode == "new":
            raw = item.get("name") if isinstance(item.get("name"), str) and item["name"].strip() else None
            name = _clean_name(raw if raw is not None else str((g.manifest.get("project") or {}).get("name", "")))
            # 공개 스페이스끼리만 본다 (projects_api._ensure_name_free 와 같은 규칙) — 남의 개인 스페이스 이름까지 보면
            # 실패 여부로 숨겨진 개인 스페이스 이름이 있는지 알 수 있었다 (보안 점검 2차 F9)
            if conn.execute("SELECT 1 FROM projects WHERE lower(name) = lower(?) AND personal_of IS NULL", (name,)).fetchone():
                raise ImportRejected("'{name}' 스페이스가 이미 있습니다. 다른 이름을 정하세요.", name=name)
            color, icon = project_avatar.lenient((g.manifest.get("project") or {}).get("avatar"))
            new_id = conn.execute(
                """INSERT INTO projects (name, avatar_color, avatar_icon, created_at, created_by, updated_at, lock_job, lock_kind, import_job)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 'import', ?)""", (name, color, icon, iso(at), user.id, iso(at), job, job)).lastrowid
            project_labels.put(conn, new_id, project_labels.lenient((g.manifest.get("project") or {}).get("labels")))
            return new_id
        if mode != "existing":
            raise ImportRejected("가져오기 방법(새 스페이스 · 있는 스페이스에 추가)을 고르세요.")
        pid = item.get("project_id")
        if isinstance(pid, bool) or not isinstance(pid, int):
            raise ImportRejected("추가할 스페이스를 고르세요.")
        row = conn.execute("SELECT * FROM projects WHERE id = ? AND import_job IS NULL", (pid,)).fetchone()
        if row is None:
            raise ImportRejected("추가할 스페이스를 찾을 수 없습니다.")
        if row["lock_job"] not in (None, job):
            raise ImportRejected("추가할 스페이스가 다른 작업으로 잠겨 있습니다.")
        conn.execute("UPDATE projects SET lock_job = ?, lock_kind = 'import' WHERE id = ?", (job, pid))
        if "timelines" in g.want and g.timelines:
            tl_clash = sorted(t["name"] for t in g.timelines.values() if conn.execute(
                "SELECT 1 FROM timelines WHERE project_id = ? AND lower(name) = lower(?)", (pid, t["name"])).fetchone())
            if tl_clash:
                more = Msg(" 외") if len(tl_clash) > 10 else ""
                raise ImportRejected("이 스페이스에 같은 이름의 타임라인이 있어 넣지 않았습니다: {names}{more}",
                                     names=", ".join(f"'{t}'" for t in tl_clash[:10]), more=more)
            have = conn.execute("SELECT COUNT(*) FROM timelines WHERE project_id = ?", (pid,)).fetchone()[0]
            if have + len(g.timelines) > TIMELINES_PER_SPACE:
                raise ImportRejected("타임라인은 스페이스 하나에 {max}개까지 만들 수 있습니다.", max=TIMELINES_PER_SPACE)
        if "pages" not in g.want:
            return pid
        clash = sorted(t for t in g.titles.values() if conn.execute(
            "SELECT 1 FROM pages WHERE project_id = ? AND lower(title) = lower(?) AND deleted_at IS NULL", (pid, t)).fetchone())
        if clash:
            more = Msg(" 외") if len(clash) > 10 else ""
            raise ImportRejected("이 스페이스에 같은 제목의 페이지가 있어 넣지 않았습니다: {titles}{more}",
                                 titles=", ".join(f"'{t}'" for t in clash[:10]), more=more)
        return pid


UNMAPPED_LOGINS_MAX = 100  # 결과 · 감사 로그에 남기는 '없는 아이디' 수 (source_authors 와 같은 상한, 보안 점검 F34)


class _Capped:
    """가져온 파일에 적힌 없는 아이디 — 아이디 형식인 것만, UNMAPPED_LOGINS_MAX 개까지 모은다. 나머지는 수만 센다.
    파일은 고칠 수 있다 — 상한이 없으면 한 줄 16MB 짜리 글자 · 수만 개를 작업 결과와 지울 수 없는 감사 로그에 넣을 수 있었다 (F34)"""

    def __init__(self, pattern):
        self.pattern, self.items, self.more = pattern, set(), 0

    def add(self, login) -> None:
        if not isinstance(login, str) or login in self.items:
            return
        if len(self.items) < UNMAPPED_LOGINS_MAX and self.pattern.fullmatch(login):
            self.items.add(login)
        else:
            self.more += 1


class _People:
    """파일에 적힌 아이디를 다루는 곳 — 묶음 하나의 insert_pages · insert_group 이 함께 쓴다."""

    def __init__(self, conn: sqlite3.Connection, user):
        from .auth_api import LOGIN_ID_RE  # 함수 안 — 순환 import 를 피한다
        self.user = user
        self.logins = {r[0]: r[1] for r in conn.execute("SELECT login_id, id FROM users WHERE deleted_at IS NULL")}
        self.unmapped = _Capped(LOGIN_ID_RE)
        self.claimed: set[str] = set()

    def who(self, login) -> int:
        """가져온 기록의 주인은 언제나 가져오는 사람이다 (D-67). 파일의 아이디는 고칠 수 있어 믿지 않는다."""
        if isinstance(login, str) and login not in self.logins:
            self.unmapped.add(login)
        return self.user.id

    def source(self, login) -> str | None:
        """파일에 적힌 원본 작성자 — 표시용 글자. 권한 판단에 쓰지 않는다. 가져오는 사람 자신이면 적지 않는다."""
        if not isinstance(login, str):
            return None
        text = login.strip()
        if not text or len(text) > SOURCE_AUTHOR_MAX or any(ord(ch) < 32 or ord(ch) == 127 for ch in text) or text == self.user.login_id:
            return None
        self.claimed.add(text)
        return text


def _tick(g: Group, progress: Progress, n: int) -> None:
    g.done += n
    progress(Msg("[{space}] 넣는 중", space=g.space), g.done,
             len(g.pages) + g.n_versions + len(g.images) + len(g.tl_items) + len(g.tl_files))


def insert_pages(settings, conn: sqlite3.Connection, src: Source, g: Group, target: int, job: str, at: datetime,
                 user, written: list[Path], progress: Progress) -> Group:
    """검사를 마친 프로젝트 하나의 이미지 파일 · 페이지 행을 넣어 새 번호를 정한다. 본문은 insert_group 이 넣는다 — 모든 묶음의
    번호가 정해져야 다른 스페이스를 가리키는 링크 · 이미지도 새 번호로 바꿀 수 있다 (FR-126).
    페이지에 import_job 을 붙여 두어 실패하면 찾아 지운다."""
    if "pages" not in g.want:  # 페이지를 고르지 않았다 — 페이지 · 이미지 · 권한 · 댓글은 넣지 않는다
        g = _without_pages(g)
    g.people = people = _People(conn, user)
    who, source = people.who, people.source

    # 이미지 파일 — 페이지 번호가 아직 없어 작업 폴더에 먼저 쓴다. 행을 넣은 뒤 페이지 폴더로 옮긴다 (실패하면 discard 가 지운다)
    image_map = g.image_map
    holding = image_store.import_dir(settings.uploads_dir, target, job)
    for im in g.images:
        new = f"{secrets.token_urlsafe(24)}.{im['ext']}"
        with src.open(_path(g.folder, f"images/{im['file']}")) as fh:
            data = fh.read(UPLOAD_MAX_BYTES + 1)
        written.append(holding / new)
        image_store.write(holding / new, data)
        image_map[im["file"]] = new

    # 페이지 — 부모 먼저, 번호는 새로. 최상위는 넣을 프로젝트의 맨 아래로 (파일 안 순서 유지)
    base = conn.execute("SELECT COUNT(*) FROM pages WHERE project_id = ? AND parent_id IS NULL AND deleted_at IS NULL "
                        "AND import_job IS NULL", (target,)).fetchone()[0]
    roots = sorted((pid for pid, p in g.pages.items() if p["parent"] is None), key=lambda x: (g.pages[x]["position"], x))
    root_pos = {pid: base + i for i, pid in enumerate(roots)}
    page_map = g.page_map
    for start in range(0, len(g.order), BATCH):
        part = g.order[start:start + BATCH]
        with tx(conn):
            for pid in part:
                p = g.pages[pid]
                page_map[pid] = conn.execute(
                    """INSERT INTO pages (project_id, parent_id, position, title, author_id, created_at, updated_at,
                                          updated_by, import_job, width_mode, source_author) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (target, None if p["parent"] is None else page_map[p["parent"]],
                     root_pos[pid] if p["parent"] is None else p["position"], g.titles[pid], who(p["author"]),
                     p["created_at"] or iso(at), p["updated_at"] or iso(at), who(p["updated_by"]), job, p["width_mode"],
                     source(p["source_author"]))).lastrowid
        _tick(g, progress, len(part))
    return g


def _maps(g: Group, groups: list[Group]) -> tuple[dict[int, int], dict[str, str]]:
    """본문 주소를 바꿀 때 쓰는 (페이지, 이미지) 번호표 — 함께 가져온 다른 묶음의 것도 넣는다. 겹치면 자기 묶음이 이긴다.
    페이지 번호는 같은 내보내기(manifest 의 created_at 이 같음)에서만 서로 통한다 — 다른 서버의 묶음이면 번호가 우연히 같을 수 있다."""
    pages: dict[int, int] = {}
    images: dict[str, str] = {}
    made = g.manifest.get("created_at")
    for o in groups:
        images |= o.image_map
        if isinstance(made, str) and o.manifest.get("created_at") == made:
            pages |= o.page_map
    return pages | g.page_map, images | g.image_map


def insert_group(settings, conn: sqlite3.Connection, src: Source, g: Group, target: int, job: str, at: datetime,
                 user, written: list[Path], progress: Progress, groups: list[Group]) -> dict:
    """insert_pages 를 마친 프로젝트 하나의 나머지(버전 · 이미지 행 · 권한 · 댓글 · 타임라인)를 넣는다. groups — 함께 가져오는 묶음 전부."""
    people = g.people
    who, source, logins, unmapped = people.who, people.source, people.logins, people.unmapped
    page_map, image_map = g.page_map, g.image_map
    all_pages, all_images = _maps(g, groups)
    own_images = set(image_map.values())
    pages_on = "pages" in g.want
    is_new = conn.execute("SELECT import_job FROM projects WHERE id = ?", (target,)).fetchone()[0] == job

    def tick(n: int) -> None:
        _tick(g, progress, n)

    # 버전 — 다시 흘려 읽으며 링크 · 이미지를 새 번호로 바꾸고 직접 저장할 때와 같은 검사(clean_body) 후 넣는다
    version_ids: dict[tuple[int, int], int] = {}
    pending: list[tuple] = []

    def flush_versions() -> None:
        if not pending:
            return
        with tx(conn):
            for pid, no, title, raw, plain, created_at, created_by, claimed_by in pending:
                version_ids[(pid, no)] = conn.execute(
                    """INSERT INTO page_versions (page_id, version_no, title, body_json, body_text, created_at, created_by, source_author)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (page_map[pid], no, title, raw, plain, created_at or iso(at), who(created_by), source(claimed_by))).lastrowid
                if no == g.pages[pid]["current"]:
                    search_index.put(conn, page_map[pid], g.titles[pid], plain)
        tick(len(pending))
        pending.clear()

    for _, v in (_jsonl_rows(src, _path(g.folder, "page_versions.jsonl")) if pages_on else ()):
        pid, no = v["page_id"], v["version_no"]
        meta = g.versions[pid][no]
        try:
            cleaned, raw, plain = clean_body(_rewrite(v.get("body"), all_pages, all_images))
        except ApiError as e:
            raise ImportRejected("'{title}' 버전 {no}: {detail}", title=g.titles[pid], no=no, detail=e.msg) from None
        g.outside_images |= {(page_map[pid], name) for name in image_names(cleaned) - own_images}
        title = g.titles[pid] if no == g.pages[pid]["current"] else meta["title"]
        pending.append((pid, no, title, raw, plain, meta["created_at"], meta["created_by"], meta["source_author"]))
        if len(pending) >= BATCH:
            flush_versions()
    flush_versions()

    n_editors = 0
    with tx(conn):
        for pid, vs in g.versions.items():
            for no, meta in vs.items():
                if meta["restored_from"] is not None:
                    conn.execute("UPDATE page_versions SET restored_from_version_id = ? WHERE id = ?",
                                 (version_ids[(pid, meta["restored_from"])], version_ids[(pid, no)]))
            conn.execute("UPDATE pages SET current_version_id = ? WHERE id = ?",
                         (version_ids[(pid, g.pages[pid]["current"])], page_map[pid]))
        for im in g.images:
            conn.execute(
                """INSERT INTO images (page_id, stored_name, original_name, mime_type, size_bytes, sha256, uploaded_at, uploaded_by)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (page_map[im["page_id"]], image_map[im["file"]], str(im.get("original_name") or "image")[-200:], im["mime"],
                 im["size"], im["sha256"], _time_or_none(im.get("uploaded_at")) or iso(at), who(im.get("uploaded_by"))))
        # 권한: 이 서버에 없는 사람에게 준 것은 넣지 않는다 (가져오는 사람에게 옮기지 않는다)
        for e in g.page_editors:
            if e.get("page_id") in page_map and e.get("user") in logins:
                n_editors += conn.execute(
                    "INSERT OR IGNORE INTO page_editors (page_id, user_id, granted_by, granted_at) VALUES (?, ?, ?, ?)",
                    (page_map[e["page_id"]], logins[e["user"]], who(e.get("granted_by")),
                     _time_or_none(e.get("granted_at")) or iso(at))).rowcount
            elif isinstance(e.get("user"), str):
                unmapped.add(e["user"])
        # 스페이스 전체 편집 권한은 새로 만드는 스페이스에만 넣는다. 있는 스페이스에 추가할 때 넣으면, 파일에 아이디를
        # 적어 넣는 것만으로 그 스페이스에 원래 있던 모든 페이지의 편집 권한이 생긴다 (파일은 고칠 수 있다 — D-67)
        for e in g.project_editors if pages_on and is_new else ():
            if e.get("user") in logins:
                n_editors += conn.execute(
                    "INSERT OR IGNORE INTO project_editors (project_id, user_id, granted_by, granted_at) VALUES (?, ?, ?, ?)",
                    (target, logins[e["user"]], who(e.get("granted_by")), _time_or_none(e.get("granted_at")) or iso(at))).rowcount
            elif isinstance(e.get("user"), str):
                unmapped.add(e["user"])
    image_store.settle(conn, settings.uploads_dir, page_map.values())
    tick(len(g.images))

    # 댓글 — 파일 순서대로 (원 댓글이 먼저). 페이지처럼 없는 아이디는 가져오는 사람의 것으로 넣는다 (D-45)
    comment_map: dict[int, int] = {}
    waiting: list[dict] = []

    def flush_comments() -> None:
        if not waiting:
            return
        with tx(conn):
            for c in waiting:
                deleted = (_time_or_none(c.get("deleted_at")) or iso(at)) if c.get("deleted_at") else None
                parent = c.get("parent_id")
                comment_map[c["id"]] = conn.execute(
                    """INSERT INTO page_comments (page_id, parent_id, author_id, body, created_at, updated_at, deleted_at, source_author)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (page_map[c["page_id"]], None if parent is None else comment_map[parent], who(c.get("author")),
                     "" if deleted else clean_comment(c["body"]), _time_or_none(c.get("created_at")) or iso(at),
                     _time_or_none(c.get("updated_at")), deleted, source(c.get("source_author") or c.get("author")))).lastrowid
        waiting.clear()

    if g.has_comments and pages_on:
        for _, c in _jsonl_rows(src, _path(g.folder, COMMENTS_FILE)):
            waiting.append(c)
            if len(waiting) >= BATCH:
                flush_comments()
        flush_comments()
    tl = _insert_timelines(settings, conn, src, g, target, job, at, who, written, tick) if "timelines" in g.want else {}
    return {"project_id": target, "pages": len(page_map), "versions": len(version_ids), "images": len(image_map),
            "editors": n_editors, "comments": len(comment_map), "timelines": tl.get("timelines", 0),
            "timeline_items": tl.get("items", 0), "timeline_files": tl.get("files", 0), "unmapped_logins": sorted(unmapped.items), "unmapped_more": unmapped.more,
            "source_authors": sorted(people.claimed)[:100]}


def _without_pages(g: Group) -> Group:
    """페이지 쪽을 비운 사본 — 타임라인만 넣을 때"""
    out = Group(g.folder)
    out.__dict__.update(g.__dict__)
    out.pages, out.order, out.versions, out.titles, out.images, out.page_editors, out.n_versions = {}, [], {}, {}, [], [], 0
    return out


def _insert_timelines(settings, conn: sqlite3.Connection, src: Source, g: Group, target: int, job: str, at: datetime,
                      who, written: list[Path], tick) -> dict:
    """타임라인 → 일정 → 문서. 타임라인에 import_job 을 붙여 두어 실패하면 discard 가 찾아 지운다"""
    tl_map: dict[int, int] = {}
    base = conn.execute("SELECT COALESCE(MAX(position) + 1, 0) FROM timelines WHERE project_id = ?", (target,)).fetchone()[0]
    with tx(conn):
        for n, tid in enumerate(g.tl_order):
            t = g.timelines[tid]
            tl_map[tid] = conn.execute(
                """INSERT INTO timelines (project_id, name, position, parent_id, created_by, created_at, updated_at, import_job)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (target, t["name"], base + n, None if t["parent"] is None else tl_map[t["parent"]], who(t["created_by"]),
                 t["created_at"] or iso(at), t["updated_at"] or iso(at), job)).lastrowid
    item_map: dict[int, int] = {}
    ids = sorted(g.tl_items)
    rank = {iid: n for n, iid in enumerate(sorted(ids, key=lambda x: (
        g.tl_items[x]["position"] if g.tl_items[x]["position"] is not None else -1, g.tl_items[x]["start"], g.tl_items[x]["end"], x)))}
    for start in range(0, len(ids), BATCH):
        part = ids[start:start + BATCH]
        with tx(conn):
            for iid in part:
                i = g.tl_items[iid]
                item_map[iid] = conn.execute(
                    """INSERT INTO timeline_items (project_id, timeline_id, title, body, start_date, end_date, status, author_id,
                                                   created_at, updated_at, updated_by, position) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (target, tl_map[i["timeline"]], i["title"], i["body"], i["start"], i["end"], i["status"], who(i["author"]),
                     i["created_at"] or iso(at), i["updated_at"] or iso(at), who(i["updated_by"]), rank[iid])).lastrowid
        tick(len(part))
    for f in g.tl_files:  # 파일을 쓰고 곧바로 행을 넣는다 (고아 파일 정리는 오래된 파일만 지운다)
        new = f"{secrets.token_urlsafe(24)}.{f['ext']}"
        with src.open(_path(g.folder, f"timeline_files/{f['file']}")) as fh:
            data = fh.read(UPLOAD_MAX_BYTES + 1)
        path = image_store.timeline_path(settings.uploads_dir, target, new)
        written.append(path)
        image_store.write(path, data)
        with tx(conn):
            conn.execute(
                """INSERT INTO timeline_files (item_id, project_id, stored_name, original_name, mime_type, size_bytes, sha256,
                                               uploaded_at, uploaded_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (item_map[f["item"]], target, new, f["original"], f["mime"], f["size"], f["sha256"],
                 f["uploaded_at"] or iso(at), who(f["uploaded_by"])))
        tick(1)
    return {"timelines": len(tl_map), "items": len(item_map), "files": len(g.tl_files)}


def publish(conn: sqlite3.Connection, job: str, results: list[tuple[Group, dict, str]], at: datetime, user) -> None:
    """모두 넣었다 — 공개하고 잠금을 푼다. 부르는 쪽의 트랜잭션 안에서 (작업을 '끝' 으로 적는 것과 함께 되거나 함께 안 되게)."""
    for g, _, _ in results:
        for page_id, name in g.outside_images:
            link_images(conn, page_id, [name])
    conn.execute("UPDATE pages SET import_job = NULL WHERE import_job = ?", (job,))
    conn.execute("UPDATE timelines SET import_job = NULL WHERE import_job = ?", (job,))
    conn.execute("UPDATE projects SET import_job = NULL WHERE import_job = ?", (job,))
    conn.execute("UPDATE projects SET lock_job = NULL, lock_kind = NULL WHERE lock_job = ?", (job,))
    for g, r, mode in results:
        audit.append(conn, at=at, action="project.import", actor_user_id=user.id, actor_login_id=user.login_id,
                     target_type="project", target_id=r["project_id"],
                     detail=r | {"mode": mode, "job": job,
                                 # 파일 값은 검사한 것만 남긴다 — 지울 수 없는 감사 로그에 큰 값을 박지 못하게 (보안 점검 2차 F15)
                                 "source": {"created_at": _time_or_none(g.manifest.get("created_at")),
                                            "created_by": _name(g.manifest.get("created_by")),
                                            "project": g.space if isinstance(g.space, str) else None}},
                     client_ip=user.ip)


def discard(settings, conn: sqlite3.Connection, job: str, written: list[Path] | None = None) -> None:
    """이 작업이 넣은 것을 모두 지우고 잠금을 푼다 (실패 · 서버 재시작). 여러 번 불러도 같다."""
    ids = [r[0] for r in conn.execute("SELECT id FROM pages WHERE import_job = ?", (job,))]
    files: list[sqlite3.Row] = []
    for start in range(0, len(ids), BATCH):
        part = ids[start:start + BATCH]
        marks = ",".join("?" * len(part))
        with tx(conn):
            files += conn.execute(f"""SELECT i.stored_name, i.page_id, p.project_id FROM images i JOIN pages p ON p.id = i.page_id
                                      WHERE i.page_id IN ({marks})""", part).fetchall()
            conn.execute(f"DELETE FROM images WHERE page_id IN ({marks})", part)
            conn.execute(f"DELETE FROM page_editors WHERE page_id IN ({marks})", part)
            search_index.drop(conn, part)
            conn.execute(f"DELETE FROM page_collab WHERE page_id IN ({marks})", part)
            conn.execute(f"UPDATE pages SET current_version_id = NULL, parent_id = NULL WHERE id IN ({marks})", part)
            conn.execute(f"UPDATE page_versions SET restored_from_version_id = NULL WHERE page_id IN ({marks})", part)
            conn.execute(f"DELETE FROM page_versions WHERE page_id IN ({marks})", part)
    with tx(conn):  # 타임라인 — 문서 행 · 일정 · 타임라인 (파일은 written 으로 지운다)
        timeline_api.purge_timelines(conn, "import_job = ?", (job,))
    with tx(conn):
        conn.execute("DELETE FROM pages WHERE import_job = ?", (job,))
        conn.execute("DELETE FROM project_editors WHERE project_id IN (SELECT id FROM projects WHERE import_job = ?)", (job,))
        conn.execute("DELETE FROM projects WHERE import_job = ?", (job,))
        conn.execute("UPDATE projects SET lock_job = NULL, lock_kind = NULL WHERE lock_job = ?", (job,))
    for f in files:
        image_store.remove(settings.uploads_dir, f["project_id"], f["page_id"], f["stored_name"])
    for f in written or []:
        f.unlink(missing_ok=True)
    image_store.drop_import(settings.uploads_dir, job)
