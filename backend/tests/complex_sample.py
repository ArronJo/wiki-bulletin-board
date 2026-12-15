"""복잡한 프로젝트 샘플 — 프로젝트 내보내기 · 가져오기 시험용 (test_project_io_complex.py · tools/bench_project_io.py).

편집기가 허용하는 요소(content.py NODES · MARKS)를 모두 쓰고, JSONL 한 줄에 담기 까다로운 글자를 일부러 넣는다.
- 이미지: PNG · JPEG · GIF(움직이는 것) · WebP, 큰 이미지(잡음이라 압축이 거의 안 됨), 너비 지정, 표 칸 안 이미지
- 링크: 같은 프로젝트 페이지(/pages/N, /pages/N/history), 다른 프로젝트 페이지, 외부 URL(쿼리 · 조각), 파일 URL(.pdf · .xlsx)
- 표: 머리 행 · 칸 합치기(colspan · rowspan) · 칸 너비 · 칸 안 목록 · 칸 안 코드
- 글자: 줄 구분자 U+2028 · 문단 구분자 U+2029 · NEL U+0085 · 탭 · 백슬래시 · 따옴표 · HTML 태그 · 이모지(합성 포함) ·
       오른쪽→왼쪽 글자 · 폭 없는 공백 · 결합 문자 · NUL
"""

from __future__ import annotations

import io
import random

from PIL import Image

TRICKY = ("줄 구분자 문단 구분자 NEL\u0085문자 탭\t백슬래시\\ 따옴표\"' <script>alert(1)</script> "
          "이모지😀👨‍👩‍👧 히브리어 עברית 폭없는공백​결합é 漢字 끝")
NUL_TEXT = "NUL\u0000문자"


def _img(fmt: str, size: tuple[int, int], noise: bool = False, frames: int = 1) -> bytes:
    rnd = random.Random(size[0] * 7 + frames)
    def one(i: int) -> Image.Image:
        if noise:
            return Image.frombytes("RGB", size, rnd.randbytes(size[0] * size[1] * 3))
        return Image.new("RGB", size, ((40 * i) % 256, 120, 200))
    buf = io.BytesIO()
    if frames > 1:
        imgs = [one(i).convert("P") for i in range(frames)]
        imgs[0].save(buf, "GIF", save_all=True, append_images=imgs[1:], duration=100, loop=0)
    else:
        one(0).save(buf, fmt)
    return buf.getvalue()


IMAGES = [
    ("small.png", "image/png", lambda: _img("PNG", (40, 30))),
    ("photo.jpg", "image/jpeg", lambda: _img("JPEG", (800, 600), noise=True)),
    ("anim.gif", "image/gif", lambda: _img("GIF", (64, 64), frames=6)),
    ("pic.webp", "image/webp", lambda: _img("WEBP", (300, 200))),
    ("big-noise.png", "image/png", lambda: _img("PNG", (1400, 1000), noise=True)),  # 약 4MB, 압축 안 됨
]


def t(text: str, *marks: dict) -> dict:
    return {"type": "text", "text": text, **({"marks": list(marks)} if marks else {})}


def link(href: str) -> dict:
    return {"type": "link", "attrs": {"href": href}}


def para(*content: dict) -> dict:
    return {"type": "paragraph", "content": list(content)} if content else {"type": "paragraph"}


