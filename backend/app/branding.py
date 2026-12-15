"""로그인 화면의 회사 이름 · 로고 (FR-164).

값은 환경변수로 받는다 — scripts/board-ctl.sh 가 `conf/branding.env (소스 폴더)` 를 읽어 넘긴다.
  WIKI_BRAND_NAME  회사 이름. 없으면 지금 화면 그대로
  WIKI_BRAND_LOGO  로고 그림 파일의 절대 경로. 없으면 로고를 그리지 않는다
  WIKI_BRAND_FONT  회사 이름 글자에만 쓰는 글꼴 파일의 절대 경로. 없으면 기본 글꼴(Pretendard)
값이 규칙을 어기면 기동을 막는다 — 틀린 설정이 '로고 없음' 으로 조용히 넘어가지 않게.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

NAME_MAX = 40                 # 화면 표시용 — 로그인 상자 한 줄에 들어가는 길이
LOGO_MAX_BYTES = 512 * 1024   # 로고 · 파비콘 파일 상한
LOGO_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".svg": "image/svg+xml"}
# 파비콘 — .ico 는 SVG 파비콘을 못 그리는 브라우저용. 로고(svg · png)는 그대로 파비콘으로도 쓴다 (frontend/src/app/layout.tsx)
FAVICON_TYPES = {".ico": "image/x-icon", ".png": "image/png", ".svg": "image/svg+xml"}
FONT_MAX_BYTES = 4 * 1024 * 1024   # 글꼴 파일 상한 — 한글 글꼴은 글자 수가 많아 1MB 를 넘는다
FONT_TYPES = {".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf", ".otf": "font/otf"}


@dataclass(frozen=True)
class Branding:
    name: str | None = None
    logo: Path | None = None
    favicon: Path | None = None
    font: Path | None = None

    @property
    def logo_type(self) -> str | None:
        return LOGO_TYPES.get(self.logo.suffix.lower()) if self.logo else None

    @property
    def favicon_type(self) -> str | None:
        return FAVICON_TYPES.get(self.favicon.suffix.lower()) if self.favicon else None

    @property
    def font_type(self) -> str | None:
        return FONT_TYPES.get(self.font.suffix.lower()) if self.font else None


HINT = " — 대안: conf/branding.env (소스 폴더) 의 값을 고치거나 파일을 치우고 다시 시작하세요 (형식: conf/branding.env.example)"


def from_env(env, raise_error) -> Branding:
    """env 에서 읽어 검사한다. raise_error 는 기동을 막는 예외 클래스 (config.ConfigError). 메시지 끝에 대안을 붙인다."""
    def error(msg: str) -> Exception:
        return raise_error(msg + HINT)

    def image(key: str, types: dict[str, str], max_bytes: int = LOGO_MAX_BYTES) -> Path | None:
        raw = (env.get(key) or "").strip()
        if not raw:
            return None
        path = Path(raw).expanduser()
        if not path.is_absolute():
            raise error(f"{key} 는 절대 경로여야 합니다: {raw}")
        if path.suffix.lower() not in types:
            raise error(f"{key} 는 {' · '.join(sorted(types))} 파일이어야 합니다: {path}")
        if not path.is_file():
            raise error(f"{key} 파일이 없습니다: {path}")
        if path.stat().st_size > max_bytes:
            raise error(f"{key} 파일이 {max_bytes // 1024}KB 를 넘습니다: {path}")
        return path.resolve()

    name = " ".join((env.get("WIKI_BRAND_NAME") or "").split()) or None
    if name and len(name) > NAME_MAX:
        raise error(f"WIKI_BRAND_NAME 은 {NAME_MAX}자 이하여야 합니다 (지금 {len(name)}자).")
    return Branding(name=name, logo=image("WIKI_BRAND_LOGO", LOGO_TYPES), favicon=image("WIKI_BRAND_FAVICON", FAVICON_TYPES),
                    font=image("WIKI_BRAND_FONT", FONT_TYPES, FONT_MAX_BYTES))
