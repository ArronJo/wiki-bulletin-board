"""Windows 용 설치 + 빌드 — scripts/build.sh 와 같은 일을 한다. 입구는 scripts/build.bat (파이썬 3.12 이상을 골라 이 파일을 부른다).

하는 일 (순서는 build.sh 와 같다):
  1) backend/.venv-win       운영 가상환경 + requirements.txt
  2) backend/.venv-build-win 빌드 도구(라이선스 목록 · SBOM) + requirements-build.txt — 운영과 나눈다
  3) collab/node_modules     npm ci
  4) frontend                npm ci → npm run build (prebuild 가 SBOM 을 만든다) → standalone 에 static · public 복사

이미 설치돼 있으면 다시 설치하지 않는다 — 목록 파일(requirements*.txt · package-lock.json) 해시를 설치 폴더 안
.deps-stamp 에 "win32 <sha256>" 으로 남기고, 같으면 건너뛴다. 강제로 다시 설치: set WIKI_FORCE_INSTALL=1

node_modules 는 OS 별로 나눌 수 없다 (이름이 고정). 같은 소스 폴더를 WSL 과 함께 쓰면:
  - 여기서 설치하면 Windows 용으로 바뀐다 (stamp 가 "win32 …" 가 된다)
  - build.sh 는 stamp 를 해시만으로 비교하므로 "win32 …" 와 달라 리눅스용으로 다시 설치한다
  - 반대도 같다: 리눅스용 stamp(해시만)는 여기서 "win32 …" 와 달라 다시 설치한다
가상환경은 이름이 달라(.venv · .venv-win) 서로 건드리지 않는다.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACK = ROOT / "backend"
FRONT = ROOT / "frontend"
COLLAB = ROOT / "collab"
FORCE = os.environ.get("WIKI_FORCE_INSTALL", "0") == "1"
TAG = "win32"


def fail(msg: str, hint: str | None = None) -> None:
    print(f"[build] 오류: {msg}", file=sys.stderr)
    if hint:
        print(f"[build] 대안: {hint}", file=sys.stderr)
    sys.exit(1)


def run(cmd: list[str], cwd: Path) -> None:
    print(f"[build] {cwd.name}> {' '.join(Path(cmd[0]).name if i == 0 else c for i, c in enumerate(cmd))}", flush=True)
    r = subprocess.run(cmd, cwd=cwd)
    if r.returncode != 0:
        fail(f"명령이 실패했습니다 (종료코드 {r.returncode}): {' '.join(cmd)}")


def digest(*files: Path) -> str:
    # build.sh 의 digest() 와 같은 값 — 파일들을 이어 붙인 sha256
    h = hashlib.sha256()
    for f in files:
        h.update(f.read_bytes())
    return h.hexdigest()


def fresh(stamp: Path, *lists: Path) -> bool:
    if FORCE or not stamp.is_file():
        return False
    return stamp.read_text(encoding="ascii", errors="replace").strip() == f"{TAG} {digest(*lists)}"


def mark(stamp: Path, *lists: Path) -> None:
    stamp.write_text(f"{TAG} {digest(*lists)}\n", encoding="ascii")


def venv(path: Path, req: Path, label: str) -> Path:
    py = path / "Scripts" / "python.exe"
    if not py.is_file():
        run([sys.executable, "-m", "venv", str(path)], BACK)
    stamp = path / ".deps-stamp"
    if fresh(stamp, req):
        print(f"skip: backend/{path.name} ({req.name} 그대로)")
    else:
        run([str(py), "-m", "pip", "install", "--quiet", "-r", str(req)], BACK)
        mark(stamp, req)
    print(f"[build] {label}: {py}")
    return py


def npm_ci(dir_: Path, npm: str) -> None:
    lock = dir_ / "package-lock.json"
    stamp = dir_ / "node_modules" / ".deps-stamp"
    rel = dir_.relative_to(ROOT).as_posix()
    if fresh(stamp, lock):
        print(f"skip: {rel}/node_modules (package-lock.json 그대로)")
        return
    # npm ci 는 node_modules 를 먼저 지운다. 도중에 끊으면 패키지가 깨진다 — 끝까지 기다린다
    run([npm, "ci", "--silent"], dir_)
    mark(stamp, lock)


def copy_tree(src: Path, dst: Path) -> None:
    if src.is_dir() and any(src.iterdir()):
        shutil.copytree(src, dst, dirs_exist_ok=True)


# Windows 경로 길이 한도. 긴 경로 지원(LongPathsEnabled)이 꺼져 있으면 한 경로가 259자를 넘을 수 없다.
# 설치되는 가장 깊은 파일은 소스 폴더 기준 155자다 (2026-11-29 실측 — frontend/node_modules/@cyclonedx/… .js.map).
# 패키지가 바뀌면 더 깊어질 수 있어 여유를 두고 소스 폴더 경로를 90자까지만 받는다.
# 실제 사례: 소스를 약 130자 경로에 두자 pip 가 lxml 설치 중 "No such file or directory" 로 멈췄다 (같은 날).
MAX_ROOT_LEN = 90


def check_path_length() -> None:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem") as k:
            enabled = winreg.QueryValueEx(k, "LongPathsEnabled")[0] == 1
    except OSError:
        enabled = False
    if not enabled and len(str(ROOT)) > MAX_ROOT_LEN:
        fail(f"소스 폴더 경로가 깁니다 ({len(str(ROOT))}자 > {MAX_ROOT_LEN}자): {ROOT}\n"
             "[build]   설치되는 파일 경로가 Windows 한도(259자)를 넘어 설치가 중간에 멈춥니다.",
             "소스를 짧은 경로(예: C:\\src\\wiki-bulletin-board)로 옮기거나, 관리자가 긴 경로 지원을 켭니다 "
             "(https://learn.microsoft.com/windows/win32/fileio/maximum-file-path-limitation)")


def main() -> None:
    if sys.platform != "win32":
        fail("Windows 전용입니다.", "Linux · macOS 에서는 ./scripts/build.sh")
    check_path_length()
    if sys.version_info < (3, 12):
        fail(f"파이썬 3.12 이상이 필요합니다 (지금 {sys.version.split()[0]}).", "scripts\\build.bat 로 실행하세요")
    npm = shutil.which("npm")
    if not npm or not shutil.which("node"):
        fail("Node.js(npm) 를 찾을 수 없습니다.", "https://nodejs.org/ 에서 20.9 이상을 설치하고 새 창에서 다시 실행하세요")
    node_ver = subprocess.run(["node", "-v"], capture_output=True, text=True).stdout.strip()
    try:
        major, minor = (int(x) for x in node_ver.lstrip("v").split(".")[:2])
    except ValueError:
        fail(f"node 버전을 읽지 못했습니다: {node_ver!r}")
    if (major, minor) < (20, 9):
        fail(f"Node.js 20.9 이상이 필요합니다 (지금 {node_ver}).", "https://nodejs.org/")
    print(f"[build] python {sys.version.split()[0]} = {sys.executable} · node {node_ver}", flush=True)
    # 설치 폴더(소스 · 가상환경 · node_modules)를 이 계정만 쓰게 한다 — 시작 스크립트가 여기 있는 코드를 실행하므로, 다른 계정이
    # 바꿀 수 있으면 서버를 띄울 때 그 코드가 이 계정 권한으로 돈다 (보안 점검 5차 F6). 무엇이든 설치하기 전에
    sys.path.insert(0, str(BACK))
    from app.winacl import AclError, restrict_dir

    try:
        restrict_dir(ROOT)
    except AclError as e:
        fail(str(e), e.hint)

    # 1) 운영 가상환경  1-1) 빌드 도구
    venv(BACK / ".venv-win", BACK / "requirements.txt", "운영 가상환경")
    venv(BACK / ".venv-build-win", BACK / "requirements-build.txt", "빌드 도구")
    # 2) 동기화 서버  3) 프론트
    npm_ci(COLLAB, npm)
    npm_ci(FRONT, npm)
    run([npm, "run", "build"], FRONT)  # prebuild 가 scripts/oss-info.mjs 로 public/oss/ 를 새로 만든다
    standalone = FRONT / ".next" / "standalone"
    server = standalone / "server.js"
    if not server.is_file():
        fail(f"빌드 결과가 없습니다: {server}")
    # standalone 은 static · public 을 자동으로 넣지 않는다 (build.sh 와 같다)
    copy_tree(FRONT / "public", standalone / "public")
    copy_tree(FRONT / ".next" / "static", standalone / ".next" / "static")
    print(f"build ok: {server}")


if __name__ == "__main__":
    main()
