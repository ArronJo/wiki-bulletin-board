"""위키 아이콘(파비콘)을 만든다 — 파란 바탕에 흰 W. 한 번 만들어 저장소에 넣는다 (빌드 때 돌지 않음).

사용 (저장소 루트에서, Pillow 가 있는 운영 가상환경으로):
    backend/.venv/bin/python -I frontend/scripts/make-icons.py

만드는 파일 (frontend/src/app/ — Next.js 가 <link rel="icon"> 을 알아서 붙인다):
    icon.svg        최신 브라우저용 (크기 무관)
    favicon.ico     16 · 32 · 48 px (옛 브라우저 · 북마크)
    apple-icon.png  180 px (iOS 홈 화면. 바탕을 꽉 채운다 — iOS 가 모서리를 깎는다)

글꼴을 쓰지 않고 선으로 그린다 — 폰트가 없는 망분리 환경에서도 같은 모양이다.
모든 크기가 아래 좌표 하나에서 나온다 (64 × 64 격자).
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parents[1] / "src" / "app"
PUBLIC = Path(__file__).resolve().parents[1] / "public"
GRID = 64
BLUE = "#1d4ed8"   # 화면의 주 버튼 색 (Tailwind blue-700)
WHITE = "#ffffff"
RADIUS = 14        # 바탕 모서리
W_POINTS = [(14, 20), (23, 45), (32, 26), (41, 45), (50, 20)]
STROKE = 7


def svg() -> str:
    pts = " ".join(f"{x},{y}" for x, y in W_POINTS)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {GRID} {GRID}">'
        f'<rect width="{GRID}" height="{GRID}" rx="{RADIUS}" fill="{BLUE}"/>'
        f'<polyline points="{pts}" fill="none" stroke="{WHITE}" stroke-width="{STROKE}" '
        f'stroke-linecap="round" stroke-linejoin="round"/></svg>\n'
    )


def raster(size: int, rounded: bool = True) -> Image.Image:
    """크게 그린 뒤 줄여 가장자리를 부드럽게 한다."""
    k = 16
    big = GRID * k
    im = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    if rounded:
        d.rounded_rectangle([0, 0, big - 1, big - 1], radius=RADIUS * k, fill=BLUE)
    else:
        d.rectangle([0, 0, big - 1, big - 1], fill=BLUE)
    pts = [(x * k, y * k) for x, y in W_POINTS]
    w = STROKE * k
    d.line(pts, fill=WHITE, width=w, joint="curve")
    for x, y in (pts[0], pts[-1]):  # 둥근 끝
        d.ellipse([x - w / 2, y - w / 2, x + w / 2, y + w / 2], fill=WHITE)
    return im.resize((size, size), Image.LANCZOS)


def main() -> None:
    # icon.svg · favicon.ico 는 public/ 에 둔다 — app/ 에 두면 파일 규칙이 layout 의 icons(회사 파비콘, FR-164)를 덮는다
    (PUBLIC / "icon.svg").write_text(svg(), encoding="utf-8")
    raster(48).save(PUBLIC / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
    raster(180, rounded=False).convert("RGB").save(OUT / "apple-icon.png")
    for f in (PUBLIC / "icon.svg", PUBLIC / "favicon.ico", OUT / "apple-icon.png"):
        print(f"{f}  {f.stat().st_size} bytes")


if __name__ == "__main__":
    main()
