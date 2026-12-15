"""PWA 앱 아이콘 PNG 를 만든다 — frontend/public/icon.svg 와 같은 그림 (파란 둥근 네모 + 흰 W).

    backend/.venv/bin/python scripts/lib/pwa-icons.py

산출물 (frontend/public/):
  pwa-192.png · pwa-512.png      — 보통 아이콘 (둥근 네모)
  pwa-maskable-512.png           — 마스크용 (바탕을 꽉 채우고 그림을 가운데 80% 안에). 운영체제가 모양을 잘라 쓴다
icon.svg 를 바꾸면 아래 좌표 · 색도 같이 바꾸고 다시 실행한다.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

BLUE = (0x1D, 0x4E, 0xD8, 255)
WHITE = (255, 255, 255, 255)
POINTS = [(14, 20), (23, 45), (32, 26), (41, 45), (50, 20)]  # icon.svg 의 polyline (64 단위)
STROKE = 7
OUT = Path(__file__).resolve().parents[2] / "frontend" / "public"  # scripts/lib/ 에서 두 단계 위가 프로젝트
SS = 4  # 크게 그린 뒤 줄여 가장자리를 매끄럽게


def draw(size: int, maskable: bool) -> Image.Image:
    big = size * SS
    im = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    if maskable:
        d.rectangle((0, 0, big, big), fill=BLUE)
        scale, off = big * 0.8 / 64, big * 0.1  # 안전 영역 80%
    else:
        d.rounded_rectangle((0, 0, big - 1, big - 1), radius=round(14 / 64 * big), fill=BLUE)
        scale, off = big / 64, 0.0
    pts = [(off + x * scale, off + y * scale) for x, y in POINTS]
    w = round(STROKE * scale)
    d.line(pts, fill=WHITE, width=w, joint="curve")
    for x, y in (pts[0], pts[-1]):  # 둥근 끝 (stroke-linecap="round")
        d.ellipse((x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill=WHITE)
    return im.resize((size, size), Image.LANCZOS)


def main() -> None:
    for name, size, maskable in (("pwa-192.png", 192, False), ("pwa-512.png", 512, False),
                                 ("pwa-maskable-512.png", 512, True)):
        path = OUT / name
        draw(size, maskable).save(path, "PNG", optimize=True)
        print(f"{path} ({size}x{size}{', maskable' if maskable else ''})")


if __name__ == "__main__":
    main()
