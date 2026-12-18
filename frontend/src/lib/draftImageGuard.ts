import { Extension } from "@tiptap/core";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import { FILE_SRC_RE, IMAGE_SRC_RE, isExternalImageUrl } from "@/lib/imageRow";

// 공동 편집 초안의 이미지 주소 거르기 (2026-12-07 보안 점검 F31).
// 저장한 본문은 서버(backend/app/content.py)가 이미지 주소를 거르지만, 공동 편집 초안은 동기화 서버가 그대로 나른다.
// 편집 권한자가 개발자 도구로 초안에 사내 주소 이미지를 넣으면 함께 편집하는 사람의 브라우저가 그 주소로 요청했다.
// 그래서 문서가 바뀔 때마다(다른 사람의 변경 포함) 서버와 같은 규칙에 맞지 않는 주소를 그리기 전에 지운다.
// 지운 결과는 초안에도 반영되어 다른 화면에서도 사라진다. 이미지 노드는 주소 없는 빈 그림이 되고 저장 때 빠진다(dropUnsavableImages)
//
// 링크 · 코드 블록 속성도 같은 자리에서 거른다 (보안 점검 2차 F19 · F20). 링크의 class · title · rel 과 코드 블록의 language 는
// 그대로 HTML 속성(class)이 되어, 초안에 앱의 CSS 클래스(fixed inset-0 z-50 …)를 넣으면 다른 편집자의 화면을 가짜 창으로 덮을 수
// 있었다. 서버가 저장 때 남기는 것(content.py: 링크는 href · target, 코드 블록 언어는 _LANG)만 남긴다.
const key = new PluginKey("draftImageGuard");

/** 서버 content.py _LANG 과 같은 규칙 — 코드 블록 언어 이름 */
const CODE_LANG_RE = /^[A-Za-z0-9#+._-]{1,32}$/;
const LINK_REL = "noopener noreferrer nofollow"; // extensions.ts 의 link HTMLAttributes.rel 과 같다

function cleanLinkAttrs(attrs: Record<string, unknown>): Record<string, unknown> | null {
  const target = attrs.target === "_blank" ? "_blank" : null;
  const href = typeof attrs.href === "string" ? attrs.href : null; // 글자가 아닌 주소는 지운다 (6차 F20, 서버 _safe_href 와 같다)
  if ((attrs.class ?? null) === null && (attrs.title ?? null) === null && (attrs.rel ?? LINK_REL) === LINK_REL && (attrs.target ?? null) === target
      && href === (attrs.href ?? null)) {
    return null; // 이미 깨끗하다
  }
  return { ...attrs, href, class: null, title: null, rel: LINK_REL, target };
}

/** 정수이고 [lo, hi] 안이면 그대로, 아니면 fallback */
function intIn(v: unknown, lo: number, hi: number, fallback: number): number {
  return typeof v === "number" && Number.isInteger(v) && v >= lo && v <= hi ? v : fallback;
}

/** 표 칸 — 서버 규칙(content.py tableCell: colspan 1~64 · rowspan 1~1000 · colwidth 64개 이하 0<x<10000)과 같게 줄인다.
 *  공동 초안에 colspan 10억을 넣으면 다른 편집자의 편집 화면이 그만큼 돌다 멈췄다 (6차 F27) */
function cleanCellAttrs(attrs: Record<string, unknown>): Record<string, unknown> | null {
  const colspan = intIn(attrs.colspan, 1, 64, 1);
  const rowspan = intIn(attrs.rowspan, 1, 1000, 1);
  const cw = attrs.colwidth;
  const colwidth = cw == null || (Array.isArray(cw) && cw.length <= 64 && cw.every((x) => Number.isInteger(x) && x > 0 && x < 10000)) ? cw : null;
  if (colspan === attrs.colspan && rowspan === attrs.rowspan && colwidth === cw) return null;
  return { ...attrs, colspan, rowspan, colwidth };
}

function okImage(src: unknown): boolean {
  return typeof src === "string" && (IMAGE_SRC_RE.test(src) || isExternalImageUrl(src));
}

export const DraftImageGuard = Extension.create({
  name: "draftImageGuard",
  // 다른 확장(표의 fixTables 등)보다 먼저 고친다 — 표가 colspan 10억을 그대로 계산하기 전에 (6차 F27)
  priority: 1000,
  addProseMirrorPlugins() {
    return [
      new Plugin({
        key,
        appendTransaction(trs, _old, state) {
          if (!trs.some((t) => t.docChanged)) return null;
          const tr = state.tr;
          state.doc.descendants((node, pos) => {
            if (node.isText) {
              for (const mark of node.marks) {
                if (mark.type.name !== "link") continue;
                const clean = cleanLinkAttrs(mark.attrs);
                if (clean) {
                  tr.removeMark(pos, pos + node.nodeSize, mark);
                  tr.addMark(pos, pos + node.nodeSize, mark.type.create(clean));
                }
              }
              return false;
            }
            if ((node.type.name === "tableCell" || node.type.name === "tableHeader") && cleanCellAttrs(node.attrs)) {
              tr.setNodeMarkup(pos, undefined, cleanCellAttrs(node.attrs));
            } else if (node.type.name === "codeBlock" && node.attrs.language != null && !CODE_LANG_RE.test(String(node.attrs.language))) {
              tr.setNodeMarkup(pos, undefined, { ...node.attrs, language: null });
            } else if (node.type.name === "image" && node.attrs.src && !okImage(node.attrs.src)) {
              tr.setNodeMarkup(pos, undefined, { ...node.attrs, src: "" });
            } else if (node.type.name === "fileAttachment" && node.attrs.src && !FILE_SRC_RE.test(String(node.attrs.src))) {
              tr.setNodeMarkup(pos, undefined, { ...node.attrs, src: "" }); // 첨부 파일은 올린 파일만 (서버 규칙 _file_src)
            } else if (node.type.name === "googleMap") {
              // 지도 그림은 올린 파일만 (서버 규칙 _image_src). 주소 · 검색어는 글자만 — 객체를 넣어 편집 화면을 깨뜨렸다 (6차 F12)
              const { image, address, q } = node.attrs;
              const clean = {
                image: image && !IMAGE_SRC_RE.test(String(image)) ? null : image,
                address: address != null && typeof address !== "string" ? null : address,
                q: typeof q === "string" ? q : String(q ?? ""),
              };
              if (clean.image !== image || clean.address !== address || clean.q !== q) {
                tr.setNodeMarkup(pos, undefined, { ...node.attrs, ...clean });
              }
            }
            return true;
          });
          return tr.docChanged ? tr : null;
        },
      }),
    ];
  },
});
