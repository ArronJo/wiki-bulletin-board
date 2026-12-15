"""IP 위치 파일 → DB (FR-159-1 · 159-3). 화면 'IP 위치 데이터' 의 업로드(관리자)가 부른다 (ip_location_api.py). 서버의 찾기는 ip_geo.py.

파일: DB-IP IP to City Lite CSV (CC BY 4.0 — 화면에 'IP Geolocation by DB-IP' 링크. https://db-ip.com/db/download/ip-to-city-lite)
  한 줄: 시작 IP, 끝 IP, 대륙, 나라 코드, 주/도, 도시[, 위도, 경도]. .csv 또는 .csv.gz. 줄 순서는 상관없다
방식 (mode):
  replace — 지금 데이터를 버리고 이 파일로. 파일이 덮지 않는 주소는 '위치 미지정'(ZZ)
  merge   — 파일의 구간만 그 장소로 바꾸고, 파일에 없는 주소는 지금 장소 그대로
결과 표는 시작 주소만 둔다('시작 <= 주소 인 가장 큰 시작' 으로 찾는다). 그래서 두 방식 모두 주소 공간 전체를 빈틈없이 덮는
구간 목록을 새로 만든다 — 지금 구간과 파일 구간을 처음부터 끝까지 한 번 훑으며 경계를 정확히 자른다 (_sweep).
옛 구간 경계를 그대로 남기면 새 구간을 잘라 먹어 일부 주소가 옛 장소로 나오므로 덮어쓰기 방식(upsert)을 쓰지 않는다.
넣는 법:
  ① 파일 → 임시 표(ip_stage_*, 시작 주소 순). 형식 · 겹침을 검사한다. 하나라도 틀리면 아무것도 바꾸지 않는다
  ② 지금 표 + 임시 표 → 새 표(ip_*_new). 짧은 트랜잭션으로 나눠 쓴다 — 그동안 서버의 찾기 · 저장이 막히지 않는다
  ③ 한 트랜잭션으로 바꿔치기 → VACUUM 으로 옛 표 자리를 돌려준다 (그동안 다른 쓰기가 잠깐 기다린다)
좌표 · 대륙은 저장하지 않는다 (화면이 쓰지 않는다).
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import ipaddress
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterator

from .db import connect, iso, tx
from .i18n import Msg, MsgError
from .policy import IP_LOCATION_UPLOAD_MAX_BYTES

_UNPACKED_MAX = IP_LOCATION_UPLOAD_MAX_BYTES * 2  # .gz 를 푼 크기 상한 — 압축하지 않은 원본 상한의 2배까지
_LINE_MAX = 64 * 1024                             # CSV 한 줄 (원본은 한 줄이 200자를 넘지 않는다)

PROVIDER = "DB-IP IP to City Lite"
MODES = ("replace", "merge")
BATCH = 20_000
_COUNTRY = re.compile(r"^[A-Z]{2}$")
_TEXT_MAX = 200
_TOP = {4: 2**32 - 1, 6: 2**128 - 1}
_UNKNOWN = ("ZZ", "", "")  # 덮이지 않은 주소 — 찾으면 '위치 미확인'
_WORK = ("ip_stage_v4", "ip_stage_v6", "ip_places_new", "ip_v4_new", "ip_v6_new")

Progress = Callable[[str, int, int], None]  # (단계, 한 것, 전체 — 모르면 0)


class LoadRejected(MsgError, ValueError):
    """넣지 않은 이유 (사람에게 그대로 보여 준다). 원문 + 자리 값 — 화면 언어로 바꾼다 (i18n.MsgError)."""


class _Capped(io.RawIOBase):
    """푼 바이트 수를 센다 — 작은 .gz 가 수십 GB 로 풀리는 파일(압축 폭탄)을 끝까지 읽지 않게."""

    def __init__(self, inner, limit: int) -> None:
        self._inner, self._left = inner, limit

    def readable(self) -> bool:
        return True

    def readinto(self, b) -> int:
        data = self._inner.read(len(b))
        self._left -= len(data)
        if self._left < 0:
            raise LoadRejected("압축을 푼 크기가 너무 큽니다.")
        b[:len(data)] = data
        return len(data)

    def close(self) -> None:
        self._inner.close()
        super().close()


def _open(path: Path) -> io.TextIOBase:
    raw = open(path, "rb")
    head = raw.read(2)
    raw.seek(0)
    stream = io.BufferedReader(_Capped(gzip.open(raw), _UNPACKED_MAX)) if head == b"\x1f\x8b" else raw
    return io.TextIOWrapper(stream, encoding="utf-8", newline="")


def _lines(f: io.TextIOBase) -> Iterator[str]:
    """한 줄씩 — 줄바꿈 없는 큰 파일이 한 줄로 통째 메모리에 올라오지 않게 길이를 정해 읽는다."""
    while line := f.readline(_LINE_MAX + 1):
        if len(line) > _LINE_MAX:
            raise LoadRejected("한 줄이 너무 깁니다 (DB-IP City Lite CSV 가 맞는지 확인하세요).")
        yield line


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while c := f.read(1024 * 1024):
            h.update(c)
    return h.hexdigest()


def _text(v: str, line: int, what: Msg) -> str:
    v = v.strip()
    if len(v) > _TEXT_MAX or any(ord(c) < 32 for c in v):
        raise LoadRejected("{line}번째 줄의 {what} 값이 올바르지 않습니다.", line=line, what=what)
    return v


def discard(conn: sqlite3.Connection) -> None:
    """작업용 표를 지운다 (실패 · 서버 재시작 — data_jobs.recover). 여러 번 불러도 같다."""
    with tx(conn):
        for t in _WORK:
            conn.execute(f"DROP TABLE IF EXISTS {t}")


def _key(version: int, n: int):
    return n if version == 4 else n.to_bytes(16, "big")


def _num(version: int, v) -> int:
    return v if version == 4 else int.from_bytes(v, "big")


def _sweep(old: Iterator[tuple[int, int]], new: Iterator[tuple[int, int, int]], top: int, unknown: int) -> Iterator[tuple[int, int]]:
    """주소 0 ~ top 전체를 한 번 훑는다. 파일 구간(new: 시작 · 끝 · 장소, 시작 순 · 겹침 없음)이 덮는 곳은 그 장소,
    나머지는 지금 장소(old: 시작 · 장소, 시작 순 — 다음 시작 전까지가 그 구간). 바로 앞과 장소가 같으면 합친다."""
    def segments() -> Iterator[tuple[int, int, int]]:
        prev: tuple[int, int] | None = None
        for s, p in old:
            if prev is None and s > 0:
                yield (0, s - 1, unknown)
            if prev is not None:
                yield (prev[0], s - 1, prev[1])
            prev = (s, p)
        yield (prev[0], top, prev[1]) if prev is not None else (0, top, unknown)

    olds = segments()
    o = next(olds)
    n = next(new, None)
    pos, last = 0, None
    while pos <= top:
        while o[1] < pos:
            o = next(olds)
        while n is not None and n[1] < pos:
            n = next(new, None)
        if n is not None and n[0] <= pos:
            place, pos_next = n[2], n[1] + 1
        else:
            end = o[1] if n is None or n[0] > o[1] else n[0] - 1
            place, pos_next = o[2], end + 1
        if place != last:
            yield pos, place
            last = place
        pos = pos_next


def load(conn: sqlite3.Connection, path: Path, at: datetime, by: str | None, mode: str = "replace",
         progress: Progress | None = None, file_name: str | None = None) -> dict:
    """path 를 mode 로 넣는다. 결과 요약을 돌려준다. 실패하면 LoadRejected (지금 데이터는 그대로)."""
    if mode not in MODES:
        raise LoadRejected("방식은 replace(초기화 후 새로 넣기) · merge(합치기) 중 하나입니다.")
    tick = progress or (lambda *_: None)
    name = file_name or path.name
    discard(conn)
    with tx(conn):
        conn.execute("CREATE TABLE ip_stage_v4 (a INTEGER PRIMARY KEY, b INTEGER NOT NULL, pid INTEGER NOT NULL)")
        conn.execute("CREATE TABLE ip_stage_v6 (a BLOB PRIMARY KEY, b BLOB NOT NULL, pid INTEGER NOT NULL) WITHOUT ROWID")
        conn.execute("CREATE TABLE ip_places_new (id INTEGER PRIMARY KEY, country TEXT NOT NULL, region TEXT NOT NULL DEFAULT '', city TEXT NOT NULL DEFAULT '')")
        conn.execute("CREATE TABLE ip_v4_new (start INTEGER PRIMARY KEY, place_id INTEGER NOT NULL)")
        conn.execute("CREATE TABLE ip_v6_new (start BLOB PRIMARY KEY, place_id INTEGER NOT NULL) WITHOUT ROWID")
    reader = connect(Path(conn.execute("PRAGMA database_list").fetchone()[2]))  # 읽기용 연결 — 쓰는 연결과 커서를 섞지 않는다
    try:
        # 장소 번호 — 합치기면 지금 장소를 같은 번호로 이어 쓴다 (지금 표의 장소 번호가 그대로 맞는다)
        places: dict[tuple[str, str, str], int] = {}
        if mode == "merge":
            for r in reader.execute("SELECT id, country, region, city FROM ip_places"):
                places[(r[1], r[2], r[3])] = r[0]
        next_id = max(places.values(), default=0) + 1

        def place(key: tuple[str, str, str]) -> int:
            nonlocal next_id
            pid = places.get(key)
            if pid is None:
                pid = places[key] = next_id
                next_id += 1
            return pid

        unknown = place(_UNKNOWN)

        # ① 파일 → 임시 표
        stage: dict[int, list] = {4: [], 6: []}
        n = 0

        def flush_stage() -> None:
            try:
                with tx(conn):
                    if stage[4]:
                        conn.executemany("INSERT INTO ip_stage_v4 (a, b, pid) VALUES (?, ?, ?)", stage[4])
                    if stage[6]:
                        conn.executemany("INSERT INTO ip_stage_v6 (a, b, pid) VALUES (?, ?, ?)", stage[6])
            except sqlite3.IntegrityError:
                raise LoadRejected("같은 시작 주소의 구간이 두 번 나옵니다 (구간이 겹칩니다).") from None
            stage[4].clear()
            stage[6].clear()

        try:
            with _open(path) as f:
                for line, row in enumerate(csv.reader(_lines(f)), 1):
                    if not row or (len(row) == 1 and not row[0].strip()):
                        continue
                    if len(row) < 6:
                        raise LoadRejected("{line}번째 줄의 칸 수가 모자랍니다 (DB-IP City Lite CSV 가 맞는지 확인하세요).", line=line)
                    try:
                        a, b = ipaddress.ip_address(row[0].strip()), ipaddress.ip_address(row[1].strip())
                    except ValueError:
                        raise LoadRejected("{line}번째 줄의 IP 주소를 읽을 수 없습니다.", line=line) from None
                    if a.version != b.version or int(a) > int(b):
                        raise LoadRejected("{line}번째 줄의 구간이 올바르지 않습니다.", line=line)
                    country = row[3].strip().upper()
                    if not _COUNTRY.fullmatch(country):
                        raise LoadRejected("{line}번째 줄의 나라 코드가 올바르지 않습니다.", line=line)
                    pid = place((country, _text(row[4], line, Msg("주/도")), _text(row[5], line, Msg("도시"))))
                    stage[a.version].append((_key(a.version, int(a)), _key(b.version, int(b)), pid))
                    n += 1
                    if len(stage[4]) + len(stage[6]) >= BATCH:
                        flush_stage()
                        tick(Msg("파일 읽는 중"), n, 0)
        except (OSError, EOFError, UnicodeDecodeError, csv.Error) as e:
            raise LoadRejected("파일을 읽을 수 없습니다 ({error}). .csv 또는 .csv.gz 원본인지 확인하세요.", error=type(e).__name__) from None
        flush_stage()
        if n == 0:
            raise LoadRejected("구간이 하나도 없습니다. 파일이 비었거나 다른 형식입니다.")

        # 겹침 검사 — 시작 주소 순으로 보며 앞 구간의 끝보다 뒤에서 시작하는가
        for v in (4, 6):
            prev_end = -1
            for a, b, _ in reader.execute(f"SELECT a, b, pid FROM ip_stage_v{v} ORDER BY a"):
                if _num(v, a) <= prev_end:
                    shown = ipaddress.ip_address(_num(v, a)) if v == 4 else ipaddress.IPv6Address(_num(v, a))
                    raise LoadRejected("구간이 겹칩니다: {start} 에서 시작하는 구간이 앞 구간 안에 있습니다.", start=str(shown))
                prev_end = _num(v, b)

        # ② 지금 표 + 임시 표 → 새 표
        total_out = 0
        for v in (4, 6):
            old: Iterator[tuple[int, int]] = iter(()) if mode == "replace" else (
                (_num(v, s), p) for s, p in reader.execute(f"SELECT start, place_id FROM ip_v{v} ORDER BY start"))
            new = ((_num(v, a), _num(v, b), p) for a, b, p in reader.execute(f"SELECT a, b, pid FROM ip_stage_v{v} ORDER BY a"))
            out: list[tuple] = []
            for s, p in _sweep(old, new, _TOP[v], unknown):
                out.append((_key(v, s), p))
                if len(out) >= BATCH:
                    with tx(conn):
                        conn.executemany(f"INSERT INTO ip_v{v}_new (start, place_id) VALUES (?, ?)", out)
                    total_out += len(out)
                    out.clear()
                    tick(Msg("합치는 중"), total_out, 0)
            if out:
                with tx(conn):
                    conn.executemany(f"INSERT INTO ip_v{v}_new (start, place_id) VALUES (?, ?)", out)
                total_out += len(out)
        with tx(conn):
            conn.executemany("INSERT INTO ip_places_new (id, country, region, city) VALUES (?, ?, ?, ?)",
                             [(pid, *k) for k, pid in places.items()])
    except BaseException:
        reader.close()
        discard(conn)
        raise
    reader.close()

    # ③ 바꿔치기
    tick(Msg("바꾸는 중"), total_out, total_out)
    digest = _sha256(path)
    with tx(conn):
        for t in ("ip_places", "ip_v4", "ip_v6"):
            conn.execute(f"DROP TABLE {t}")
            conn.execute(f"ALTER TABLE {t}_new RENAME TO {t}")
        for t in ("ip_stage_v4", "ip_stage_v6"):
            conn.execute(f"DROP TABLE {t}")
        conn.execute("DELETE FROM ip_location_source")
        conn.execute("""INSERT INTO ip_location_source (id, provider, file_name, sha256, ranges, places, loaded_at, loaded_by)
                        VALUES (1, ?, ?, ?, ?, ?, ?, ?)""", (PROVIDER, name, digest, total_out, len(places), iso(at), by))
    # 옛 표 자리를 돌려준다 — 그대로 두면 파일이 판마다 두 배 크기로 남고 정기 백업도 그 크기로 복사한다 (2026-11 판 실측 1.3초)
    conn.execute("VACUUM")
    return {"provider": PROVIDER, "mode": mode, "file": name, "sha256": digest, "file_ranges": n,
            "ranges": total_out, "places": len(places)}
