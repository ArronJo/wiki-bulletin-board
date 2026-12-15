"use client";

import { mergeAttributes, Node, NodeViewWrapper, ReactNodeViewRenderer, type ReactNodeViewProps } from "@tiptap/react";
import { useShell } from "@/components/WikiShell";
import { useTranslations } from "next-intl";

// 본문에 넣는 "하위 페이지 목록" 블록 (FR-21-1, docs/design/06 §4-4).
// 본문에는 자리표시만 저장하고, 목록은 그릴 때마다 지금의 트리에서 뽑는다 — 하위가 바뀌어도 본문을 고칠 필요가 없다.
// 어느 페이지의 하위인지는 확장 옵션 pageId 로 받는다 (본문에 페이지 번호를 저장하지 않는다).

type Options = { pageId: number | null };

function ChildPagesView({ editor, extension, selected }: ReactNodeViewProps) {
  const t = useTranslations("editor.childPages");
  const { rows } = useShell();
  const pageId = (extension.options as Options).pageId;
  const children = rows
    .filter((r) => pageId !== null && r.parent_id === pageId)
    .sort((a, b) => a.position - b.position || a.id - b.id);
  // 편집 중에는 링크로 만들지 않는다 — 누르면 편집 화면을 떠나 버린다
  const linked = !editor.isEditable;

  return (
    <NodeViewWrapper
      data-child-pages=""
      contentEditable={false}
      className={`child-pages rounded border px-4 py-3 ${selected ? "border-blue-600" : "border-slate-200"}`}
    >
      <p className="text-sm font-semibold text-slate-600">{t("title")}</p>
      {children.length === 0 ? (
        <p className="mt-1 text-sm text-slate-400">{t("empty")}</p>
      ) : (
        <ul className="mt-1">
          {children.map((c) => (
            <li key={c.id}>{linked ? <a href={`/pages/${c.id}`}>{c.title}</a> : c.title}</li>
          ))}
        </ul>
      )}
    </NodeViewWrapper>
  );
}

export const ChildPages = Node.create<Options>({
  name: "childPages",
  group: "block",
  atom: true,
  selectable: true,
  draggable: true,
  addOptions() {
    return { pageId: null };
  },
  parseHTML() {
    return [{ tag: "div[data-child-pages]" }];
  },
  renderHTML({ HTMLAttributes }) {
    return ["div", mergeAttributes(HTMLAttributes, { "data-child-pages": "" })];
  },
  addNodeView() {
    return ReactNodeViewRenderer(ChildPagesView);
  },
});
