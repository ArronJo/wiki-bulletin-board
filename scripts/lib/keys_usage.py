"""scripts/keys.sh · keys.bat 의 안내 — 두 스크립트가 같은 글을 쓰게 여기 한 곳에 둔다 (.bat 에는 한글을 쓰지 않는다).

    python keys_usage.py usage            사용법 (종료코드 0)
    python keys_usage.py missing          명령 없음 + 사용법 (stderr, 종료코드 1)
    python keys_usage.py unknown <명령>    알 수 없는 명령 + 사용법 (stderr, 종료코드 1)
    python keys_usage.py nofile            백업 파일 빠짐 + 사용법 (stderr, 종료코드 1)

명령 모양(./scripts/…sh · scripts\\…bat)은 부른 스크립트 이름(WIKI_PROG)을 보고 고른다.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))


def usage() -> str:
    prog = os.environ.get("WIKI_PROG", "keys.sh")
    d, ext = ("scripts\\", ".bat") if prog.endswith(".bat") else ("./scripts/", ".sh")
    keys, ctl = f"{d}keys{ext}", f"{d}board-ctl{ext}"
    return f"""사용법: {prog} <명령>

  create <종류…>                  (선택) 키를 scripts/keys/ 에 만든다 — 없는 것만. 종류: all · audit · pepper · secret · collab · tls
                                  서버가 쓰려면 키 폴더로 옮긴다. 건너뛰면 서버가 첫 기동 때 키 폴더에 만든다
  export <백업파일>               잃으면 안 되는 키 3개(audit · pepper · secret)를 백업 파일 하나에 암호를 걸어 담는다
  import <백업파일> [--overwrite]  그 파일의 키를 키 폴더에 들여온다. 다른 키가 있으면 멈춘다 (종료코드 4)
  help                            이 안내

키 종류
  audit   audit-hmac.key        감사 로그        HMAC-SHA256 256비트    잃으면 되살릴 수 없다 — export 로 보관
  pepper  password-pepper.keys  비밀번호 페퍼    HMAC-SHA256 256비트    잃으면 되살릴 수 없다 — export 로 보관
  secret  secret-store.key      DB 비밀값        AES-256-GCM 256비트    잃으면 되살릴 수 없다 — export 로 보관
  collab  collab.key            동기화 서버      공유 비밀 256비트      없으면 다시 만든다
  tls     tls.crt · tls.key     HTTPS            RSA-2048 자체 서명     없으면 다시 만든다
          tls-mldsa-65.crt · .key  HTTPS (양자내성) ML-DSA-65 자체 서명    없으면 다시 만든다. 지원하는 브라우저에만 쓰인다

규칙
  - create 는 서버의 키 폴더가 아니라 scripts/keys/ 에 만든다 (저장소에 올라가지 않는다). 있는 파일은 덮어쓰지 않는다
  - create 를 건너뛰면 서버가 첫 기동 때 키 폴더에 없는 키를 스스로 만든다
  - 이미 데이터가 있는 서버의 키 폴더에 새 audit · pepper · secret 을 넣지 않는다 — 기존 데이터를 확인할 수 없다
  - 백업 파일은 USB 등 서버 밖에 둔다. 백업 암호는 실행 중에 두 번 묻고, 잊으면 열 수 없다
  - import 할 때 다른 키가 있으면 --overwrite 로만 바꾼다 (옛 키는 <이름>.bak-<시각>). 바꾼 뒤 서버를 다시 시작한다

순서
  새로 설치할 때       {keys} create all  →  scripts/keys/ 의 파일을 키 폴더로 옮김  →  {ctl} start  →  {keys} export <백업파일>
  다른 PC 로 옮길 때   옛 PC: {keys} export <백업파일>  →  새 PC: {keys} import <백업파일>  →  {ctl} start
                       새 PC 를 먼저 띄우지 않는다 — 다른 키가 생겨 import 가 멈춘다
  키 파일을 잃었을 때  {keys} import <백업파일>     (create 로 새로 만들면 기존 데이터를 확인할 수 없다)
  키를 바꾼 뒤         {keys} export <새 백업파일>  (페퍼 교체 등 — 옛 백업에는 새 키가 없다)"""


def key_locations() -> str:
    try:
        from app.keygen import locations
    except ImportError as e:  # 가상환경이 덜 만들어졌을 때
        return f"키 위치를 읽지 못했습니다: {e}"
    return ("[중요] 키 폴더 — 정하지 않으면 서버가 첫 기동 때 기본 폴더 ~/.config/wiki-bulletin-board/ 에 키를 자동으로 만든다\n"
            "  서버에 맞는 곳에 두려면 첫 기동 전에 conf/keys.env 에 WIKI_KEY_DIR=<폴더> (나중에 바꾸면 키 파일을 직접 옮긴다)\n"
            "  소스 · 데이터 · 백업 폴더 안은 안 된다. 예: /srv/wiki-keys · D:/wiki-keys\n\n" + locations())


def main(argv: list[str]) -> int:
    kind = argv[1] if len(argv) > 1 else "usage"
    out = sys.stdout if kind == "usage" else sys.stderr
    if kind == "unknown":
        print(f"알 수 없는 명령: {argv[2] if len(argv) > 2 else ''}\n", file=out)
    elif kind == "nofile":
        print("백업 파일을 지정하세요.\n", file=out)
    print(usage(), file=out)
    print("\n" + key_locations(), file=out)
    return 0 if kind == "usage" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
