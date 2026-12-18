"""감사 로그 — 추가만 하고, 앞 행의 해시로 사슬을 잇는다 (docs/design/03. 아키텍처.md §7).

사슬의 해시는 비밀 키를 넣은 HMAC-SHA256 이다 (§7-3). 키는 DB 밖 파일에 있으므로
DB 파일만 고칠 수 있는 사람은 사슬을 다시 계산해 넣을 수 없다.

비밀번호 · 토큰 값은 detail 에 넣지 않는다 (NFR-09 · FR-79).
반드시 쓰기 트랜잭션(db.tx) 안에서 부른다 — 마지막 해시를 읽고 넣는 사이에 끼어드는 쓰기가 없어야 한다.
"""

from __future__ import annotations

import bisect
import contextvars
import hashlib
import hmac
import json
import logging
import os
import re
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

from . import keygen, keyring_file
from .db import AFTER_TX, iso, tx

log = logging.getLogger("wiki.audit")

GENESIS = "0" * 64
_FORBIDDEN_KEYS = {"password", "new_password", "current_password", "token"}

# 결과가 '실패' 인 행위 (FR-99-2). 실패는 따로 행위 이름을 쓰므로 이름으로 가른다. 나머지는 모두 '성공'.
# 판정은 여기 한 곳 — 감사 로그 API 의 결과 칸 · 거르기와 화면의 붉은 줄이 모두 이것을 쓴다.
# 권한이 없어 거절된 요청(403)처럼 감사 로그에 남지 않는 실패는 여기에 없다.
FAILURE_ACTIONS = frozenset({
    "auth.login_fail",            # 로그인 실패
    "auth.lock",                  # 실패가 쌓여 계정이 잠김
    "auth.throttle",              # primary-owner 로그인 실패 뒤 대기
    "auth.password_change_fail",  # 현재 비밀번호 틀림
    "setup.token_fail",           # 최초 등록 토큰 틀림
    "backup.fail",
    "audit.anchor_mismatch",
    "user.password_reset_all_fail",  # 비밀번호 일괄 초기화 — 본인 재확인 비밀번호 틀림 (2026-12-09)      # 감사 로그 끝부분이 잘림 — 닻이 가리키는 행이 없거나 다르다 (보안 점검 L3)
    "system.secret_view_fail",    # 비밀값 보기 — 본인 재확인 비밀번호 틀림 (6차 F17)
    "trash.empty_fail",           # 휴지통 비우기 — 본인 재확인 비밀번호 틀림 (6차 F17)
    "ip.block",                   # IP 차단으로 접속을 막음 — 차단 목록 · 해외 · 위치 미확인 (FR-165)
    "file.delete_fail",           # 파일 삭제 — 비밀번호 틀림 (FR-167)
    "file.integrity_fail",        # 파일 내용이 올릴 때의 해시와 다름 — 다운로드를 막음 (FR-167)
    "breach_notice.block",        # 인증 없이 받는 유출 안내 조회를 너무 자주 불러 그 주소를 막음 (breach_notice_api.py)
    "breach_notice.lookup_block", # 개인별 유출 항목 조회를 너무 자주 불러 그 주소를 막음
    "breach_notice.lookup_fail",  # 개인별 유출 항목 조회 — 식별값 · 조회 코드가 맞지 않음
    "project.import_rejected",
    "db.import_rejected",         # 없앤 기능(DB 전체 가져오기, D-32 → D-41)의 옛 기록
})
# 지금 코드는 남기지 않지만 옛 기록에 있는 행위 (화면 이름 · 결과 판정을 위해 둔다)
RETIRED_ACTIONS = frozenset({"db.export", "db.import", "db.import_rejected",
                             "breach_notice.block"})  # 안내 목록은 2026-12-18 부터 막지 않는다 (6차 F35) — 예전 기록은 실패로 보인다


def outcome(action: str) -> str:
    return "failure" if action in FAILURE_ACTIONS else "success"
