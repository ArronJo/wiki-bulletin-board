"""삭제 · 휴지통 · 복구 · 비우기 (FR-41~46, docs/design/04. 데이터 모델.md §4-3 ~ 4-7).

모든 함수는 쓰기 트랜잭션(db.tx) 안에서 부른다. 비우기만 파일 삭제를 위해 스스로 트랜잭션을 연다.
"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime
from pathlib import Path

from .db import iso, tx
from .errors import ApiError
from .access import editable_ids
from . import image_store, locks, search_index
from .pages_api import _height, ancestors, live_children, renumber
from .policy import PAGE_DEPTH_MAX
from .sessions import CurrentUser


def _author_deleted(conn: sqlite3.Connection, user_id: int) -> bool:
    return conn.execute("SELECT deleted_at FROM users WHERE id = ?", (user_id,)).fetchone()[0] is not None


def _subtree(conn: sqlite3.Connection, root_id: int) -> list[sqlite3.Row]:
    """root 를 포함한 살아 있는 하위 전체 (위에서 아래 순서)."""
    return conn.execute(
        """WITH RECURSIVE sub(id, depth) AS (
             SELECT ?, 0
             UNION ALL
             SELECT p.id, sub.depth + 1 FROM pages p JOIN sub ON p.parent_id = sub.id WHERE p.deleted_at IS NULL
           )
           SELECT p.*, sub.depth FROM pages p JOIN sub ON sub.id = p.id ORDER BY sub.depth, p.parent_id, p.position""",
        (root_id,),
    ).fetchall()


def plan(conn: sqlite3.Connection, root: sqlite3.Row, mode: str, user_id: int, is_admin: bool,
         actor: CurrentUser | None = None) -> dict:
    """무엇이 휴지통으로 가고 무엇이 올라가는지 (FR-42 · 42-1 ~ 42-3).
    관리자가 아니면 하위 중 '삭제할 수 있는 글'만 지운다 — actor 가 있으면 편집 권한(상속 포함)으로, 없으면 user_id 의 글로 판단."""
    sub = _subtree(conn, root["id"])
    by_id = {r["id"]: r for r in sub}
    if mode == "keep":
        trashed = {root["id"]}
    elif is_admin:
        trashed = set(by_id)
    elif actor is not None:
        owner = conn.execute("SELECT personal_of FROM projects WHERE id = ?", (root["project_id"],)).fetchone()[0]
        rows = [dict(r) | {"author_deleted": _author_deleted(conn, r["author_id"]), "personal_of": owner} for r in sub]
        trashed = {root["id"]} | editable_ids(conn, actor, rows)
    else:
        trashed = {root["id"]} | {r["id"] for r in sub if r["author_id"] == user_id}

    lifted = []  # (page, new_parent_id)
    for r in sub:
        if r["id"] in trashed or r["parent_id"] not in trashed:
            continue
        p = r["parent_id"]
        while p in trashed:  # 삭제되지 않은 가장 가까운 상위
            p = by_id[p]["parent_id"] if p in by_id else None
        lifted.append((r, p))
    return {"trashed": [by_id[i] for i in by_id if i in trashed], "lifted": lifted}


def trash(conn: sqlite3.Connection, root: sqlite3.Row, mode: str, user_id: int, is_admin: bool,
          at: datetime, deleted_by: int | None = None, actor: CurrentUser | None = None) -> dict:
    """user_id 는 '누구의 글을 지우는가' 판단 기준, deleted_by 는 기록할 삭제자 (없으면 user_id)."""
    locks.ensure_project_open(conn, root["project_id"])  # 사용자 삭제로 글을 치울 때도 잠긴 프로젝트는 건드리지 않는다
    p = plan(conn, root, mode, user_id, is_admin, actor)
    deleted_by = user_id if deleted_by is None else deleted_by
    batch = uuid.uuid4().hex
    root_parent, root_pos, project = root["parent_id"], root["position"], root["project_id"]

    # 휴지통 한 줄 = 맨 위 페이지 하나 (2026-12-04 요청자 지시). 남의 글이 올라가 끊긴 아래 페이지는 따로 맨 위가 되므로
    # 그 페이지부터 새 묶음('<묶음>-<번호>')을 준다 — 휴지통에서 따로 보이고 따로 되살리거나 지운다 (schema_046 과 같은 규칙)
    parent_of = {r["id"]: r["parent_id"] for r in p["trashed"]}
    root_of: dict[int, int] = {}

    def top(i: int) -> int:
        seen = []
        while parent_of.get(i) in parent_of and i not in root_of:
            seen.append(i)
            i = parent_of[i]
        r = root_of.get(i, i)
        for j in seen + [i]:
            root_of[j] = r
        return r

    for r in p["trashed"]:
        t = top(r["id"])
        conn.execute(
            """UPDATE pages SET deleted_at = ?, deleted_by = ?, delete_batch_id = ?,
                               trashed_parent_id = parent_id, trashed_position = position WHERE id = ?""",
            (iso(at), deleted_by, batch if t == root["id"] else f"{batch}-{t}", r["id"]),
        )
        search_index.drop(conn, [r["id"]])

    # 올라가는 글: 새 부모가 지운 페이지의 부모면 그 자리에, 아니면 끝에 붙인다
    groups: dict[int | None, list[int]] = {}
    for r, new_parent in p["lifted"]:
        groups.setdefault(new_parent, []).append(r["id"])
    for new_parent, ids in groups.items():
        siblings = [i for i in live_children(conn, new_parent, project) if i not in ids]
        if new_parent == root_parent:
            at_pos = min(root_pos, len(siblings))
            siblings[at_pos:at_pos] = ids
        else:
            siblings.extend(ids)
        for i in ids:
            conn.execute("UPDATE pages SET parent_id = ? WHERE id = ?", (new_parent, i))
        renumber(conn, new_parent, siblings)
    if root_parent not in groups:
        renumber(conn, root_parent, live_children(conn, root_parent, project))

    return {
        "batch": batch,
        "trashed": [r["id"] for r in p["trashed"]],
        "lifted": [{"id": r["id"], "new_parent_id": np} for r, np in p["lifted"]],
    }


def restore(conn: sqlite3.Connection, batch: str) -> list[int]:
    rows = conn.execute("SELECT * FROM pages WHERE delete_batch_id = ? AND deleted_at IS NOT NULL ORDER BY id",
                        (batch,)).fetchall()
    ids = {r["id"] for r in rows}
    # 돌아갈 프로젝트 — 지울 때의 부모가 살아 있으면 그 부모의 프로젝트(그 사이 옮겨졌을 수 있다), 아니면 자기 프로젝트
    by_id = {r["id"]: r for r in rows}

    def live_parent(r) -> int | None:
        """지울 때의 부모가 살아 있으면 그 부모의 프로젝트. 없으면 None.
        그 사이 부모가 누군가의 개인 스페이스로 옮겨졌으면 따라가지 않는다 (None) — 따라가면 남의 개인 스페이스에
        글이 들어가 지운 사람 자신도 못 보게 되고, 그 스페이스 주인이 남의 글을 갖게 된다 (FR-145)"""
        parent = r["trashed_parent_id"]
        if parent is None:
            return None
        row = conn.execute(
            """SELECT p.project_id, pr.personal_of FROM pages p JOIN projects pr ON pr.id = p.project_id
               WHERE p.id = ? AND p.deleted_at IS NULL""", (parent,)).fetchone()
        if row is None or (row["project_id"] != r["project_id"] and row["personal_of"] is not None):
            return None
        return row["project_id"]

    def home(r) -> int:
        seen = set()
        while r["trashed_parent_id"] in by_id and r["id"] not in seen:
            seen.add(r["id"])
            r = by_id[r["trashed_parent_id"]]
        there = live_parent(r)
        return there if there is not None else r["project_id"]

    target = {r["id"]: home(r) for r in rows}
    for pid in set(target.values()):
        locks.ensure_project_open(conn, pid)  # 잠긴 프로젝트로는 복구하지 않는다
    # 지운 뒤 같은 프로젝트에 같은 제목의 페이지가 새로 생겼으면 복구하지 않는다 (FR-04-1 · D-38). 일부만 돌려놓지 않는다
    taken = [r["title"] for r in rows if conn.execute(
        "SELECT 1 FROM pages WHERE project_id = ? AND lower(title) = lower(?) AND deleted_at IS NULL",
        (target[r["id"]], r["title"])).fetchone()]
    if taken:
        raise ApiError(409, "DUPLICATE_TITLE",
                       "같은 제목의 페이지가 이미 있어 복구할 수 없습니다: {titles}. 그 페이지의 제목을 바꾼 뒤 다시 복구하세요.",
                       {"titles": taken}, params={"titles": ", ".join(f"'{t}'" for t in taken)})
    for r in rows:
        conn.execute(
            "UPDATE pages SET deleted_at = NULL, deleted_by = NULL, delete_batch_id = NULL, project_id = ? WHERE id = ?",
            (target[r["id"]], r["id"]),
        )
    for r in rows:
        if r["trashed_parent_id"] in ids:
            continue  # 함께 돌아온 부모 아래 그대로
        parent = r["trashed_parent_id"]
        # 그 사이 부모가 깊은 곳으로 옮겨져 단계 상한을 넘으면, 부모가 없어진 때처럼 맨 위로 되살린다
        alive = live_parent(r) is not None and len(ancestors(conn, parent)) + _height(conn, r["id"]) <= PAGE_DEPTH_MAX
        new_parent = parent if alive else None
        siblings = [i for i in live_children(conn, new_parent, target[r["id"]]) if i != r["id"]]
        pos = min(r["trashed_position"] or 0, len(siblings)) if alive else len(siblings)
        siblings.insert(pos, r["id"])
        conn.execute("UPDATE pages SET parent_id = ? WHERE id = ?", (new_parent, r["id"]))
        renumber(conn, new_parent, siblings)
    for r in rows:
        v = conn.execute("SELECT title, body_text FROM page_versions WHERE id = ?", (r["current_version_id"],)).fetchone()
        search_index.put(conn, r["id"], v["title"], v["body_text"])
    return sorted(ids)


def purge_expired(conn: sqlite3.Connection, uploads_dir: Path, cutoff: datetime, at: datetime) -> list[dict]:
    """cutoff 이전에 휴지통에 들어간 페이지를 실제로 지운다 (FR-45 · 46).

    DB 행을 먼저 한 트랜잭션으로 지우고 커밋한 뒤 파일을 지운다. 파일 삭제가 실패해도 다음 회차에
    고아 파일 정리(orphan_files)가 다시 지운다 — 몇 번을 돌려도 결과가 같다.
    """
    with tx(conn):
        rows = conn.execute(
            "SELECT id, title, deleted_at, deleted_by, delete_batch_id FROM pages "
            "WHERE deleted_at IS NOT NULL AND deleted_at <= ? ORDER BY id",
            (iso(cutoff),),
        ).fetchall()
        if not rows:
            return []
        purged, files = purge_rows(conn, rows, at)
    remove_files(uploads_dir, files)
    return purged


def batch_rows(conn: sqlite3.Connection, batch: str) -> list[sqlite3.Row]:
    """휴지통 한 줄(묶음)의 페이지 행 — 완전 삭제(trash_api.purge_batch)가 purge_rows 에 넘긴다."""
    return conn.execute("SELECT id, title, deleted_at, deleted_by, delete_batch_id FROM pages "
                        "WHERE delete_batch_id = ? AND deleted_at IS NOT NULL ORDER BY id", (batch,)).fetchall()


def _hand_over_images(conn: sqlite3.Connection, part: list[int], purging: set[int]) -> None:
    """지울 페이지(part)의 파일을 남는 페이지가 쓰고 있으면 그 페이지의 것으로 바꾼다 — 그러면 아래에서 지워지지 않는다.
    디스크의 파일은 다음에 열 때(image_store.locate) 제자리로 옮겨진다. 개인 스페이스의 파일은 같은 스페이스 안에서만 넘긴다 (FR-145).
    shortcut: 공개 페이지는 없고 여러 사람의 개인 스페이스만 쓰면 한 사람에게만 넘어간다, 실제로 생기면 파일을 사람마다 복사한다"""
    done: set[int] = set()
    for r in conn.execute(
            f"""SELECT r.image_id, r.page_id FROM image_refs r JOIN images i ON i.id = r.image_id
                JOIN pages o ON o.id = i.page_id JOIN projects op ON op.id = o.project_id
                JOIN pages q ON q.id = r.page_id JOIN projects qp ON qp.id = q.project_id
                WHERE i.page_id IN ({",".join("?" * len(part))}) AND i.deleted_at IS NULL
                  AND (op.personal_of IS NULL OR op.personal_of = qp.personal_of)
                ORDER BY qp.personal_of IS NOT NULL, q.deleted_at IS NOT NULL, q.id""", part).fetchall():
        if r["image_id"] not in done and r["page_id"] not in purging:
            conn.execute("UPDATE images SET page_id = ? WHERE id = ?", (r["page_id"], r["image_id"]))
            conn.execute("DELETE FROM image_refs WHERE image_id = ? AND page_id = ?", (r["image_id"], r["page_id"]))
            done.add(r["image_id"])


def purge_rows(conn: sqlite3.Connection, rows: list[sqlite3.Row], at: datetime, reason: str | None = None) -> tuple[list[dict], list[sqlite3.Row]]:
    """휴지통 페이지 행들을 실제로 지운다 — 호출자의 트랜잭션 안에서. 이미지 파일 목록을 돌려준다 (커밋한 뒤 remove_files).
    정기 비우기(purge_expired)와 스페이스 지우기(projects_api.delete_project)가 같이 쓴다. 페이지마다 감사 로그 trash.purge."""
    from . import audit  # 순환 import 방지

    ids = [r["id"] for r in rows]
    purged: list[dict] = []
    files: list[sqlite3.Row] = []
    purging = set(ids)
    personal: set[int] = set()  # 개인 스페이스의 페이지 — 감사 로그(관리자가 본다)에 제목을 남기지 않는다 (FR-145)
    for start in range(0, len(ids), 500):  # SQLite 변수 수 상한을 넘지 않게 나눈다
        part = ids[start:start + 500]
        marks = ",".join("?" * len(part))
        personal.update(r[0] for r in conn.execute(
            f"""SELECT p.id FROM pages p JOIN projects pr ON pr.id = p.project_id
                WHERE pr.personal_of IS NOT NULL AND p.id IN ({marks})""", part))
        _hand_over_images(conn, part, purging)
        files += conn.execute(f"""SELECT i.stored_name, i.page_id, p.project_id FROM images i JOIN pages p ON p.id = i.page_id
                                  WHERE i.page_id IN ({marks})""", part).fetchall()
        conn.execute(f"DELETE FROM images WHERE page_id IN ({marks})", part)
        # 다른 페이지가 이 페이지들을 부모 · 복구 자리로 가리키면 끊는다
        conn.execute(f"UPDATE pages SET trashed_parent_id = NULL WHERE trashed_parent_id IN ({marks})", part)
        conn.execute(f"UPDATE pages SET parent_id = NULL WHERE parent_id IN ({marks})", part)  # 지울 페이지 자신의 연결도 함께 끊긴다
        conn.execute(f"UPDATE pages SET current_version_id = NULL, parent_id = NULL WHERE id IN ({marks})", part)
    for start in range(0, len(ids), 500):
        part = ids[start:start + 500]
        marks = ",".join("?" * len(part))
        conn.execute(f"DELETE FROM page_versions WHERE page_id IN ({marks})", part)
        conn.execute(f"DELETE FROM pages WHERE id IN ({marks})", part)
    for r in rows:
        item = {"page_id": r["id"], **({"personal": True} if r["id"] in personal else {"title": r["title"]}),
                "deleted_at": r["deleted_at"],
                "deleted_by": r["deleted_by"], "batch": r["delete_batch_id"], **({"reason": reason} if reason else {})}
        audit.append(conn, at=at, action="trash.purge", target_type="page", target_id=r["id"], detail=item)
        purged.append(item)
    return purged, files


def remove_files(uploads_dir: Path, files: list[sqlite3.Row]) -> None:
    for f in files:
        image_store.remove(uploads_dir, f["project_id"], f["page_id"], f["stored_name"])


def orphan_files(conn: sqlite3.Connection, uploads_dir: Path, older_than: datetime) -> list[str]:
    """DB 에 없는 업로드 파일을 지운다 (비우기 중 파일 삭제가 실패했던 경우).

    업로드는 파일을 먼저 쓰고 DB 에 넣으므로, 막 올라온 파일을 지우지 않게 older_than 보다 오래된 것만.
    """
    known = {r[0] for r in conn.execute("SELECT stored_name FROM images UNION ALL SELECT stored_name FROM timeline_files")}
    limit = older_than.timestamp()
    removed = []
    for f in list(uploads_dir.rglob("*")):
        if f.is_file() and f.name not in known and f.stat().st_mtime < limit:
            f.unlink(missing_ok=True)
            image_store.prune(uploads_dir, f.parent)
            removed.append(f.name)
    return removed