def body_for(i: int, page_ids: list[int], img_srcs: list[str], other_project_page: int | None, filler: int = 0) -> dict:
    """i 번째 페이지 본문. page_ids — 같은 프로젝트 페이지들(링크용), filler — 덧붙일 문단 수(크기 시험)."""
    near = page_ids[(i + 1) % len(page_ids)] if page_ids else None
    far = page_ids[(i * 7 + 3) % len(page_ids)] if page_ids else None
    cell = lambda *c, **a: {"type": "tableCell", "content": list(c), **({"attrs": a} if a else {})}  # noqa: E731
    head = lambda *c, **a: {"type": "tableHeader", "content": list(c), **({"attrs": a} if a else {})}  # noqa: E731
    content: list[dict] = [
        {"type": "heading", "attrs": {"level": 1}, "content": [t(f"제목 {i}")]},
        para(t("굵게", {"type": "bold"}), t(" 기울임", {"type": "italic"}), t(" 밑줄", {"type": "underline"}),
             t(" 취소", {"type": "strike"}), t(" 코드", {"type": "code"}), t(" 모두", {"type": "bold"}, {"type": "italic"}, {"type": "underline"})),
        para(t(TRICKY)),
        {"type": "heading", "attrs": {"level": 2}, "content": [t("링크")]},
        {"type": "bulletList", "content": [
            {"type": "listItem", "content": [para(t("가까운 페이지", link(f"/pages/{near}")))]} if near else {"type": "listItem", "content": [para(t("없음"))]},
            {"type": "listItem", "content": [para(t("먼 페이지 이력", link(f"/pages/{far}/history")))]} if far else {"type": "listItem", "content": [para(t("없음"))]},
            {"type": "listItem", "content": [para(t("외부 URL", link("https://example.com/a/b?x=1&y=한글#조각")))]},
            {"type": "listItem", "content": [para(t("파일 링크 PDF", link("https://files.example.com/docs/보고서 2026.pdf".replace(" ", "%20"))))]},
            {"type": "listItem", "content": [para(t("파일 링크 XLSX", link("https://files.example.com/data/sheet.xlsx")))]},
            *([{"type": "listItem", "content": [para(t("다른 프로젝트 페이지", link(f"/pages/{other_project_page}")))]}]
              if other_project_page else []),
        ]},
        {"type": "orderedList", "attrs": {"start": 3}, "content": [
            {"type": "listItem", "content": [para(t("셋")), {"type": "bulletList", "content": [
                {"type": "listItem", "content": [para(t("안쪽")), {"type": "orderedList", "content": [
                    {"type": "listItem", "content": [para(t("더 안쪽"))]}]}]}]}]},
            {"type": "listItem", "content": [para(t("넷"))]},
        ]},
        {"type": "blockquote", "content": [para(t("인용 ")), {"type": "bulletList", "content": [
            {"type": "listItem", "content": [para(t("인용 안 목록"))]}]}]},
        {"type": "codeBlock", "attrs": {"language": "python"},
         "content": [t('def f(x):\n\treturn "\\n" + \'\\\\\' + x  # 백슬래시 · 탭 · 따옴표\n')]},
        {"type": "horizontalRule"},
        para(t("줄"), {"type": "hardBreak"}, t("바꿈")),
        {"type": "table", "content": [
            {"type": "tableRow", "content": [head(para(t("항목")), colwidth=[120]), head(para(t("값")), colspan=2, colwidth=[100, 80])]},
            {"type": "tableRow", "content": [cell(para(t("합친 행")), rowspan=2),
                                             cell({"type": "bulletList", "content": [{"type": "listItem", "content": [para(t("칸 안 목록"))]}]}),
                                             cell({"type": "codeBlock", "content": [t("x = 1")]})]},
            {"type": "tableRow", "content": [cell(para(t("칸 링크", link(f"/pages/{near}")) if near else t("칸"))),
                                             cell(para(t("빈칸 옆")))]},
        ]},
        {"type": "childPages"},
    ]
    if img_srcs:
        src = img_srcs[i % len(img_srcs)]
        content.append({"type": "image", "attrs": {"src": src, "alt": f"그림 {i} — {TRICKY[:10]}", "title": "제목\"따옴표", "width": 320}})
        content[-3]["content"][1]["content"][1]["content"].append({"type": "image", "attrs": {"src": img_srcs[(i + 1) % len(img_srcs)]}})
    for k in range(filler):
        content.append(para(t(f"채움 문단 {k}: " + "가나다라마바사아자차카타파하 " * 20)))
    return {"type": "doc", "content": content}


def build(client, project_name: str, n_pages: int = 30, depth: int = 5, versions: int = 3, filler: int = 0,
          images: bool = True, other_project_page: int | None = None, with_nul: bool = False) -> dict:
    """프로젝트를 만들고 페이지 · 버전 · 이미지를 채운다. 결과 요약을 돌려준다."""
    pid = client.post("/api/projects", json={"name": project_name}).json()["id"]
    ids: list[int] = []
    for i in range(n_pages):
        parent = None if i == 0 or i % depth == 0 else ids[i - 1]  # depth 마다 새 가지 — 깊이 depth 의 사슬들
        r = client.post("/api/pages", json={"title": f"페이지 {i:04d} · {project_name}", "parent_id": parent, "project_id": pid})
        assert r.status_code == 200, r.text
        ids.append(r.json()["id"])
    srcs: list[str] = []
    if images:
        for k, (name, mime, make) in enumerate(IMAGES):
            r = client.post(f"/api/pages/{ids[k % len(ids)]}/images", files={"file": (name, make(), mime)})
            assert r.status_code == 200, r.text
            srcs.append(r.json()["url"])
    for i, page in enumerate(ids):
        for v in range(versions):
            p = client.get(f"/api/pages/{page}").json()
            body = body_for(i + v, ids, srcs, other_project_page, filler)
            if with_nul and i == 1:
                body["content"].append(para(t(NUL_TEXT)))
            r = client.put(f"/api/pages/{page}", json={"base_version_no": p["version_no"],
                                                       "title": f"페이지 {i:04d} · {project_name}" + (f" (판 {v})" if v else ""),
                                                       "body": body})
            assert r.status_code == 200, r.text
    # 되돌리기 하나 (restored_from 이 옮겨지는지)
    p = client.get(f"/api/pages/{ids[0]}").json()
    r = client.post(f"/api/pages/{ids[0]}/versions/2/restore", json={"base_version_no": p["version_no"]})
    assert r.status_code == 200, r.text
    return {"project_id": pid, "page_ids": ids, "image_srcs": srcs}
