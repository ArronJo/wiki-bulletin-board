"""운영 명령의 구현 (FR-85). 사람은 직접 부르지 않고 scripts/ 의 스크립트로 실행한다 — 이 모듈은 그 스크립트가 불러 쓴다.

    scripts/wiki-admin.sh  backup · reset-password · pepper-status · rotate-pepper · retire-pepper · import-space
    scripts/keys.sh        keys-export · keys-import   (Windows: keys.bat)
    scripts/db-backup.sh   db-export · db-import       (Windows: db-backup.bat)
    scripts/legalize-kr.sh import-space · backup

명령별 설명: scripts/docs/00. 목차.md

- reset-password 는 사람이 비밀번호를 입력받지 않는다. 화면의 초기화와 같이 난수 임시 비밀번호를 발급한다 (FR-64)
  - 임시 비밀번호는 이 터미널에 한 번만 찍는다. 로그 · 감사 로그에는 남기지 않는다
  - 발급부터 TEMP_PASSWORD_TTL 이 지나면 로그인할 수 없다. 첫 로그인에서 반드시 바꾼다
- 잠금을 풀고, 그 사용자의 세션을 모두 끊고, 감사 로그를 남긴다
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import socket
import sys
import unicodedata
from pathlib import Path
from typing import Callable

from . import audit, keygen, keyring_file, passwords, secret_store, sessions
from .config import load_settings
from .db import connect, iso, migrate, tx
from .deps import utc_now
from .passwords import PepperKeyError, hasher


def ip_block_off(out=None) -> int:
    """IP 차단 끄기 (FR-165) — 화면에 들어올 수 없게 됐을 때 서버에서 직접. 떠 있는 서버는 IP_BLOCK_STATE_SECONDS 안에 따른다.
    끄면 차단 목록 · 해외 차단 모두 멈춘다 (목록과 해외 차단 설정은 그대로 남는다)."""
    out = out or sys.stdout
    settings = load_settings()
    migrate(settings.db_path)
    conn = connect(settings.db_path)
    try:
        audit.prepare(settings, conn, utc_now())
        at = utc_now()
        with tx(conn):
            row = conn.execute("SELECT value FROM system_settings WHERE key = 'ip_block'").fetchone()
            if not row or row["value"] != "on":
                print("IP 차단은 이미 꺼져 있습니다.", file=out)
                return 0
            conn.execute("UPDATE system_settings SET value = 'off', updated_at = ?, updated_by = NULL WHERE key = 'ip_block'", (iso(at),))
            audit.append(conn, at=at, action="system.setting", target_type="setting", target_id="ip_block",
                         detail={"key": "ip_block", "from": "on", "to": "off", "via": "cli", "os_user": os.environ.get("USER")})
        print("IP 차단을 껐습니다. 떠 있는 서버는 10초 안에 따릅니다 (policy.py IP_BLOCK_STATE_SECONDS).", file=out)
        return 0
    finally:
        conn.close()


def reset_password(login_id: str, out=None) -> int:
    out = out or sys.stdout
    from .users_api import apply_temp_password, issue_temp_password
    settings = load_settings()
    migrate(settings.db_path)
    conn = connect(settings.db_path)
    try:
        audit.prepare(settings, conn, utc_now())  # 감사 로그 키 (03 §7-3)
        passwords.prepare(settings, conn)  # 페퍼 키 (FR-135) — 서버와 같은 방식으로 해시한다
        row = conn.execute(
            "SELECT id, login_id FROM users WHERE login_id = ? AND deleted_at IS NULL",
            (login_id.strip().lower(),),
        ).fetchone()
        if row is None:
            print(f"사용자를 찾을 수 없습니다: {login_id}", file=sys.stderr)
            return 2
        at = utc_now()
        issued = issue_temp_password(at)  # 트랜잭션 밖 (느린 연산)
        with tx(conn):
            temp, expires = apply_temp_password(conn, row["id"], at, issued)  # 화면 초기화와 같은 규칙 (users_api)
            audit.append(conn, at=at, action="auth.password_reset_cli", target_type="user", target_id=row["id"],
                         detail={"os_user": os.environ.get("USER"), "temp_password_expires_at": expires})
        print(f"임시 비밀번호를 발급하고 잠금을 풀었습니다: {row['login_id']}", file=out)
        print(f"  임시 비밀번호: {temp}", file=out)
        print(f"  만료: {expires} (UTC). 지나면 다시 발급해야 합니다", file=out)
        print("  이 값은 다시 볼 수 없습니다. 첫 로그인에서 반드시 바꿔야 합니다.", file=out)
        return 0
    finally:
        conn.close()


def csv_text(v: str) -> str:
    """CSV 칸이 스프레드시트에서 수식이 되지 않게 — 화면의 frontend/src/lib/csv.ts csvCell 과 같은 규칙"""
    from .passwords import CSV_FORMULA_LEAD
    return f"'{v}" if v and v[0] in CSV_FORMULA_LEAD else v


def reset_all_passwords(out_file: Path | None = None, confirm: Callable[[str], str] | None = None, out=None) -> int:
    """비밀번호 일괄 초기화 — 비상용 (2026-12-09 요청자 지시). 화면에 들어갈 수 없을 때. 삭제되지 않은 모든 계정
    (primary-owner 포함)에 임시 비밀번호를 발급하고 모두 로그아웃시킨다. 임시 비밀번호는 화면(표준 출력)에 한 번,
    --out 을 주면 그 CSV 에도 쓴다 (권한 600 — 전달이 끝나면 지운다)."""
    import csv
    out = out or sys.stdout
    confirm = confirm or input
    from .users_api import apply_temp_password, issue_temp_password
    settings = load_settings()
    migrate(settings.db_path)
    if out_file is not None and out_file.exists():
        print(f"이미 있는 파일입니다: {out_file}", file=sys.stderr)
        print(f"대안: 다른 이름을 주거나 지운 뒤 다시 실행하세요 — rm '{out_file}'", file=sys.stderr)
        return 2
    conn = connect(settings.db_path)
    try:
        audit.prepare(settings, conn, utc_now())
        passwords.prepare(settings, conn)
        rows = conn.execute("SELECT id, login_id, display_name, role FROM users WHERE deleted_at IS NULL ORDER BY login_id").fetchall()
        print(f"모든 계정 {len(rows)}개의 비밀번호를 임시 비밀번호로 바꾸고 모두 로그아웃시킵니다. 되돌릴 수 없습니다.", file=out)
        if confirm("계속하려면 reset-all 을 입력하세요: ").strip() != "reset-all":
            print("취소했습니다.", file=out)
            return 1
        at = utc_now()
        ready = [(r, issue_temp_password(at)) for r in rows]  # 트랜잭션 밖 (느린 연산) — 떠 있는 서버의 쓰기를 막지 않는다
        issued = []
        with tx(conn):
            for r, made in ready:
                temp, expires = apply_temp_password(conn, r["id"], at, made)
                audit.append(conn, at=at, action="auth.password_reset_cli", target_type="user", target_id=r["id"],
                             detail={"os_user": os.environ.get("USER"), "temp_password_expires_at": expires, "bulk": True})
                issued.append((r["login_id"], r["display_name"], r["role"], temp))
            audit.append(conn, at=at, action="user.password_reset_all", target_type="user",
                         detail={"count": len(issued), "os_user": os.environ.get("USER"), "cli": True})
        if out_file is not None:
            fd = os.open(out_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", newline="", encoding="utf-8-sig") as f:  # utf-8-sig: 엑셀이 한글 이름을 바로 읽게
                w = csv.writer(f)
                w.writerow(["login_id", "display_name", "role", "temp_password", "expires_utc"])
                # 이름이 = + - @ 로 시작하면 엑셀이 수식으로 실행한다 — 앞에 ' 를 붙여 글자로 둔다 (보안 점검 2차 F11)
                w.writerows([csv_text(v) for v in (*row, expires)] for row in issued)
        print(f"임시 비밀번호를 발급했습니다: {len(issued)}명 · 만료 {expires} (UTC)", file=out)
        for login_id, name, _role, temp in issued:
            print(f"  {_tty(login_id):<24} {temp}   {_tty(name)}", file=out)
        if out_file is not None:
            print(f"CSV: {out_file} (권한 600). 전달이 끝나면 지우세요 — rm '{out_file}'", file=out)
        print("이 값은 다시 볼 수 없습니다. 각자 첫 로그인에서 반드시 바꿔야 합니다.", file=out)
        return 0
    finally:
        conn.close()


def _tty(v: object) -> str:
    """터미널에 찍을 사용자 값 — 제어 문자(ESC 등)를 ? 로 바꾼다. 이름에 넣은 터미널 제어 코드가 운영자 터미널에서
    실행되지 않게 (보안 점검 5차 F15)"""
    return "".join("?" if unicodedata.category(c) in ("Cc", "Cf") else c for c in str(v))


def key_command(cmd: str, version: int | None, out=None) -> int:
    """감사 로그 키 · 비밀값 키 교체 (2026-12-09 요청자 지시). 키 파일에 새 버전을 더하고, 실제로 옮기는 일은
    서버를 다시 시작할 때 한다 — 떠 있는 서버는 키를 기동 때 한 번 읽으므로, 여기서 옮기면 서버와 어긋난다."""
    out = out or sys.stdout
    settings = load_settings()
    try:
        if cmd == "rotate-audit-key":
            old, new = audit.rotate_key(settings)
            print(f"감사 로그 키 v{new} 을 만들었습니다 (이전 v{old}): {settings.audit_key_path}", file=out)
            print(f"서버를 다시 시작하면 모든 감사 로그를 새 키로 다시 잇습니다: {_restart_cmd()}", file=out)
            print(f"기동 로그의 'audit = … key v{new} … 다시 이음' 을 확인한 뒤, 옛 키는 retire-audit-key {old} 로 지울 수 있습니다", file=out)
            print("  (지우면 그 키로 만든 옛 백업을 되살렸을 때 감사 로그 사슬을 검증할 수 없습니다)", file=out)
            print(f"키 백업을 다시 만드세요: {_keys_export_cmd()}", file=out)
            _audit_quietly(settings, "audit.key_rotate", {"from": old, "to": new})
            return 0
        if cmd == "rotate-secret-key":
            old, new = secret_store.rotate_key(settings)
            print(f"비밀값 키 v{new} 을 만들었습니다 (이전 v{old}): {settings.secret_key_path}", file=out)
            print(f"서버를 다시 시작하면 비밀값 · 업로드 파일을 새 키로 다시 암호화합니다: {_restart_cmd()}", file=out)
            print(f"옮긴 뒤 secret-key-status 로 v{old} 사용이 0 인지 보고 retire-secret-key {old} 로 지웁니다", file=out)
            print(f"키 백업을 다시 만드세요: {_keys_export_cmd()}", file=out)
            _audit_quietly(settings, "system.secret_key_rotate", {"from": old, "to": new})
            return 0
        conn = connect(settings.db_path)
        try:
            if cmd == "retire-audit-key":
                audit.retire_key(settings, conn, version)
                print(f"감사 로그 키 v{version} 을 지웠습니다. 키 백업을 다시 만드세요: {_keys_export_cmd()}", file=out)
                conn.close()
                _audit_quietly(settings, "audit.key_retire", {"version": version})
                return 0
            if cmd == "secret-key-status":
                use = secret_store.key_usage(settings, conn)
                ring = keyring_file.read(settings.secret_key_path, keygen.KEY_BYTES)
                print(f"키 파일   {settings.secret_key_path}", file=out)
                print(f"지금 버전 v{max(ring)} · 키가 있는 버전 {', '.join(f'v{v}' for v in sorted(ring))}", file=out)
                for v in sorted(use):
                    u = use[v]
                    note = "" if v in ring else " (키 파일에 없음 — 열 수 없다)"
                    print(f"  v{v}  비밀값 {u['secrets']}건 · 업로드 파일 {u['files']}개 · 유출 안내 조회 {u['lookup']}건{note}", file=out)
                return 0
            secret_store.retire_key(settings, conn, version)
            print(f"비밀값 키 v{version} 을 지웠습니다. 키 백업을 다시 만드세요: {_keys_export_cmd()}", file=out)
        finally:
            conn.close()
        _audit_quietly(settings, "system.secret_key_retire", {"version": version})
        return 0
    except (audit.AuditKeyError, secret_store.SecretStoreError, keyring_file.KeyringError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


def main(argv: list[str] | None = None) -> int:
    # 이 도구가 만드는 파일(백업 · DB · 키)은 이 계정만 읽게 한다 — 부른 셸의 umask(보통 022)를 따르지 않는다 (보안 점검 F39)
    os.umask(0o077)
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("reset-password", help="임시 비밀번호 발급 + 잠금 해제")
    p.add_argument("login_id")
    sub.add_parser("backup", help="지금 바로 백업")
    p = sub.add_parser("reset-all-passwords", help="모든 계정 비밀번호 일괄 초기화 (비상 — 유출 대응)")
    p.add_argument("--out", help="임시 비밀번호 목록 CSV (권한 600, 새 파일만)")
    sub.add_parser("pepper-status", help="페퍼 키 버전과 버전별 사용자 수")
    sub.add_parser("rotate-pepper", help="페퍼 키 새 버전 만들기")
    sub.add_parser("rotate-audit-key", help="감사 로그 키 새 버전 만들기 (다음 기동 때 모든 행을 새 키로 다시 잇는다)")
    p = sub.add_parser("retire-audit-key", help="지금 사슬이 쓰지 않는 옛 감사 로그 키 지우기")
    p.add_argument("version", type=int)
    sub.add_parser("secret-key-status", help="비밀값 키 버전과 버전별 사용 수")
    sub.add_parser("rotate-secret-key", help="비밀값 키 새 버전 만들기 (다음 기동 때 비밀값 · 업로드 파일을 새 키로)")
    p = sub.add_parser("retire-secret-key", help="아무것도 안 쓰는 옛 비밀값 키 지우기")
    p.add_argument("version", type=int)
    p = sub.add_parser("retire-pepper", help="아무도 안 쓰는 옛 페퍼 키 지우기")
    p.add_argument("version", type=int)
    p = sub.add_parser("keys-export", help="키를 암호 건 백업 파일로")
    p.add_argument("file")
    p = sub.add_parser("keys-import", help="키 백업 파일에서 키 들여오기")
    p.add_argument("file")
    p.add_argument("--overwrite", action="store_true", help="이미 있는 다른 키를 바꾼다 (옛 키는 .bak-시각 으로 남긴다)")
    p = sub.add_parser("db-export", help="DB · 이미지를 암호 건 백업 파일로")
    p.add_argument("file")
    p = sub.add_parser("db-import", help="DB 백업 파일로 되살리기 (서버를 멈춘 뒤)")
    p.add_argument("file")
    sub.add_parser("ip-block-off", help="IP 차단 끄기 (비상 — 화면에 들어올 수 없을 때)")
    p = sub.add_parser("import-space", help="서버에 있는 스페이스 내보내기 형식 폴더를 새 스페이스로 넣기")
    p.add_argument("folder")
    p.add_argument("--name", required=True, help="새 스페이스 이름")
    p.add_argument("--as", dest="as_login", help="넣는 사람 아이디 (기본: 최고 관리자)")
    p.add_argument("--check", action="store_true", help="넣지 않고 이름 · 넣는 사람만 확인")
    args = parser.parse_args(argv)
    if args.cmd == "import-space":
        return import_space(Path(args.folder), args.name, args.as_login, args.check)
    if args.cmd in ("pepper-status", "rotate-pepper", "retire-pepper"):
        try:
            return pepper_command(args.cmd, getattr(args, "version", None))
        except PepperKeyError as exc:
            print(str(exc), file=sys.stderr)
            return 2
    if args.cmd in ("rotate-audit-key", "retire-audit-key", "secret-key-status", "rotate-secret-key", "retire-secret-key"):
        return key_command(args.cmd, getattr(args, "version", None))
    if args.cmd == "reset-password":
        return reset_password(args.login_id)
    if args.cmd == "reset-all-passwords":
        return reset_all_passwords(Path(args.out) if args.out else None)
    if args.cmd == "ip-block-off":
        return ip_block_off()
    if args.cmd == "backup":
        return backup_now()
    if args.cmd == "keys-export":
        return keys_export(Path(args.file))
    if args.cmd == "keys-import":
        return keys_import(Path(args.file), args.overwrite)
    if args.cmd == "db-export":
        return db_export(Path(args.file))
    if args.cmd == "db-import":
        return db_import(Path(args.file))
    return 1


def _audit_quietly(settings, action: str, detail: dict) -> str:
    """DB 가 있으면 감사 로그에 남긴다. 키 · DB 가 아직 안 맞으면(새 PC 에 키만 먼저 들여올 때) 남기지 못한 사유를 돌려준다."""
    if not settings.db_path.exists():
        return "DB 가 아직 없어 감사 로그에 남기지 않았습니다."
    conn = connect(settings.db_path)
    try:
        audit.prepare(settings, conn, utc_now())
        with tx(conn):
            audit.append(conn, at=utc_now(), action=action, detail={**detail, "os_user": os.environ.get("USER")})
        return ""
    except Exception as exc:  # noqa: BLE001 — 키는 이미 처리했다. 남기지 못한 것만 알린다
        return f"감사 로그에 남기지 못했습니다: {exc}"
    finally:
        conn.close()


def _key_paths(settings) -> dict[str, Path]:
    return {"audit-hmac.key": settings.audit_key_path, "password-pepper.keys": settings.pepper_key_path,
            "secret-store.key": settings.secret_key_path}


def keys_export(target: Path, read_secret: Callable[[str], str] | None = None) -> int:
    from . import key_backup
    from .passwords import check_password_rule
    if read_secret is None and _needs_terminal():  # 없으면 Windows 에서 입력이 NUL · 파이프일 때 끝없이 기다렸다 (2026-12-19 실측)
        return 2
    read_secret = read_secret or getpass.getpass
    settings = load_settings()
    target = target.expanduser().resolve()
    for root, what in ((settings.source_root, "소스"), (settings.data_dir, "데이터")):
        if target.is_relative_to(root):
            print(f"백업 파일을 {what} 폴더 안에 만들 수 없습니다: {target}\n"
                  "USB 같은 다른 곳을 고르세요 (폴더를 통째로 옮길 때 함께 나가지 않게).", file=sys.stderr)
            return 2
    if target.exists():
        print(f"이미 있는 파일입니다: {target}", file=sys.stderr)
        return 2
    keys = {}
    for name, path in _key_paths(settings).items():
        if not path.is_file():
            if name in key_backup.OPTIONAL:  # 서버를 아직 한 번도 안 띄웠으면 없다
                continue
            print(f"키 파일이 없습니다: {path}", file=sys.stderr)
            return 2
        keys[name] = path.read_bytes()
    pw = read_secret("백업 암호: ")
    if pw != read_secret("백업 암호 확인: "):
        print("두 입력이 다릅니다.", file=sys.stderr)
        return 3
    violations = check_password_rule(pw)
    if violations:
        print(f"백업 암호가 비밀번호 규칙에 맞지 않습니다: {', '.join(violations)} (8~64자, 영소문자 · 영대문자 · 숫자 · 특수문자)", file=sys.stderr)
        return 4
    key_backup.write_secret(target, key_backup.seal(keys, pw, utc_now()))
    print(f"키 {len(keys)}개를 내보냈습니다: {target}")
    print("이 파일과 암호를 함께 두지 마세요. 암호를 잊으면 열 수 없습니다.")
    note = _audit_quietly(settings, "keys.export", {"file": target.name})
    if note:
        print(note)
    return 0


def keys_import(source: Path, overwrite: bool, read_secret: Callable[[str], str] | None = None) -> int:
    from . import key_backup
    if read_secret is None and _needs_terminal():  # keys_export 와 같은 까닭
        return 2
    read_secret = read_secret or getpass.getpass
    settings = load_settings()
    source = source.expanduser().resolve()
    if not source.is_file():
        print(f"파일이 없습니다: {source}", file=sys.stderr)
        return 2
    try:
        keys, exported_at = key_backup.open_(source.read_bytes(), read_secret("백업 암호: "))
        passwords.parse_keyring_text(keys["password-pepper.keys"].decode("utf-8"))  # 페퍼 키 파일 모양 확인
    except (key_backup.KeyBackupError, PepperKeyError, UnicodeDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 3
    paths = {n: p for n, p in _key_paths(settings).items() if n in keys}  # 옛 백업에는 비밀값 키가 없다
    clash = [n for n, p in paths.items() if p.is_file() and p.read_bytes() != keys[n]]
    if clash and not overwrite:
        for n in clash:
            print(f"이미 다른 키가 있습니다: {paths[n]}", file=sys.stderr)
        print("바꾸면 지금 DB 의 감사 로그 · 비밀번호를 확인하지 못할 수 있습니다. 바꾸려면 --overwrite", file=sys.stderr)
        return 4
    stamp = utc_now().strftime("%Y%m%d%H%M%S")
    for n, path in paths.items():
        if path.is_file() and path.read_bytes() == keys[n]:
            print(f"같음   {path}")
            continue
        if path.is_file():
            path.rename(path.with_name(f"{path.name}.bak-{stamp}"))
            print(f"옛 키  {path.name}.bak-{stamp} 로 남김")
        key_backup.write_secret(path, keys[n])
        print(f"들여옴 {path}")
    print(f"키 백업 파일의 내보낸 시각: {exported_at}")
    note = _audit_quietly(settings, "keys.import", {"file": source.name, "overwrite": bool(clash)})
    if note:
        print(note)
    print("서버가 떠 있으면 다시 시작해야 새 키를 읽습니다.")
    return 0


def _stdin_is_console() -> bool:
    """입력이 사람이 치는 터미널인가. getpass 는 터미널이 아니면 암호를 받지 못한다.
    - macOS · Linux: isatty() 로 충분하다 (/dev/null · 파이프는 False)
    - Windows: isatty() 가 NUL 에도 True 를 돌려준다 — 예약 작업처럼 입력이 NUL 이면 getpass 가 끝없이 기다렸다
      (2026-12-19 실측). 그래서 콘솔 입력 핸들일 때만 성공하는 GetConsoleMode 로 한 번 더 본다"""
    if not sys.stdin.isatty():
        return False
    if os.name != "nt":
        return True
    import ctypes
    import msvcrt
    mode = ctypes.c_uint32()
    handle = msvcrt.get_osfhandle(sys.stdin.fileno())  # type: ignore[attr-defined]
    return bool(ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)))  # type: ignore[attr-defined]


def _script(posix: str, windows: str) -> str:
    """안내에 적는 명령 — Windows 에는 .sh 가 없고 pwa-local 도 없다 (scripts/lib/board_ctl_win.py 첫머리)"""
    return windows if os.name == "nt" else posix


def _restart_cmd() -> str:
    return _script("./scripts/board-ctl.sh restart", r"scripts\board-ctl.bat restart")


def _keys_export_cmd() -> str:
    return _script("./scripts/keys.sh export <백업파일>", r"scripts\keys.bat export <백업파일>")


def _needs_terminal() -> bool:
    if _stdin_is_console():
        return False
    print("암호를 입력받을 수 없습니다. 터미널 앱에서 직접 실행하세요.", file=sys.stderr)
    return True


def _server_running() -> bool:
    try:
        socket.create_connection(("127.0.0.1", int(os.environ.get("WIKI_API_PORT", "8300"))), 0.3).close()
        return True
    except OSError:
        return False


def db_export(target: Path, read_secret: Callable[[str], str] | None = None) -> int:
    from . import db_backup
    from .passwords import check_password_rule
    if read_secret is None and _needs_terminal():
        return 2
    read_secret = read_secret or getpass.getpass
    settings = load_settings()
    target = target.expanduser().resolve()
    for root, what in ((settings.source_root, "소스"), (settings.data_dir, "데이터")):
        if target.is_relative_to(root):
            print(f"백업 파일을 {what} 폴더 안에 만들 수 없습니다: {target}", file=sys.stderr)
            return 2
    if target.exists():
        print(f"이미 있는 파일입니다: {target}", file=sys.stderr)
        return 2
    if not target.parent.is_dir():
        print(f"저장할 폴더가 없습니다: {target.parent}", file=sys.stderr)
        return 2
    if not settings.db_path.is_file():
        print(f"DB 가 없습니다: {settings.db_path}", file=sys.stderr)
        return 2
    pw = read_secret("백업 암호: ")
    if pw != read_secret("백업 암호 확인: "):
        print("두 입력이 다릅니다.", file=sys.stderr)
        return 3
    violations = check_password_rule(pw)
    if violations:
        print(f"백업 암호가 비밀번호 규칙에 맞지 않습니다: {', '.join(violations)} (8~64자, 영소문자 · 영대문자 · 숫자 · 특수문자)", file=sys.stderr)
        return 4
    migrate(settings.db_path)
    conn = connect(settings.db_path)
    try:
        audit.prepare(settings, conn, utc_now())
    finally:
        conn.close()
    settings.uploads_dir.mkdir(parents=True, exist_ok=True)
    try:
        _, size = db_backup.export_db(settings, target, pw, utc_now())
    except db_backup.DbBackupError as exc:
        print(str(exc), file=sys.stderr)
        return exc.code
    print(f"DB 백업을 만들었습니다: {target} ({size / (1024 * 1024):.1f}MB)")
    print(f"이 파일과 암호를 함께 두지 마세요. 키는 들어 있지 않습니다 ({_script('scripts/keys.sh', r'scripts\keys.bat')}).")
    note = _audit_quietly(settings, "backup.export", {"file": target.name, "bytes": size})
    if note:
        print(note)
    return 0


def db_import(source: Path, read_secret: Callable[[str], str] | None = None,
              confirm: Callable[[str], str] | None = None) -> int:
    from . import db_backup
    if read_secret is None and _needs_terminal():
        return 2
    read_secret = read_secret or getpass.getpass
    confirm = confirm or input
    settings = load_settings()
    source = source.expanduser().resolve()
    if not source.is_file():
        print(f"파일이 없습니다: {source}", file=sys.stderr)
        return 2
    if _server_running():
        print(f"서버가 떠 있습니다. 먼저 멈추세요: {_script('./scripts/pwa-local.sh stop', r'scripts\board-ctl.bat stop')}",
              file=sys.stderr)
        return 5
    pw = read_secret("백업 암호: ")
    print("지금 데이터를 이 백업으로 바꿉니다. 지금 데이터는 *.before-restore-<시각> 으로 남깁니다.")
    if confirm("계속하려면 restore 를 입력하세요: ").strip() != "restore":
        print("취소했습니다. 아무것도 바꾸지 않았습니다.")
        return 4
    try:
        stamp = db_backup.import_db(settings, source, pw, utc_now())
    except db_backup.DbBackupError as exc:
        print(f"{exc} 지금 데이터는 바뀌지 않았습니다.", file=sys.stderr)
        return exc.code
    print(f"되살렸습니다: {source.name}")
    print(f"이전 데이터: db.before-restore-{stamp} · uploads.before-restore-{stamp}")
    print(f"서버를 시작하세요: {_script('./scripts/pwa-local.sh start --no-tail', r'scripts\board-ctl.bat start')}")
    return 0


def import_space(folder: Path, name: str, as_login: str | None, check_only: bool = False, out=None) -> int:
    """스페이스 내보내기 형식 폴더(manifest.json + *.jsonl)를 새 스페이스로 넣는다.
    화면 가져오기와 같은 작업(data_jobs._run_import)을 돌린다 — 같은 검사 · 한 번에 하나 · 실패하면 넣은 것을 지운다 ·
    서버가 도중에 다시 시작되면 recover() 가 지운다 · 감사 로그 project.import. 다른 점은 업로드 크기 상한을 받지 않는 것뿐이다
    (파일이 이미 서버에 있다). 대한민국 법령 저장소처럼 큰 자료를 넣을 때 쓴다 (scripts/legalize-kr.sh)."""
    import threading
    import time
    import uuid
    from . import data_jobs, project_io
    from .project_io import ImportRejected

    out = out or sys.stdout
    settings = load_settings()
    folder = folder.expanduser().resolve()
    if not check_only and not (folder / "manifest.json").is_file():  # --check 는 이름 · 넣는 사람만 본다 (변환 전에 부른다)
        print(f"[import-space] 오류: manifest.json 이 없습니다: {folder}", file=sys.stderr)
        print("[import-space] 대안: 스페이스 내보내기 형식 폴더를 지정하세요 (scripts/legalize-kr.sh 가 만든다)", file=sys.stderr)
        return 2
    migrate(settings.db_path)
    conn = connect(settings.db_path)
    try:
        audit.prepare(settings, conn, utc_now())
        if as_login:
            user = conn.execute("SELECT id, login_id FROM users WHERE login_id = ? AND deleted_at IS NULL AND role IN ('primary-owner', 'owner')",
                                (as_login.strip().lower(),)).fetchone()
        else:
            user = conn.execute("SELECT id, login_id FROM users WHERE role = 'primary-owner' AND deleted_at IS NULL").fetchone()
        if user is None:
            print(f"[import-space] 오류: 넣는 사람(관리자)을 찾을 수 없습니다: {as_login or '최고 관리자'}", file=sys.stderr)
            print("[import-space] 대안: 관리자 아이디를 --as <아이디> (scripts/legalize-kr.sh 는 LEGALIZE_KR_AS=<아이디>) 로 지정하거나, 화면에서 첫 관리자를 먼저 만드세요", file=sys.stderr)
            return 2
        try:
            clean = project_io._clean_name(name)
        except ImportRejected as e:
            print(f"[import-space] 오류: {e}", file=sys.stderr)
            print("[import-space] 대안: --name 에 다른 이름을 지정하세요", file=sys.stderr)
            return 2
        # 같은 이름 스페이스가 있으면 — 살아 있는 페이지가 하나도 없을 때만 그 스페이스에 넣는다 (휴지통으로 비운 뒤 다시 넣기)
        into = None
        same = conn.execute("SELECT id, personal_of, lock_job FROM projects WHERE lower(name) = lower(?) AND import_job IS NULL",
                            (clean,)).fetchone()
        if same is not None:
            live = conn.execute("SELECT COUNT(*) FROM pages WHERE project_id = ? AND deleted_at IS NULL", (same["id"],)).fetchone()[0]
            if live or same["personal_of"] is not None or same["lock_job"]:
                print(f"[import-space] 오류: '{clean}' 스페이스가 이미 있고 페이지가 {live}개 있습니다", file=sys.stderr)
                print("[import-space] 대안: 화면에서 그 스페이스의 페이지를 지운 뒤(휴지통) 다시 실행하거나, --name 에 다른 이름을 지정하세요",
                      file=sys.stderr)
                return 3
            into = same["id"]
        if check_only:
            where = f"비어 있는 '{clean}' 스페이스(번호 {into})에" if into else f"새 '{clean}' 스페이스로"
            print(f"[import-space] 확인: {where} 넣을 수 있습니다 (넣는 사람 {user['login_id']})", file=out)
            return 0
        actor = data_jobs.Actor(id=user["id"], login_id=user["login_id"], ip=None)
        at = utc_now()
        size = sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())
        source = project_io.dir_source(folder, budget=size * 3 + 16 * 1024 * 1024)  # 해시 · 검사 · 넣기로 세 번 읽는다
        try:
            with tx(conn):
                job = data_jobs._start(conn, "import", actor, [], at)
        except Exception as exc:  # noqa: BLE001 — 다른 가져오기가 도는 중(409)
            print(f"[import-space] 오류: {getattr(exc, 'message', exc)}", file=sys.stderr)
            print("[import-space] 대안: 관리 화면의 내보내기 · 가져오기 작업이 끝난 뒤 다시 실행하세요", file=sys.stderr)
            return 4
        plan = [{"folder": "", "mode": "existing", "project_id": into} if into else {"folder": "", "mode": "new", "name": clean}]
        th = threading.Thread(target=data_jobs._run_import, args=(settings, job, None, plan, at, actor, None, source),
                              name=f"import-{job[:8]}", daemon=False)
        th.start()
        shown = ""
        while th.is_alive():
            th.join(2)
            r = conn.execute("SELECT phase, done, total FROM data_jobs WHERE id = ?", (job,)).fetchone()
            line = f"{r['phase']} {r['done'] or 0}" + (f"/{r['total']}" if r["total"] else "")
            if line != shown:
                print(f"[import-space] {line}", file=out, flush=True)
                shown = line
        r = conn.execute("SELECT state, message, result_json FROM data_jobs WHERE id = ?", (job,)).fetchone()
        if r["state"] != "done":
            print(f"[import-space] 오류: 넣지 못했습니다 — {r['message']}", file=sys.stderr)
            print("[import-space] 대안: 넣던 것은 지웠습니다. 위 사유를 고친 뒤 다시 실행하세요 "
                  f"(자세한 내용: {settings.logs_dir}/ 의 서버 로그 · 감사 로그 project.import_rejected)", file=sys.stderr)
            return 5
        res = (json.loads(r["result_json"] or "{}").get("projects") or [{}])[0]
        print(f"[import-space] 넣었습니다: '{clean}' 스페이스 (번호 {res.get('project_id')}), 페이지 {res.get('pages')}개, "
              f"넣는 사람 {user['login_id']}", file=out)
        return 0
    finally:
        conn.close()


def backup_now() -> int:
    from . import jobs
    settings = load_settings()
    migrate(settings.db_path)
    conn = connect(settings.db_path)
    try:
        audit.prepare(settings, conn, utc_now())  # 백업 결과를 감사 로그에 남긴다
    finally:
        conn.close()
    settings.uploads_dir.mkdir(parents=True, exist_ok=True)
    path = jobs.run_backup(settings, utc_now())
    print(f"백업했습니다: {path}")
    return 0




def pepper_command(cmd: str, version: int | None) -> int:
    """페퍼 키 버전 관리 (FR-135). 키 파일만 바꾼다 — 실행 중인 서버는 재기동해야 새 키를 읽는다."""
    settings = load_settings()
    migrate(settings.db_path)
    conn = connect(settings.db_path)
    try:
        audit.prepare(settings, conn, utc_now())
        passwords.prepare(settings, conn)  # 키 파일 · DB 가 맞는지 먼저 본다
        ring = hasher.ring
        counts = passwords.usage(conn)
        if cmd == "pepper-status":
            print(f"키 파일   {ring.path}")
            print(f"현재 버전 v{ring.current} · 키가 있는 버전 {', '.join(f'v{v}' for v in sorted(ring.keys))}")
            for v in sorted(set(counts) | set(ring.keys)):
                note = " (페퍼 도입 전 — 다음 로그인 때 바뀜)" if v == passwords.LEGACY_VERSION else ""
                print(f"  v{v}  {counts.get(v, 0)}명{note}")
            return 0
        at = utc_now()
        if cmd == "rotate-pepper":
            old, new = passwords.rotate_keyring(ring.path)
            with tx(conn):
                audit.append(conn, at=at, action="auth.pepper_rotate",
                             detail={"from": old, "to": new, "os_user": os.environ.get("USER")})
            print(f"페퍼 키 v{new} 을 만들었습니다 (이전 v{old}). 키 파일을 다시 보관하세요: {ring.path}")
            print(f"서버를 다시 시작해야 새 버전으로 해시합니다: {_restart_cmd()}")
            print("옛 버전 사용자는 다음 로그인 때 새 버전으로 바뀝니다. 남은 수는 pepper-status 로 봅니다.")
            return 0
        assert version is not None
        if counts.get(version):
            print(f"v{version} 해시를 가진 사용자가 {counts[version]}명 있어 지우지 않습니다. "
                  "그 사용자들이 로그인하거나 비밀번호가 초기화된 뒤 다시 하세요.", file=sys.stderr)
            return 3
        passwords.retire_key(ring.path, version)
        with tx(conn):
            audit.append(conn, at=at, action="auth.pepper_retire",
                         detail={"version": version, "os_user": os.environ.get("USER")})
        print(f"페퍼 키 v{version} 을 지웠습니다. 키 파일을 다시 보관하세요: {ring.path}")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
