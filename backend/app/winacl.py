"""Windows 폴더 권한 — 띄운 계정 · SYSTEM · Administrators 만 쓰게 한다.

POSIX 의 umask 077 · chmod 700 에 해당한다. Windows 는 chmod 가 읽기 전용 표시만 바꿔, 폴더가 상위 권한을 물려받으면
다른 계정이 DB · 키 · 최초 등록 토큰을 읽었다 (보안 점검 3차 F5 · F7, 4차 F9).
쓰는 곳: scripts/lib/board_ctl_win.py (데이터 · 키 · 백업 폴더), app/keygen.py create (만든 키를 두는 폴더).
POSIX 에서는 부르지 않는다 — 부르는 쪽이 os.name == "nt" 일 때만 부른다 (POSIX 는 chmod 700 으로 같은 일을 한다).
"""
from __future__ import annotations

import ctypes
import re
import subprocess
from pathlib import Path


class AclError(Exception):
    """권한을 좁히지 못했다 — 메시지에 까닭, hint 에 바로 실행할 대안"""

    def __init__(self, msg: str, hint: str):
        super().__init__(msg)
        self.hint = hint


def _owner_sid(path: Path) -> str | None:
    """폴더 소유자의 SID 글자 (GetNamedSecurityInfoW). 읽지 못하면 None"""
    advapi, kernel = ctypes.windll.advapi32, ctypes.windll.kernel32  # type: ignore[attr-defined]
    owner, sd, text = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_wchar_p()
    # SE_FILE_OBJECT = 1, OWNER_SECURITY_INFORMATION = 1
    if advapi.GetNamedSecurityInfoW(str(path), 1, 1, ctypes.byref(owner), None, None, None, ctypes.byref(sd)) != 0:
        return None
    try:
        if not advapi.ConvertSidToStringSidW(owner, ctypes.byref(text)):
            return None
        sid = text.value
        kernel.LocalFree(text)
        return sid
    finally:
        kernel.LocalFree(sd)


def restrict_dir(path: Path) -> None:
    """폴더(없으면 만든다)와 그 아래를 지금 계정 · SYSTEM · Administrators 만 쓰게 한다. 실패하면 AclError.

    다른 계정이 먼저 만든 폴더는 받지 않는다 — /grant:r 은 세 계정의 권한만 바꿔, 만든 계정의 명시 권한과 소유권(권한을
    다시 고칠 수 있다)이 남았다 (보안 점검 4차 F1). 그래서 소유자가 지금 계정이 아니면 멈춘다."""
    path.mkdir(parents=True, exist_ok=True)
    who = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, text=True, errors="replace")
    m = re.search(r'"(S-1-[0-9-]+)"', who.stdout)
    if not m:
        raise AclError(f"지금 계정의 SID 를 읽지 못해 폴더 권한을 좁히지 못했습니다: {path}", "whoami /user 가 동작하는지 확인하세요")
    sid = m.group(1)
    # 관리자 권한으로 띄우면 새 폴더의 소유자가 Administrators 가 된다 — 그 그룹은 원래 모든 것을 읽을 수 있어 받는다.
    # 맨 위 폴더만 보지 않고 아래 폴더 · 파일까지 본다 — 폴더를 만든 뒤 권한을 좁히기 전 틈에 다른 계정이 심은 것은 그 계정이
    # 소유자로 남아 권한을 다시 고칠 수 있었다 (보안 점검 5차 F8)
    ok = (sid, "S-1-5-32-544", "S-1-5-18")
    owner, bad = _owner_sid(path), path
    if owner in ok:
        for p in path.rglob("*"):
            owner, bad = _owner_sid(p), p
            if owner not in ok:
                break
    if owner not in ok:
        raise AclError(f"소유자가 지금 계정이 아닙니다 (소유자 {owner or '읽지 못함'}): {bad}",
                       "다른 계정이 만든 것일 수 있습니다. 안의 내용을 확인한 뒤 그것만 지우거나, 믿을 수 있으면 관리자 명령 프롬프트에서 "
                       f'icacls "{bad}" /setowner "%USERNAME%" 로 소유자를 바꾸고 다시 하세요. '
                       "키 폴더라면 그 안의 키는 남이 읽었을 수 있으니 쓰지 마세요")
    # 맨 위 폴더만 좁히고(/T 없음), 아래는 전부 그 폴더에서 물려받게 되돌린다.
    # 한 줄에 /T 를 붙이면 안 된다 — 아래 파일마다 /inheritance:r 가 물려받던 권한을 지우는데, 넣는 권한은 폴더용 상속 표시
    # (OI)(CI) 라 파일에는 들어가지 않아 파일 권한 목록이 비고 아무도 못 읽었다 (2026-12-19 Windows build.bat 실측 —
    # 소스 폴더 파일 9,183개가 잠김). /reset 은 남이 넣어 둔 명시 권한도 지운다.
    steps = (
        ["icacls", str(path), "/inheritance:r", "/grant:r",
         f"*{sid}:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F", "/C", "/Q"],
        ["icacls", str(path / "*"), "/reset", "/T", "/C", "/Q"],
    )
    for cmd in steps:
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
        if r.returncode != 0:
            raise AclError(f"폴더 권한을 좁히지 못했습니다: {path}\n{(r.stdout + r.stderr).strip()[-500:]}",
                           f'관리자 명령 프롬프트에서 icacls "{path}" /inheritance:r /grant:r "%USERNAME%:(OI)(CI)F" 와 '
                           f'icacls "{path}\\*" /reset /T 를 차례로 실행한 뒤 다시 하세요')
