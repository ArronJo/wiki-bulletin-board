import { Node } from "@tiptap/core";
import type { Editor, JSONContent } from "@tiptap/core";
import { NodeSelection, Plugin, PluginKey, TextSelection } from "@tiptap/pm/state";
import type { Node as PMNode } from "@tiptap/pm/model";
import { clientMessages } from "@/lib/api";

// 이미지 줄 (imageRow). 이미지는 기본으로 가로로 놓인다 — 이미지를 고른 채 넣으면 같은 줄 그 옆에,
// 이미지를 고른 채 Enter 를 누르면 줄 아래에 빈 문단이 생겨 거기서 넣으면 새 줄(세로)이 된다.
// 폭이 모자라면 화면이 다음 줄로 넘긴다. 서버가 안의 종류 · 장 수를 다시 거른다 (backend/app/content.py imageRow · policy.py IMAGE_ROW_MAX).

/** 서버 값(backend/app/policy.py IMAGE_ROW_MAX)의 안내용 사본 */
export const IMAGE_ROW_MAX = 12;
/** 이미지 사이 간격(px) — globals.css .wiki-image-row gap 과 같게 둔다 */
const ROW_GAP = 12;
const MIN_WIDTH = 48;

export const ImageRow = Node.create({
  name: "imageRow",
  group: "block",
  content: "image+",
  draggable: true,
  parseHTML() {
    return [{ tag: "div[data-image-row]" }];
  },
  renderHTML() {
    return ["div", { "data-image-row": "", class: "wiki-image-row" }, 0];
  },
  // 빈 이미지(src 없음) 정리. 줄은 '이미지 1장 이상' 이라 마지막 이미지를 지우면 편집기가 규칙을 맞추려고 빈 이미지를
  // 채워 넣는다 — 서버가 'image.src 값이 허용되지 않습니다' 로 저장을 거부했다 (2026-11-21 실제 발생, 1번 페이지 초안).
  // 문서가 바뀔 때마다(공동 초안을 처음 불러올 때 포함) 빈 이미지를 지우고, 빈 이미지뿐인 줄은 줄째 지운다.
  addProseMirrorPlugins() {
    return [
      new Plugin({
        key: new PluginKey("imageRowCleanup"),
        appendTransaction: (trs, _old, state) => {
          if (!trs.some((t) => t.docChanged)) return null;
          const ranges: [number, number][] = [];
          state.doc.descendants((node, pos) => {
            if (node.type.name === "imageRow") {
              const kept = node.content.content.filter(hasSrc);
              if (!kept.length) {
                ranges.push([pos, pos + node.nodeSize]);
              } else if (kept.length !== node.childCount) {
                node.forEach((c, off) => {
                  if (!hasSrc(c)) ranges.push([pos + 1 + off, pos + 1 + off + c.nodeSize]);
                });
              }
              return false;
            }
            if (node.type.name === "image" && !hasSrc(node)) ranges.push([pos, pos + node.nodeSize]);
            return true;
          });
          if (!ranges.length) return null;
          const tr = state.tr;
          for (const [from, to] of ranges.reverse()) tr.delete(from, to); // 뒤에서부터 — 앞 위치가 밀리지 않게
          return tr.setMeta("addToHistory", false);
        },
      }),
    ];
  },
  addKeyboardShortcuts() {
    return {
      // 이미지를 고른 채 Enter → 그 줄(따로 있는 이미지면 그 이미지) 아래에 빈 문단, 커서는 거기로
      Enter: ({ editor }) => {
        const { state } = editor;
        const sel = state.selection;
        if (!(sel instanceof NodeSelection) || sel.node.type.name !== "image") return false;
        const $pos = state.doc.resolve(sel.from);
        const after = $pos.parent.type.name === "imageRow" ? $pos.after($pos.depth) : sel.to;
        return editor
          .chain()
          .command(({ tr }) => {
            tr.insert(after, state.schema.nodes.paragraph.create());
            tr.setSelection(TextSelection.create(tr.doc, after + 1));
            return true;
          })
          .scrollIntoView()
          .run();
      },
    };
  },
});