_FIELDS = ("at", "actor_user_id", "actor_login_id", "action", "target_type", "target_id", "detail_json", "client_ip")
# schema_008 에서 생긴 칸. 값이 있을 때만 해시 본문에 넣는다 — 그 전에 쌓인 행의 해시를 바꾸지 않기 위해
_OPTIONAL_FIELDS = ("user_agent", "ua_platform_version")  # ua_platform_version: schema_022
UA_MAX = 512
# Sec-CH-UA-Platform-Version 은 따옴표 친 버전 문자열 ("19.0.0"). 형식이 다르면 버린다 (아무 글자나 사슬에 넣지 않게)
_PLATFORM_VERSION_RE = re.compile(r'"?(\d{1,5}(?:\.\d{1,5}){0,3})"?')

# 지금 처리 중인 요청의 User-Agent. 요청마다 RequestUserAgent 가 넣는다 — 요청이 없는 곳(CLI · 백업 작업)은 None
current_user_agent: contextvars.ContextVar[str | None] = contextvars.ContextVar("audit_user_agent", default=None)
# 같은 요청의 OS 버전 Client Hint (nginx 가 Accept-CH 로 요청한다). 보내지 않는 브라우저(Firefox 등)는 None
current_platform_version: contextvars.ContextVar[str | None] = contextvars.ContextVar("audit_platform_version",
                                                                                      default=None)
_FROM_REQUEST = object()

# 해시 방식 이름 · 계산은 이 파일의 아래 표와 함수에만 둔다 (03 §4 교체 경계).
#
# 알고리즘 · 키 교체 (2026-12-09 요청자 지시). 방식을 바꾸려면 ALGS 에 더하고 ALG 를 바꾼다. 키를 바꾸려면
# rotate-audit-key 로 키 파일에 새 버전을 더한다. 다음 서버 기동 때 옛 방식 · 옛 키로 사슬 전체와 닻을 확인한 뒤,
# 모든 행을 새 방식 · 새 키로 다시 잇는다 (_rechain — 행 내용은 그대로, 해시만). 옛 키가 새어 나갔어도 옛 행까지 새 키로 지켜진다.
# audit_meta 'segments' 는 [{from, alg, key}] — 다시 이은 뒤에는 하나다. 옛 키는 그 키로 만든 백업(DB 백업 파일 · 정기 백업)을
# 되살려 검증할 때만 필요하다 — 지우려면 retire-audit-key.
# 이름 → hmac 다이제스트. 새 방식은 여기에 더한다. hmac-sha256 은 옛 사슬 · 옛 백업을 확인할 때만 쓴다
ALGS = {"hmac-sha256": hashlib.sha256, "hmac-sha384": hashlib.sha384}
ALG = "hmac-sha384"                     # 지금 방식 — CNSA 2.0 (해시는 SHA-384, 2026-12-17). 기동 때 옛 방식 사슬을 다시 잇는다
_LEGACY_ALG = "sha256"
_KEY_BYTES = keygen.KEY_BYTES
_KEYRING_NOTE = "감사 로그 HMAC 키 (03 §7-3). 옛 버전은 그 키로 만든 백업을 검증할 때 쓴다 — 지우려면 retire-audit-key. 따로 보관할 것"

_key: bytes | None = None
_keys: dict[int, bytes] = {}            # 키 버전 → 키
_segments: list[dict] = []              # 구간 [{from, alg, key}] — 마지막이 지금 구간


class AuditKeyError(RuntimeError):
    """키 파일 · 사슬 상태가 맞지 않아 기동할 수 없을 때."""


def _mac(key: bytes, prev_hash: str, body: str, alg: str) -> str:
    return hmac.new(key, (prev_hash + body).encode("utf-8"), ALGS[alg]).hexdigest()


def _legacy(prev_hash: str, body: str) -> str:
    return hashlib.sha256((prev_hash + body).encode("utf-8")).hexdigest()


