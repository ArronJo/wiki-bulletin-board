import { mergeAttributes, Node, type Editor, type JSONContent } from "@tiptap/react";
import { NodeRange } from "@tiptap/pm/model";
import { TextSelection } from "@tiptap/pm/state";
import { findWrapping } from "@tiptap/pm/transform";
import { clientMessages } from "@/lib/api";

// 메모 블록 (일반 · 중요 · 경고 · 위험 · 팁, FR-151). 종류 목록의 서버 짝: backend/app/policy.py CALLOUT_KINDS
// 저장은 종류(kind)와 안의 내용뿐이다. 이름표 · 색은 그릴 때 아래 표에서 정한다.
// 이름표(label)는 읽을 때마다 지금 화면 언어로 꺼낸다 (messages/{ko,en}/editor.json callout.kinds)

export const CALLOUT_KINDS = {
  info: { get label() { return clientMessages().editor.callout.kinds.info; }, mark: "ⓘ", bg: "#eff6ff", line: "#2563eb", text: "#1e40af", word: "EFF6FF" },
  important: { get label() { return clientMessages().editor.callout.kinds.important; }, mark: "★", bg: "#f5f3ff", line: "#7c3aed", text: "#5b21b6", word: "F5F3FF" },
  warning: { get label() { return clientMessages().editor.callout.kinds.warning; }, mark: "⚠", bg: "#fffbeb", line: "#d97706", text: "#92400e", word: "FFFBEB" },
  danger: { get label() { return clientMessages().editor.callout.kinds.danger; }, mark: "⛔", bg: "#fef2f2", line: "#dc2626", text: "#991b1b", word: "FEF2F2" },
  tip: { get label() { return clientMessages().editor.callout.kinds.tip; }, mark: "✓", bg: "#f0fdf4", line: "#16a34a", text: "#166534", word: "F0FDF4" },
} as const;

export type CalloutKind = keyof typeof CALLOUT_KINDS;
export const CALLOUT_KIND_LIST = Object.keys(CALLOUT_KINDS) as CalloutKind[];

export function calloutKind(v: unknown): CalloutKind {
  return typeof v === "string" && v in CALLOUT_KINDS ? (v as CalloutKind) : "info";
}

// 내보낸 HTML · PDF 에도 같은 모양이 나오게 하는 규칙 (화면은 globals.css 의 같은 규칙)
export const CALLOUT_CSS = `
.wiki-callout { margin: 1em 0; padding: .75em 1em; border-left: 4px solid var(--callout-line); border-radius: 4px; background: var(--callout-bg); break-inside: avoid-page; }
.wiki-callout::before { content: attr(data-label); display: block; margin-bottom: .25em; font-size: .875em; font-weight: 700; color: var(--callout-text); }
.wiki-callout > :first-child { margin-top: 0; } .wiki-callout > :last-child { margin-bottom: 0; }`;

export const Callout = Node.create({
  name: "callout",
  // 기본 키(우선순위 100)보다 먼저 Enter · Backspace 를 받는다. 문단(1000)보다는 낮아야 빈 블록의 기본값이 문단으로 남는다
  priority: 101,
  group: "block",
  // 메모 안에 메모는 넣지 않는다. 서버도 같은 목록으로 거른다 (content.py CALLOUT_CHILDREN)
  content: "(paragraph | heading | bulletList | orderedList | blockquote | codeBlock | table | image | imageRow | horizontalRule)+",
  defining: true,

  addAttributes() {
    return {
      kind: {
        default: "info",
        parseHTML: (el) => calloutKind(el.getAttribute("data-callout")),
        renderHTML: (attrs) => ({ "data-callout": calloutKind(attrs.kind) }),
      },
    };
  },

  parseHTML() {
    return [{ tag: "div[data-callout]" }];
  },

  renderHTML({ node, HTMLAttributes }) {
    const k = CALLOUT_KINDS[calloutKind(node.attrs.kind)];
    return [
      "div",
      mergeAttributes(HTMLAttributes, {
        class: "wiki-callout",
        role: "note",
        "aria-label": k.label,
        "data-label": `${k.mark} ${k.label}`,
        style: `--callout-bg:${k.bg};--callout-line:${k.line};--callout-text:${k.text}`,
      }),
      0,
    ];
  },

  addKeyboardShortcuts() {
    return {
      // 메모 끝의 빈 줄에서 Enter → 빈 줄을 메모 밖으로 빼고 그 줄로 나간다
      Enter: ({ editor }) => {
        const { state, view } = editor;
        const { $from, empty } = state.selection;
        if (!empty || $from.depth < 1 || $from.parent.type.name !== "paragraph" || $from.parent.content.size) return false;
        const d = $from.depth - 1;
        const box = $from.node(d);
        if (box.type.name !== "callout" || $from.index(d) !== box.childCount - 1) return false;
        if (box.childCount === 1) return editor.commands.lift("callout");
        const tr = state.tr.delete($from.before(), $from.after());
        const at = tr.mapping.map($from.after(d));
        tr.insert(at, state.schema.nodes.paragraph.create());
        view.dispatch(tr.setSelection(TextSelection.create(tr.doc, at + 1)).scrollIntoView());
        return true;
      },
      // 메모 첫 줄 맨 앞에서 Backspace → 메모만 벗긴다 (내용은 남는다)
      Backspace: ({ editor }) => {
        const { $from, empty } = editor.state.selection;
        if (!empty || $from.parentOffset !== 0 || $from.depth < 1) return false;
        const d = $from.depth - 1;
        if ($from.node(d).type.name !== "callout" || $from.index(d) !== 0) return false;
        return editor.commands.lift("callout");
      },
    };
  },
});

/** 고른 내용을 메모로 감싼다. 목록 항목 안이면 그 목록 전체를 감싼다 (항목의 첫 문단만 따로 감쌀 수 없다) */
export function wrapInCallout(editor: Editor, kind: CalloutKind = "info"): boolean {
  if (editor.chain().focus().wrapIn("callout", { kind }).run()) return true;
  const { state, view } = editor;
  const { $from } = state.selection;
  const type = state.schema.nodes.callout;
  for (let d = $from.depth; d > 0; d--) {
    const name = $from.node(d).type.name;
    if (name !== "bulletList" && name !== "orderedList") continue;
    const range = new NodeRange(state.doc.resolve($from.before(d)), state.doc.resolve($from.after(d)), d - 1);
    const wrapping = findWrapping(range, type, { kind });
    if (wrapping) {
      view.dispatch(state.tr.wrap(range, wrapping).scrollIntoView());
      editor.commands.focus();
      return true;
    }
  }
  return false;
}

/** Markdown 에는 메모가 없다 — 이름표를 굵게 쓴 인용으로 바꾼다 */
export function calloutsToQuotes(node: JSONContent): JSONContent {
  const content = node.content?.map(calloutsToQuotes);
  if (node.type !== "callout") return content ? { ...node, content } : node;
  const label = CALLOUT_KINDS[calloutKind(node.attrs?.kind)].label;
  return {
    type: "blockquote",
    content: [{ type: "paragraph", content: [{ type: "text", text: label, marks: [{ type: "bold" }] }] }, ...(content ?? [])],
  };
}