export type NewImage = { src: string; alt: string; naturalWidth: number };

/** 저장할 수 있는 이미지인가 — 서버 규칙(backend/app/content.py _IMAGE_SRC)과 같다 */
export const IMAGE_SRC_RE = /^\/api\/images\/[A-Za-z0-9_-]{16,64}\.(png|jpg|gif|webp)$/;
/** 첨부 파일 주소 — 서버 짝 backend/app/content.py _FILE_SRC */
export const FILE_SRC_RE = /^\/api\/images\/[A-Za-z0-9_-]{16,64}\.bin$/;
const INTERNAL_TLDS = new Set(["localhost", "local", "internal", "intranet", "lan", "corp", "home", "test", "invalid", "example"]);

/** 외부 이미지 주소인가 (FR-150) — 서버 규칙(backend/app/content.py _external_image)의 안내용 사본. 판정은 서버가 한다 */
export function isExternalImageUrl(src: string): boolean {
  if (src.length > 2048 || /[\s\\\u0000-\u001f\u007f]/.test(src) || !/^https:\/\//i.test(src)) return false;
  try {
    const u = new URL(src);
    const host = u.hostname.toLowerCase().replace(/\.$/, "");
    const last = host.split(".").pop() ?? "";
    return !u.username && !u.password && (u.port === "" || u.port === "443") && host.includes(".") && !host.includes(":")
      && !INTERNAL_TLDS.has(last) && !/^\d+$/.test(last) && !last.startsWith("0x");
  } catch {
    return false;
  }
}

function hasSrc(n: PMNode): boolean {
  return typeof n.attrs.src === "string" && n.attrs.src !== "";
}

/** 저장 직전 거르기 — 서버가 받지 않는 이미지(주소 없음 · 형식 다름)를 빼고, 비는 줄은 줄째 뺀다. 뺀 수를 함께 돌려준다 */
export function dropUnsavableImages(doc: JSONContent): { doc: JSONContent; dropped: number } {
  let dropped = 0;
  const walk = (n: JSONContent): JSONContent | null => {
    if (n.type === "image" && !(typeof n.attrs?.src === "string" && (IMAGE_SRC_RE.test(n.attrs.src) || isExternalImageUrl(n.attrs.src)))) {
      dropped += 1;
      return null;
    }
    if (n.type === "fileAttachment" && !(typeof n.attrs?.src === "string" && FILE_SRC_RE.test(n.attrs.src))) {
      dropped += 1; // 주소가 없거나 틀린 첨부 파일 칸 — 서버가 받지 않는다
      return null;
    }
    if (!n.content) return n;
    const content = n.content.map(walk).filter((c): c is JSONContent => c !== null);
    if (n.type === "imageRow" && !content.length) return null;
    return { ...n, content };
  };
  return { doc: walk(doc) ?? { type: "doc", content: [{ type: "paragraph" }] }, dropped };
}

/** 본문 폭을 n 장으로 나눈 한 장의 폭 */
function shareWidth(editor: Editor, n: number): number {
  const dom = editor.view.dom as HTMLElement;
  const style = getComputedStyle(dom);
  const inner = dom.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
  return Math.max(MIN_WIDTH, Math.floor((inner - ROW_GAP * (n - 1)) / n));
}

/**
 * 이미지를 넣는다 (가로 기본).
 * - pos 를 주면(끌어놓기) 그 자리. 줄 안이면 그 줄에 끼우고, 아니면 새 줄
 * - 고른 것이 줄 안 이미지면 → 그 뒤에 이어 붙인다
 * - 고른 것이 따로 있는 이미지(예전 본문)면 → 그 이미지와 한 줄로 묶는다
 * - 아니면 → 커서 자리에 새 줄
 * 같은 줄 이미지는 한 줄에 들어가게 폭을 맞춘다 (더 좁은 것은 그대로, 원본보다 키우지 않는다).
 * 넣은 뒤 마지막 이미지를 골라 둔다 — 다음 이미지가 그 옆에 붙고, Enter 로 아래 줄로 내려간다.
 * 돌려주는 값: 넣지 못한 이유 (없으면 null)
 */
export function insertImages(editor: Editor, images: NewImage[], pos?: number): string | null {
  if (!images.length) return null;
  const { state } = editor;
  const { schema } = state;
  const rowType = schema.nodes.imageRow;
  const imageType = schema.nodes.image;

  // 기존 줄 · 끼울 자리 찾기
  let rowFrom: number | null = null; // 바꿀 범위 (기존 줄 또는 따로 있는 이미지)
  let rowTo = 0;
  let before: PMNode[] = [];
  const after: PMNode[] = [];
  const sel = state.selection;
  if (pos !== undefined) {
    const $p = state.doc.resolve(pos);
    if ($p.parent.type === rowType) {
      const row = $p.parent;
      rowFrom = $p.before($p.depth);
      rowTo = rowFrom + row.nodeSize;
      const idx = $p.index($p.depth);
      row.forEach((c, _o, i) => (i < idx ? before : after).push(c));
    }
  } else if (sel instanceof NodeSelection && sel.node.type === imageType) {
    const $p = state.doc.resolve(sel.from);
    if ($p.parent.type === rowType) {
      const row = $p.parent;
      rowFrom = $p.before($p.depth);
      rowTo = rowFrom + row.nodeSize;
      const idx = $p.index($p.depth);
      row.forEach((c, _o, i) => (i <= idx ? before : after).push(c));
    } else {
      rowFrom = sel.from;
      rowTo = sel.to;
      before = [sel.node];
    }
  }

  const total = before.length + images.length + after.length;
  if (total > IMAGE_ROW_MAX) return clientMessages().editor.imageRow.tooMany.replace("{max}", String(IMAGE_ROW_MAX));
  const share = shareWidth(editor, total);
  const fit = (n: PMNode) => {
    const w = n.attrs.width as number | null;
    return w && w <= share ? n : imageType.create({ ...n.attrs, width: share });
  };
  const fresh = images.map((im) => imageType.create({ src: im.src, alt: im.alt, width: Math.max(MIN_WIDTH, Math.min(im.naturalWidth || share, share)) }));
  const row = rowType.create(null, [...before.map(fit), ...fresh, ...after.map(fit)]);

  return editor
    .chain()
    .focus()
    .command(({ tr }) => {
      if (rowFrom !== null) {
        tr.replaceWith(rowFrom, rowTo, row);
      } else {
        // 빈 문단에 넣으면 그 문단을 줄로 바꾼다. 글이 있는 문단이면 그 자리에서 나눠 넣는다
        const at = pos ?? tr.selection.to;
        const $at = tr.doc.resolve(at);
        if ($at.parent.type.name === "paragraph" && $at.parent.content.size === 0 && $at.depth > 0) {
          tr.replaceWith($at.before($at.depth), $at.after($at.depth), row);
        } else {
          if (pos !== undefined) tr.setSelection(TextSelection.create(tr.doc, pos));
          tr.replaceSelectionWith(row, false);
        }
      }
      // 넣은 줄을 찾아(같은 노드 객체) 마지막으로 넣은 이미지를 고른다
      let start = -1;
      tr.doc.descendants((n, p) => {
        if (start >= 0) return false;
        if (n === row) {
          start = p;
          return false;
        }
        return true;
      });
      const rowNode = start >= 0 ? tr.doc.nodeAt(start) : null;
      if (rowNode?.type === rowType) {
        let off = start + 1;
        for (let i = 0; i < before.length + fresh.length - 1; i++) off += rowNode.child(i).nodeSize;
        tr.setSelection(NodeSelection.create(tr.doc, off));
      }
      return true;
    })
    .scrollIntoView()
    .run()
    ? null
    : clientMessages().editor.imageRow.insertFailed;
}
