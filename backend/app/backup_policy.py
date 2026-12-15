"""DB 백업 주기 · 보관 (D-20) — 값은 시스템 설정, 없으면 policy 의 기본값 (2026-12-04 요청자 지시).

| 키 | 값 | 기본 | 뜻 |
|---|---|---|---|
| `backup_interval_hours` | policy.BACKUP_INTERVAL_CHOICES_HOURS 중 하나 | 24 (1일) | 지난 백업에서 이만큼 지나면 다음 백업 |
| `backup_retention_days` | BACKUP_RETENTION_MIN_DAYS ~ MAX_DAYS | 15 | 자동 삭제가 켜져 있으면 이보다 오래된 백업을 지운다 |
| `backup_auto_prune` | `on` · `off` | `on` | 끄면 백업을 지우지 않는다 — 디스크가 찰 때까지 쌓인다 |
| `backup_subdir` | 상대 경로 | `""` (백업 기본 폴더 그대로) | 백업 기본 폴더(서버 설정 `WIKI_BACKUP_DIR`, 기본 `<데이터 폴더>/backups`) 아래 어디에 둘지 |

백업 경로 (2026-12-04 요청자 지시) — 화면에서는 **상대 경로만** 받는다. 기준(백업 기본 폴더)은 서버 파일에 닿는 사람만 정한다.
절대 경로를 받지 않는 까닭 (화면 · docs/design/03 §9-3 에도 같은 설명):

| 절대 경로를 받으면 | 결과 |
|---|---|
| 관리자 계정 하나만 빼앗겨도 서버의 아무 폴더에나 쓸 수 있다 | DB 전체 사본(비밀번호 해시 · 본문 · 감사 로그)을 웹으로 공개되는 폴더 · 공유 폴더 · 클라우드 동기화 폴더로 보내 유출시킬 수 있다 |
| 다른 프로그램 · 시스템 폴더를 가리킬 수 있다 | 백업이 그곳 디스크를 채워 서버 전체가 멈추거나, 자동 삭제 · 임시 폴더 정리가 남의 폴더 안에서 돈다 |
| 키 폴더와 같은 곳을 가리킬 수 있다 | 백업과 키가 한곳에 모여, 백업을 가진 사람이 암호화된 값까지 풀 수 있다 (03 §9-5) |
| 화면 · 감사 로그에 서버의 폴더 구조가 그대로 드러난다 | 공격에 쓸 정보가 늘어난다 |

그래서 이렇게 막는다 — `/` · `~` · 역슬래시로 시작하거나 `:`(드라이브 문자) · `..` · `.` 으로 시작하는 이름 · 빈 칸을 거절하고, 링크를 따라간
실제 위치가 백업 기본 폴더 밖이거나 DB · 업로드 · 로그 · 키 폴더와 겹치면 거절한다. 저장할 때 폴더를 만들고 써 보아 안 되면 거절한다.
경로를 바꾸면 예전 폴더의 백업은 옮기지 않고, 자동 삭제 · 현황에서도 빠진다 (화면이 알린다).

예전 환경변수(WIKI_BACKUP_INTERVAL_MINUTES · WIKI_BACKUP_RETENTION_DAYS)는 없앴다 — 값이 두 곳에 있으면 어느 쪽이 도는지 알 수 없다.
정기 작업(jobs.run_forever)이 돌 때마다 읽으므로 바꾸면 재기동 없이 바로 적용된다.
범위 밖의 값이 DB 에 들어 있어도(손으로 고친 경우) 기본값 · 범위 안으로 맞춘다 — 0일이 되어 모두 지워지는 일이 없게.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import timedelta
from pathlib import Path

from .policy import (
    BACKUP_INTERVAL_CHOICES_HOURS,
    BACKUP_INTERVAL_DEFAULT_HOURS,
    BACKUP_RETENTION_DEFAULT_DAYS,
    BACKUP_RETENTION_MAX_DAYS,
    BACKUP_RETENTION_MIN_DAYS,
)

INTERVAL = "backup_interval_hours"
RETENTION = "backup_retention_days"
AUTO_PRUNE = "backup_auto_prune"
SUBDIR = "backup_subdir"
SUBDIR_MAX_DEPTH = 3
_SEGMENT = re.compile(r"[0-9A-Za-z가-힣][0-9A-Za-z가-힣._-]{0,49}")  # 점 · 기호로 시작하지 않는다 — '.' · '..' · 숨김 폴더를 막는다

# 시스템 설정 표(system_api.SETTINGS)에 넣는 정의 — 키 → (기본값, 허용 값)
SETTINGS: dict[str, tuple[str, set[str]]] = {
    INTERVAL: (str(BACKUP_INTERVAL_DEFAULT_HOURS), {str(h) for h in BACKUP_INTERVAL_CHOICES_HOURS}),
    RETENTION: (str(BACKUP_RETENTION_DEFAULT_DAYS), {str(n) for n in range(BACKUP_RETENTION_MIN_DAYS, BACKUP_RETENTION_MAX_DAYS + 1)}),
    AUTO_PRUNE: ("on", {"on", "off"}),
    SUBDIR: ("", set()),  # 자유 입력 — 허용 값 목록 대신 check_subdir 로 판정한다
}
FREE_TEXT = {SUBDIR}


def _raw(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM system_settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def interval(conn: sqlite3.Connection) -> timedelta:
    v = _raw(conn, INTERVAL)
    hours = int(v) if v is not None and v.isdigit() and int(v) in BACKUP_INTERVAL_CHOICES_HOURS else BACKUP_INTERVAL_DEFAULT_HOURS
    return timedelta(hours=hours)


def retention(conn: sqlite3.Connection) -> timedelta:
    v = _raw(conn, RETENTION)
    days = int(v) if v is not None and v.isdigit() else BACKUP_RETENTION_DEFAULT_DAYS
    return timedelta(days=max(BACKUP_RETENTION_MIN_DAYS, min(BACKUP_RETENTION_MAX_DAYS, days)))


def auto_prune(conn: sqlite3.Connection) -> bool:
    return _raw(conn, AUTO_PRUNE) != "off"


class BackupDirError(ValueError):
    """백업 경로가 규칙에 맞지 않는다. args[0] = 화면에 보일 문구 (i18n_en 에 영어)."""


def _protected(settings) -> list[Path]:
    return [p.resolve() for p in (settings.db_path.parent, settings.uploads_dir, settings.logs_dir, settings.key_folder)]


def check_subdir(settings, raw: str, *, create: bool = True) -> str:
    """화면에서 받은 백업 경로를 판정하고 다듬은 값을 돌려준다. 안 되면 BackupDirError."""
    value = raw.strip().strip("/") if not raw.strip().startswith("/") else raw.strip()
    if value == "":
        return ""
    if value.startswith(("/", "~", "\\")) or "\\" in value or ":" in value:
        raise BackupDirError("백업 경로는 절대 경로로 정할 수 없습니다. 백업 기본 폴더 아래의 상대 경로(예: daily)를 넣으세요.")
    parts = value.split("/")
    if len(parts) > SUBDIR_MAX_DEPTH or not all(_SEGMENT.fullmatch(p) for p in parts):
        raise BackupDirError("백업 경로는 영문 · 숫자 · 한글과 . _ - 로 된 폴더 이름을 / 로 3단계까지 이어 씁니다. 점이나 기호로 시작할 수 없습니다.")
    base = settings.backup_dir.resolve()
    target = (base / value).resolve()  # 이미 있는 링크를 따라간 실제 위치
    if target == base or not target.is_relative_to(base):
        raise BackupDirError("백업 경로가 백업 기본 폴더 밖을 가리킵니다 (링크 포함). 다른 이름을 쓰세요.")
    for p in _protected(settings):
        if target == p or target.is_relative_to(p) or p.is_relative_to(target):
            raise BackupDirError("백업 경로가 DB · 업로드 · 로그 · 키 폴더와 겹칩니다. 다른 이름을 쓰세요.")
    if create:
        try:
            target.mkdir(parents=True, exist_ok=True)
            probe = target / ".write-test"
            probe.write_bytes(b"")
            probe.unlink()
        except OSError:
            raise BackupDirError("백업 경로에 폴더를 만들거나 파일을 쓸 수 없습니다. 서버의 폴더 권한 · 남은 공간을 확인하세요.") from None
    return value


def backup_dir(settings, conn: sqlite3.Connection) -> Path:
    """지금 백업을 두는 폴더. 저장된 값이 규칙에 맞지 않으면(DB 를 손으로 고친 경우 등) 백업 기본 폴더를 쓴다."""
    raw = _raw(conn, SUBDIR) or ""
    try:
        sub = check_subdir(settings, raw, create=False)
    except BackupDirError:
        sub = ""
    return (settings.backup_dir / sub).resolve() if sub else settings.backup_dir.resolve()
