"""macOS 배포본의 실행 파일을 다른 PC에서 돌게 고친다 (scripts/dist.sh 가 부른다).

- Python (uv 독립 빌드): arm64 만 남기고, 설치 위치를 가리키는 절대 경로(libpython 의 이름표 등)를 상대 경로로 바꾼다
- nginx: 이 PC의 Homebrew 라이브러리(pcre2 · openssl)를 함께 복사해 상대 경로로 잇는다
- 경로를 바꾸면 서명이 깨지므로 임시 서명(ad-hoc)을 다시 한다. Apple 인증 서명은 아니다
- 끝에 /usr/lib · /System 밖의 절대 경로가 하나라도 남았으면 실패한다
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

MAGIC = {b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe"}


def run(*a: str) -> str:
    return subprocess.run(a, check=True, capture_output=True, text=True).stdout


def is_macho(p: Path) -> bool:
    if p.is_symlink() or not p.is_file():
        return False
    with open(p, "rb") as f:
        head = f.read(8)
    if head[:4] not in MAGIC:
        return False
    # 0xcafebabe 는 Java class 파일과 같다 — 아키텍처 수가 작으면 Mach-O 다
    return head[:4] != b"\xca\xfe\xba\xbe" or int.from_bytes(head[4:8], "big") < 8


def machos(root: Path) -> list[Path]:
    return [Path(d) / f for d, _, fs in os.walk(root) for f in fs if is_macho(Path(d) / f)]


def deps(p: Path) -> list[str]:
    lines = run("otool", "-L", str(p)).splitlines()[1:]
    return [x.strip().split(" (")[0] for x in lines if not x.endswith(":")]


def dylib_id(p: Path) -> str | None:
    out = run("otool", "-D", str(p)).splitlines()
    return out[1].strip() if len(out) > 1 else None


def thin(p: Path) -> None:
    if "arm64" in run("lipo", "-archs", str(p)).split() and len(run("lipo", "-archs", str(p)).split()) > 1:
        tmp = p.with_name(p.name + ".thin")
        run("lipo", "-thin", "arm64", str(p), "-output", str(tmp))
        os.chmod(tmp, p.stat().st_mode)
        os.replace(tmp, p)


def rel(frm: Path, to: Path) -> str:
    return "@loader_path/" + os.path.relpath(to, frm.parent)


def sign(p: Path) -> None:
    """폴더 묶음(프레임워크 · 앱) 안에서 서명하면 codesign 이 폴더 전체를 묶음으로 본다 — 파일만 따로 서명한다."""
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d) / p.name
        shutil.copy2(p, tmp)
        run("codesign", "--force", "--sign", "-", str(tmp))
        shutil.copy2(tmp, p)


def verify(p: Path) -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d) / p.name
        shutil.copy2(p, tmp)
        run("codesign", "--verify", str(tmp))


def relocate_python(root: Path, old: str) -> None:
    for p in machos(root):
        os.chmod(p, p.stat().st_mode | 0o200)
        run("codesign", "--remove-signature", str(p))
        thin(p)
        cmd = ["install_name_tool"]
        i = dylib_id(p)
        if i and i.startswith(old):
            cmd += ["-id", "@rpath/" + Path(i).name]
        for d in deps(p):
            if d.startswith(old + "/"):
                cmd += ["-change", d, rel(p, root / d[len(old) + 1:])]
        if len(cmd) > 1:
            run(*cmd, str(p))
        sign(p)


def bundle_homebrew(binary: Path, libdir: Path) -> None:
    libdir.mkdir(parents=True, exist_ok=True)
    todo, done = [binary], set()
    while todo:
        p = todo.pop()
        if p in done:
            continue
        done.add(p)
        os.chmod(p, p.stat().st_mode | 0o200)
        run("codesign", "--remove-signature", str(p))
        cmd = ["install_name_tool"]
        if p != binary:
            cmd += ["-id", "@rpath/" + p.name]
        for d in deps(p):
            if not d.startswith("/opt/homebrew/"):
                continue
            real = Path(os.path.realpath(d))
            target = libdir / Path(d).name
            if not target.exists():
                shutil.copy2(real, target)
            todo.append(target)
            cmd += ["-change", d, rel(p, target)]
        if len(cmd) > 1:
            run(*cmd, str(p))
        sign(p)


def check(root: Path) -> int:
    bad, n = [], 0
    for p in machos(root):
        n += 1
        own = dylib_id(p)  # 자기 이름표는 불러오는 경로가 아니다 (Pillow 의 /DLC/… 등)
        for d in deps(p):
            if d != own and d.startswith("/") and not d.startswith(("/usr/lib/", "/System/")):
                bad.append(f"{p.relative_to(root)} → {d}")
        verify(p)
    if bad:
        print("다른 PC에 없는 라이브러리를 가리킵니다:\n  " + "\n  ".join(bad[:20]), file=sys.stderr)
        raise SystemExit(1)
    return n


if __name__ == "__main__":
    stage, py_old = Path(sys.argv[1]), sys.argv[2]
    relocate_python(stage / "runtime/python", py_old)
    bundle_homebrew(stage / "runtime/nginx/nginx", stage / "runtime/nginx/lib")
    print(f"실행 파일 {check(stage)}개 확인: 외부 라이브러리 참조 없음")
