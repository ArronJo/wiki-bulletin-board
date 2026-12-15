import { getMarkRange, type Editor } from "@tiptap/react";
import { Fragment, type Node as PMNode } from "@tiptap/pm/model";
import { NodeSelection, TextSelection, type Transaction } from "@tiptap/pm/state";

// 링크 보기 방식 바꾸기 (FR-144-1) — URL 글자 · 인라인(아이콘 + 제목) · 카드(제목 · 설명 · 이미지).
// 세 가지 모두 본문에는 주소만 저장한다. 바꿀 때 주소 말고 다른 것(링크에 걸린 다른 글자)은 남기지 않는다.

export type LinkView = "url" | "inline" | "card";
export type CurrentLink = { view: LinkView; href: string; from: number; to: number };

const WEB = /^https?:\/\//i;

/** 커서 · 선택이 가리키는 바깥 링크. 위키 안 페이지 링크 · 글자를 길게 고른 상태면 null */
export function currentLink(editor: Editor): CurrentLink | null {
  const { selection } = editor.state;
  if (selection instanceof NodeSelection) {
    const n = selection.node;
    if (n.type.name === "linkCard" || n.type.name === "linkInline") {
      // 함께 편집 중인 초안 · 붙여넣은 HTML 은 저장 전이라 서버 검사를 거치지 않았다 — http(s) 가 아니면 메뉴(열기)를 띄우지 않는다
      if (!WEB.test(String(n.attrs.href ?? ""))) return null;
      return { view: n.type.name === "linkCard" ? "card" : "inline", href: String(n.attrs.href ?? ""), from: selection.from, to: selection.to };
    }
    return null;
  }
  if (!selection.empty) return null;
  const type = editor.schema.marks.link;
  const range = getMarkRange(selection.$from, type);
  if (!range) return null;
  let href = "";
  editor.state.doc.nodesBetween(range.from, range.to, (n) => {
    const m = n.marks.find((x) => x.type === type);
    if (m && !href) href = String(m.attrs.href ?? "");
  });
  return WEB.test(href) ? { view: "url", href, from: range.from, to: range.to } : null;
}

/** 카드(블록)를 지금 커서 자리에 둔다. 목록 · 표 칸 안이면 그 안(커서가 있는 문단 바로 뒤)에.
 *  커서가 있는 문단이 비어 있고 그 자리에 블록이 올 수 있으면 문단을 카드로 바꾼다 */
export function placeCard(tr: Transaction, card: PMNode): void {
  const $p = tr.selection.$from;
  let d = $p.depth;
  while (d > 0 && !$p.node(d).isTextblock) d--;
  if (d === 0) {
    tr.insert($p.pos, card);
    return;
  }
  const para = $p.node(d);
  const parent = $p.node(d - 1);
  const index = $p.index(d - 1);
  const one = Fragment.from(card);
  if (para.content.size === 0 && parent.canReplace(index, index + 1, one)) {
    tr.replaceWith($p.before(d), $p.after(d), card);
  } else if (parent.canReplace(index + 1, index + 1, one)) {
    tr.insert($p.after(d), card);
  } else {
    tr.insert($p.after(1), card); // 그 자리에 블록이 올 수 없으면 맨 바깥 블록 뒤
  }
}

/** 주소 하나를 카드로 넣는다 (붙여넣기 · 링크 창) */
export function insertCard(editor: Editor, href: string): void {
  editor
    .chain()
    .focus()
    .command(({ tr, state }) => {
      placeCard(tr, state.schema.nodes.linkCard.create({ href }));
      return true;
    })
    .run();
}

/** 보기 방식을 바꾼다 */
export function setLinkView(editor: Editor, cur: CurrentLink, to: LinkView): void {
  if (cur.view === to) return;
  const { schema } = editor.state;
  const text = () => schema.text(cur.href, [schema.marks.link.create({ href: cur.href, target: "_blank" })]);
  const inline = () => schema.nodes.linkInline.create({ href: cur.href });
  editor
    .chain()
    .focus()
    .command(({ tr }) => {
      if (to === "card") {
        tr.delete(cur.from, cur.to);
        tr.setSelection(TextSelection.near(tr.doc.resolve(tr.mapping.map(cur.from))));
        placeCard(tr, schema.nodes.linkCard.create({ href: cur.href }));
        return true;
      }
      const piece = to === "url" ? text() : inline();
      // 바꾼 뒤 커서는 그 링크 바로 뒤 글자 자리에 — 이어서 치거나 Enter 로 다음 줄(목록 항목)로 갈 수 있게
      const caretAt = (pos: number) => tr.setSelection(TextSelection.create(tr.doc, pos));
      if (cur.view !== "card") {
        tr.replaceWith(cur.from, cur.to, piece);
        caretAt(cur.from + piece.nodeSize);
        return true;
      }
      // 카드(블록) → 글줄. 목록 항목 안이면 그 항목의 글줄 끝에 이어 붙인다. 아니면 그 자리에 새 문단으로
      const $at = tr.doc.resolve(cur.from);
      const prev = $at.index() > 0 ? $at.parent.child($at.index() - 1) : null;
      if ($at.parent.type.name === "listItem" && prev?.type.name === "paragraph") {
        const gap = prev.textContent.length > 0 && !/\s$/.test(prev.textContent) ? [schema.text(" ")] : [];
        tr.delete(cur.from, cur.to);
        tr.insert(cur.from - 1, [...gap, piece]);
        caretAt(cur.from - 1 + gap.length + piece.nodeSize);
      } else {
        tr.replaceWith(cur.from, cur.to, schema.nodes.paragraph.create(null, piece));
        caretAt(cur.from + 1 + piece.nodeSize);
      }
      return true;
    })
    .run();
}