def _body(fields: dict) -> str:
    return json.dumps(fields, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _fields_of(r) -> dict:
    f = {k: r[k] for k in _FIELDS}
    for k in _OPTIONAL_FIELDS:
        if r[k] is not None:
            f[k] = r[k]
    return f


def _row_hash(prev_hash: str, fields: dict) -> str:
    if _key is None or not _segments:
        raise AuditKeyError("감사 로그 키를 불러오지 않았습니다 (audit.prepare)")
    seg = _segments[-1]
    return _mac(_keys[seg["key"]], prev_hash, _body(fields), seg["alg"])


def append(
    conn: sqlite3.Connection,
    *,
    at: datetime,
    action: str,
    actor_user_id: int | None = None,
    actor_login_id: str | None = None,
    target_type: str | None = None,
    target_id: str | int | None = None,
    detail: dict | None = None,
    client_ip: str | None = None,
    user_agent: str | None | object = _FROM_REQUEST,
) -> None:
    if detail and _FORBIDDEN_KEYS & set(detail):
        raise ValueError("audit detail must not contain secrets")
    fields = {
        "at": iso(at),
        "actor_user_id": actor_user_id,
        "actor_login_id": actor_login_id,
        "action": action,
        "target_type": target_type,
        "target_id": None if target_id is None else str(target_id),
        "detail_json": json.dumps(detail, ensure_ascii=False, sort_keys=True) if detail else None,
        "client_ip": client_ip,
    }
    ua = current_user_agent.get() if user_agent is _FROM_REQUEST else user_agent
    if ua:
        fields["user_agent"] = str(ua)[:UA_MAX]
        pv = current_platform_version.get() if user_agent is _FROM_REQUEST else None
        if pv:
            fields["ua_platform_version"] = pv
    row = conn.execute("SELECT hash FROM audit_logs ORDER BY id DESC LIMIT 1").fetchone()
    prev = row["hash"] if row else GENESIS
    h = _row_hash(prev, fields)
    cur = conn.execute(
        """INSERT INTO audit_logs
           (at, actor_user_id, actor_login_id, action, target_type, target_id, detail_json, client_ip, user_agent,
            ua_platform_version, prev_hash, hash)
           VALUES (:at, :actor_user_id, :actor_login_id, :action, :target_type, :target_id, :detail_json, :client_ip,
                   :user_agent, :ua_platform_version, :prev, :hash)""",
        {"user_agent": None, "ua_platform_version": None, **fields, "prev": prev, "hash": h},
    )
    with _anchor_lock:
        _pending[id(conn)] = (cur.lastrowid, h)
    if not conn.in_transaction:  # tx 밖(자동 커밋)이면 이미 저장됐다
        _after_tx(conn, True)


def _walk(conn: sqlite3.Connection, hash_fn) -> tuple[int | None, str, int]:
    """(끊긴 첫 행 id 또는 None, 마지막 해시, 행 수)."""
    prev, n = GENESIS, 0
    for r in conn.execute("SELECT * FROM audit_logs ORDER BY id"):
        body = _body(_fields_of(r))
        if r["prev_hash"] != prev or not hmac.compare_digest(r["hash"], hash_fn(prev, body)):
            return r["id"], prev, n
        prev, n = r["hash"], n + 1
    return None, prev, n


class RequestUserAgent:
    """요청의 User-Agent 를 current_user_agent 에 넣는다 (순수 ASGI — 요청 처리 전체가 같은 값을 본다).

    동기화 서버가 부르는 /internal/ 경로는 뺀다 — 그 값은 사용자 브라우저가 아니라 동기화 서버다.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"].startswith("/internal/"):
            return await self.app(scope, receive, send)
        ua = next((v.decode("latin-1") for k, v in scope["headers"] if k == b"user-agent"), None)
        pv = next((v.decode("latin-1") for k, v in scope["headers"] if k == b"sec-ch-ua-platform-version"), None)
        m = _PLATFORM_VERSION_RE.fullmatch(pv.strip()) if pv else None
        token = current_user_agent.set(ua[:UA_MAX] if ua else None)
        token_pv = current_platform_version.set(m.group(1) if m else None)
        try:
            await self.app(scope, receive, send)
        finally:
            current_platform_version.reset(token_pv)
            current_user_agent.reset(token)


# ---------- 닻: 끝부분을 잘라낸 것 찾기 (2026-12-07 보안 점검 L3, 2026-12-08 요청자 결정) ----------
# 사슬은 중간을 고치거나 지운 것만 잡는다. 마지막 N행을 잘라내면 남은 사슬은 멀쩡하다.
# 그래서 마지막 행의 번호 · 해시(닻)를 DB 밖(키 폴더, 권한 700)에 적어 두고, 그 행이 DB 에 그대로 있는지 대조한다.
# 잡는 것: DB 파일만 고친 경우 · DB 만 옛 사본으로 바꾼 경우. 못 잡는 것: 서버 계정 권한으로 닻까지 함께 고친 경우
# (닻을 다른 장비로 보내야 막을 수 있다 — 지금은 그런 장비가 없다).
# 닻은 트랜잭션이 커밋된 뒤에만 옮긴다 (db.AFTER_TX). 닻이 이미 맞지 않으면 옮기지 않는다 — 새 행이 증거를 덮지 않게.
_anchor_lock = threading.Lock()
_pending: dict[int, tuple[int, str]] = {}  # 연결별로 이번 트랜잭션에서 마지막으로 넣은 감사 행
_skip_anchor_hook = False  # 사슬을 다시 잇는 동안 (_rechain) — 끝난 뒤 닻을 새로 맞춘다
_anchor_path: Path | None = None
_anchor_db: str | None = None  # 닻이 가리키는 DB 파일 — 다른 DB(복원 전 확인용 사본 등)에 쓴 행으로 닻을 옮기지 않게


def _db_file(conn: sqlite3.Connection) -> str:
    row = conn.execute("PRAGMA database_list").fetchone()
    return os.path.realpath(row[2]) if row and row[2] else ""


def _read_anchor() -> tuple[int, str] | None | str:
    """(번호, 해시) · 없으면 None · 읽을 수 없으면 'bad'."""
    try:
        doc = json.loads(_anchor_path.read_text())
        if isinstance(doc, dict) and isinstance(doc.get("id"), int) and isinstance(doc.get("hash"), str):
            return doc["id"], doc["hash"]
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        pass
    return "bad"


def _write_anchor(row_id: int, row_hash: str) -> None:
    tmp = _anchor_path.with_name(_anchor_path.name + f".{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", newline="\n") as f:
        json.dump({"id": row_id, "hash": row_hash}, f)
    os.replace(tmp, _anchor_path)


def anchor_state(conn: sqlite3.Connection) -> str:
    """'ok' · 'missing'(아직 적은 적 없음) · 'mismatch'(닻이 가리키는 행이 없거나 다르다 — 끝부분이 잘렸다)."""
    if _anchor_path is None:
        return "missing"
    a = _read_anchor()
    if a is None:
        return "missing"
    if a == "bad":
        return "mismatch"
    row = conn.execute("SELECT hash FROM audit_logs WHERE id = ?", (a[0],)).fetchone()
    return "ok" if row is not None and hmac.compare_digest(row["hash"], a[1]) else "mismatch"


def _after_tx(conn: sqlite3.Connection, committed: bool) -> None:
    with _anchor_lock:
        got = _pending.pop(id(conn), None)
        if not committed or got is None or _anchor_path is None or _db_file(conn) != _anchor_db or _skip_anchor_hook:
            return
        try:
            state = anchor_state(conn)
            if state == "mismatch":
                log.error("감사 로그 닻이 맞지 않아 옮기지 않았습니다 — 끝부분이 잘렸을 수 있습니다 (%s)", _anchor_path)
                return
            a = _read_anchor()
            if isinstance(a, tuple) and a[0] >= got[0]:
                return  # 다른 프로세스(CLI)가 더 뒤의 행으로 이미 옮겼다
            _write_anchor(*got)
        except OSError as e:  # 닻을 못 적어도 요청은 성공이다 (이미 커밋됨). 다음 기동 · 검증이 알려 준다
            log.error("감사 로그 닻을 적지 못했습니다 (%s): %s", _anchor_path, type(e).__name__)


AFTER_TX.append(_after_tx)


def _tail(conn: sqlite3.Connection) -> tuple[int, str] | None:
    row = conn.execute("SELECT id, hash FROM audit_logs ORDER BY id DESC LIMIT 1").fetchone()
    return (row["id"], row["hash"]) if row else None


def check_anchor(conn: sqlite3.Connection, at: datetime) -> str:
    """기동할 때 부른다 (prepare 뒤). 닻이 없으면 지금 끝 행으로 적는다.
    맞지 않으면 감사 로그에 audit.anchor_mismatch 를 남기고(지울 수 없는 증거) 닻을 지금 끝 행으로 다시 적는다 —
    다시 적지 않으면 그 뒤로 닻이 영영 옮겨지지 않는다. 로그에 찍을 한 단어를 돌려준다."""
    state = anchor_state(conn)
    if state == "ok":
        return state
    a = _read_anchor()
    last = _tail(conn)
    if last:  # 먼저 지금 끝 행으로 맞춘다 — 아래 기록이 커밋된 뒤 닻이 그 행으로 옮겨 간다
        with _anchor_lock:
            _write_anchor(*last)
    if state == "mismatch":
        log.error("감사 로그 끝부분이 잘렸습니다 — 닻 %s, DB 마지막 행 %s (%s)",
                  a[0] if isinstance(a, tuple) else "읽을 수 없음", last[0] if last else "없음", _anchor_path)
        with tx(conn):
            append(conn, at=at, action="audit.anchor_mismatch", target_type="audit", user_agent=None,
                   detail={"anchor_id": a[0] if isinstance(a, tuple) else None, "db_last_id": last[0] if last else None})
    return state


def reset_anchor(conn: sqlite3.Connection) -> None:
    """DB 를 일부러 옛 백업으로 바꾼 뒤(db_backup.import_db) 닻을 지금 끝 행으로 맞춘다. 바꾼 일은 감사 로그에 따로 남는다"""
    last = _tail(conn)
    if last and _anchor_path is not None:
        with _anchor_lock:
            _write_anchor(*last)


def _walk_segments(conn: sqlite3.Connection, segments: list[dict], keys: dict[int, bytes]) -> int | None:
    """구간마다 그 방식 · 키로 검증한다. 끊긴 첫 행 id, 온전하면 None."""
    prev = GENESIS
    starts = [s["from"] for s in segments]
    for r in conn.execute("SELECT * FROM audit_logs ORDER BY id"):
        seg = segments[max(0, bisect.bisect_right(starts, r["id"]) - 1)]
        key = keys.get(seg["key"])
        if key is None or seg["alg"] not in ALGS:
            return r["id"]
        if r["prev_hash"] != prev or not hmac.compare_digest(r["hash"], _mac(key, prev, _body(_fields_of(r)), seg["alg"])):
            return r["id"]
        prev = r["hash"]
    return None


def verify_chain(conn: sqlite3.Connection) -> int | None:
    """사슬이 끊긴 첫 행 id. 온전하면 None."""
    if _key is None or not _segments:
        raise AuditKeyError("감사 로그 키를 불러오지 않았습니다 (audit.prepare)")
    return _walk_segments(conn, _segments, _keys)


def _load_segments(conn: sqlite3.Connection) -> list[dict]:
    row = conn.execute("SELECT v FROM audit_meta WHERE k = 'segments'").fetchone()
    if row is None:  # 구간을 나누기 전 — 처음부터 하나의 구간(지금 방식 · 1번 키)
        return [{"from": 0, "alg": _stored_alg(conn), "key": 1}]
    return json.loads(row["v"])


def _rechain(conn: sqlite3.Connection, at: datetime, alg: str, key_ver: int, why: str) -> int:
    """모든 행을 새 방식 · 새 키로 다시 잇는다 (2026-12-09 요청자 지시 — 키가 새어 나갔으면 옛 행도 새 키로 지켜야 한다).
    행의 내용(누가 · 언제 · 무엇을)은 그대로이고 prev_hash · hash 만 다시 계산한다. 부르기 전에 옛 방식 · 옛 키로
    사슬 전체와 닻이 온전한지 확인한다 (prepare) — 고친 기록을 새 키로 덮어 정상처럼 만들지 않게. 다시 이은 행 수."""
    global _segments, _skip_anchor_hook
    old_segments = _segments
    last = conn.execute("SELECT id, hash FROM audit_logs ORDER BY id DESC LIMIT 1").fetchone()
    key = _keys[key_ver]
    _skip_anchor_hook = True  # 모든 해시가 바뀌므로 닻은 끝난 뒤 새 끝 행으로 맞춘다 (reset_anchor)
    try:
        with tx(conn):
            conn.execute("DROP TRIGGER audit_logs_no_update")
            prev, n = GENESIS, 0
            for r in conn.execute("SELECT * FROM audit_logs ORDER BY id").fetchall():
                h = _mac(key, prev, _body(_fields_of(r)), alg)
                conn.execute("UPDATE audit_logs SET prev_hash = ?, hash = ? WHERE id = ?", (prev, h, r["id"]))
                prev, n = h, n + 1
            # schema_001.sql 과 같은 트리거를 다시 건다
            conn.execute("""CREATE TRIGGER audit_logs_no_update BEFORE UPDATE ON audit_logs
                            BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END""")
            segs = [{"from": 0, "alg": alg, "key": key_ver}]
            conn.execute("INSERT INTO audit_meta (k, v) VALUES ('segments', ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v",
                         (json.dumps(segs),))
            conn.execute("INSERT INTO audit_meta (k, v) VALUES ('alg', ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v", (alg,))
            _segments = segs
            append(conn, at=at, action="audit.rechain", user_agent=None,
                   detail={"why": why, "rows": n, "to": {"alg": alg, "key": key_ver},
                           "from": [{"from": x["from"], "alg": x["alg"], "key": x["key"]} for x in old_segments],
                           "old_last_id": last["id"] if last else None, "old_last_hash": last["hash"] if last else None})
    except BaseException:
        _segments = old_segments
        raise
    finally:
        _skip_anchor_hook = False
    reset_anchor(conn)
    return n


def retire_key(settings, conn: sqlite3.Connection, version: int) -> None:
    """옛 감사 로그 키 버전을 지운다 (CLI retire-audit-key). 지금 사슬이 쓰는 키는 지우지 않는다."""
    path: Path = settings.audit_key_path
    try:
        keys = keyring_file.read(path, _KEY_BYTES)
    except keyring_file.KeyringError as exc:
        raise AuditKeyError(str(exc)) from None
    if version not in keys:
        raise AuditKeyError(f"감사 로그 키 파일에 버전 {version} 이 없습니다")
    used = {seg["key"] for seg in _load_segments(conn)}
    if version in used or version == max(keys):
        raise AuditKeyError(f"버전 {version} 은 지금 사슬이 쓰는 키라 지울 수 없습니다. "
                            "rotate-audit-key 후 서버를 다시 시작해 새 키로 다시 이은 뒤에 지우세요")
    keyring_file.write(path, {k: v for k, v in keys.items() if k != version}, _KEYRING_NOTE)


def rotate_key(settings) -> tuple[int, int]:
    """감사 로그 키에 새 버전을 더한다 (CLI rotate-audit-key). 다음 서버 기동 때 모든 행을 새 키로 다시 잇는다."""
    path: Path = settings.audit_key_path
    try:
        return keyring_file.add_version(path, _KEY_BYTES, bytes.fromhex(keygen.audit_hmac_key()), _KEYRING_NOTE)
    except keyring_file.KeyringError as exc:
        raise AuditKeyError(str(exc)) from None


# ---------- 키 준비 · 옛 사슬 바꾸기 ----------

def _stored_alg(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT v FROM audit_meta WHERE k = 'alg'").fetchone()
    return row["v"] if row else _LEGACY_ALG


def _write_new_key(path: Path) -> Path:
    """새 키를 임시 파일에 쓴다. 옛 사슬을 다 바꾼 뒤에 제자리로 옮긴다 (실패하면 키를 남기지 않게)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    tmp = path.with_name(path.name + ".new")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", newline="\n") as f:  # newline: 어느 OS 에서나 \n 으로 — 키 파일 바이트가 OS 마다 다르면 keys import 가 "다른 키" 로 본다
        f.write(keygen.audit_hmac_key() + "\n")
    return tmp


def _read_keys(path: Path) -> dict[int, bytes]:
    try:
        return keyring_file.read(path, _KEY_BYTES)
    except keyring_file.KeyringError:
        raise AuditKeyError(f"감사 로그 키 파일 형식이 맞지 않습니다: {path}") from None


def _read_key(path: Path) -> bytes:
    """1번 키 — 옛 사슬을 HMAC 으로 바꿀 때(_rekey) 쓴다."""
    return _read_keys(path)[min(_read_keys(path))]


def _rekey(conn: sqlite3.Connection, key: bytes, at: datetime) -> None:
    """옛 사슬(sha256)이 온전한지 확인한 뒤 모든 행을 HMAC 으로 다시 잇는다. 한 번만 한다."""
    with tx(conn):
        broken, old_last, n = _walk(conn, _legacy)
        if broken is not None:
            raise AuditKeyError(f"옛 감사 로그 사슬이 {broken} 번째 행에서 끊겨 있어 HMAC 으로 바꾸지 않습니다")
        conn.execute("DROP TRIGGER audit_logs_no_update")
        prev = GENESIS
        for r in conn.execute("SELECT * FROM audit_logs ORDER BY id").fetchall():
            h = _mac(key, prev, _body(_fields_of(r)), ALG)  # 기록하는 방식(ALG)과 같은 방식으로
            conn.execute("UPDATE audit_logs SET prev_hash = ?, hash = ? WHERE id = ?", (prev, h, r["id"]))
            prev = h
        # schema_001.sql 과 같은 트리거를 다시 건다
        conn.execute("""CREATE TRIGGER audit_logs_no_update BEFORE UPDATE ON audit_logs
                        BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END""")
        conn.execute("INSERT INTO audit_meta (k, v) VALUES ('alg', ?)", (ALG,))
        if n:
            global _key, _keys, _segments
            _key, _keys, _segments = key, {1: key}, [{"from": 0, "alg": ALG, "key": 1}]
            append(conn, at=at, action="audit.rekey",
                   detail={"from": _LEGACY_ALG, "to": ALG, "rows": n, "old_last_hash": old_last})


def prepare(settings, conn: sqlite3.Connection, at: datetime, open_segment: bool = False) -> str:
    """기동할 때 부른다. 키를 불러오고, 필요하면 처음 만들고, 옛 사슬을 바꾼다. 로그에 찍을 한 줄을 돌려준다.

    - 키 파일이 없고 사슬이 이미 HMAC 이면 멈춘다 (키를 잃었거나 지워졌다)
    - 키 파일이 이미 있는데 사슬이 옛 방식이면 멈춘다 (누가 방식 표시를 되돌렸다).
      단 감사 로그가 0건이면 들여온 키로 방식만 표시한다 (키를 먼저 들여온 새 데이터 폴더)
    - 옛 사슬이 끊겨 있으면 바꾸지 않고 멈춘다 (고친 기록을 HMAC 으로 덮어 정상처럼 만들지 않게)
    """
    global _key, _anchor_path, _anchor_db
    path: Path = settings.audit_key_path
    _anchor_path, _anchor_db = settings.audit_anchor_path, os.path.realpath(settings.db_path)
    alg = _stored_alg(conn)
    created = not path.exists()
    if created:
        if alg != _LEGACY_ALG:  # 이미 HMAC 사슬(어느 방식이든)인데 키가 없다
            raise AuditKeyError(f"감사 로그 키 파일이 없습니다: {path}. 보관해 둔 키를 되살리세요 (docs/design/08. 실행.md §6-4)")
        tmp = _write_new_key(path)
        try:
            key = _read_key(tmp)
            _rekey(conn, key, at)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        os.replace(tmp, path)
    else:
        key = _read_key(path)
        if alg == _LEGACY_ALG:
            # 키만 먼저 들여온 새 데이터 폴더 (keys.sh import 뒤 첫 기동): 감사 로그가 0건이면 바꿀 사슬이 없으니
            # 들여온 키를 그대로 쓰고 방식만 표시한다. 표시가 있어도 0건 사슬은 "ok" 이므로 새로 열리는 구멍은 없다
            if conn.execute("SELECT 1 FROM audit_logs LIMIT 1").fetchone() is None:
                with tx(conn):
                    conn.execute("INSERT INTO audit_meta (k, v) VALUES ('alg', ?)", (ALG,))
            else:
                raise AuditKeyError("키 파일은 있는데 감사 로그가 옛 해시 방식으로 표시돼 있습니다. 변조를 확인하세요")
    global _keys, _segments
    _keys = _read_keys(path)
    _key = key
    _segments = _load_segments(conn)
    lost = sorted({seg["key"] for seg in _segments} - set(_keys))
    if lost:  # 옛 구간을 검증할 키가 없다 — 키를 지웠거나 다른 키 파일이다
        raise AuditKeyError(f"감사 로그 키 파일에 버전 {lost} 이 없습니다: {path}. 보관해 둔 키 백업을 되살리세요 (scripts/keys.sh import)")
    unknown = sorted({seg["alg"] for seg in _segments} - set(ALGS))
    if unknown:
        raise AuditKeyError(f"이 서버가 모르는 감사 로그 방식입니다: {unknown}")
    broken = verify_chain(conn)
    if broken is not None:
        log.error("감사 로그 사슬이 %s 번째 행에서 끊겨 있습니다 — 변조 또는 다른 키", broken)
    # 방식이 바뀌었거나(ALG) 키에 새 버전이 더해졌으면(rotate-audit-key) 새 구간을 연다.
    # 사슬이 끊겨 있으면 열지 않는다 — 끊긴 사슬 뒤에 새 구간을 이어 정상처럼 보이게 하지 않는다
    cur, newest = _segments[-1], max(_keys)
    switched = ""
    # 방식(ALG)이 바뀌었거나 키에 새 버전이 더해졌으면(rotate-audit-key) 모든 행을 새 방식 · 새 키로 다시 잇는다.
    # 서버 기동(main.py, open_segment=True) 때만 한다 — CLI 가 하면 떠 있는 서버는 옛 키로 계속 이어 써서 사슬이 끊긴다.
    # 옛 방식 · 옛 키로 사슬 전체가 온전하고 닻도 맞을 때만 한다 — 고친 기록 · 잘린 끝부분을 새 키로 덮어 정상처럼 만들지 않게
    if open_segment and (cur["alg"] != ALG or cur["key"] != newest):
        if broken is not None or anchor_state(conn) == "mismatch":
            log.error("감사 로그가 온전하지 않아 새 키 · 새 방식으로 다시 잇지 않았습니다 — 먼저 원인을 확인하세요")
        else:
            why = "alg" if cur["alg"] != ALG else "key"
            n = _rechain(conn, at, ALG, newest, why)
            switched = f" · 다시 이음 {n}행 ({cur['alg']}/k{cur['key']} → {ALG}/k{newest})"
    seg = _segments[-1]
    return (f"{seg['alg']} · key v{seg['key']} {path}{' (새로 만듦)' if created else ''} · 구간 {len(_segments)}개"
            f" · chain {'BROKEN at ' + str(broken) if broken else 'ok'}{switched}")
