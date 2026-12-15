"use client";

import { EditorContent, useEditor, type JSONContent } from "@tiptap/react";
import { useEffect, type MouseEvent } from "react";
import { isAllowedHref, wikiExtensions } from "@/lib/extensions";

// 본문 보기 — 편집과 같은 확장으로 읽기 전용 렌더링. 본문은 저장 때 서버가 검사한 것만 온다 (NFR-05).
// 링크: 위키 내부 경로는 같은 창(onNavigate), 외부 주소는 새 창.
export function RichContent({
  content,
  pageId,
  onNavigate,
}: {
  content: JSONContent;
  pageId: number | null;
  onNavigate: (href: string) => void;
}) {
  const editor = useEditor({
    extensions: wikiExtensions({ pageId }),
    content,
    editable: false,
    immediatelyRender: false,
    editorProps: { attributes: { class: "wiki-content" } },
  }, [pageId]);

  useEffect(() => {
    if (editor && !editor.isDestroyed) editor.commands.setContent(content, { emitUpdate: false });
  }, [editor, content]);

  function onClick(e: MouseEvent) {
    const a = (e.target as HTMLElement).closest("a");
    if (!a) return;
    const href = a.getAttribute("href") ?? "";
    e.preventDefault();
    if (!isAllowedHref(href)) return;
    if (href.startsWith("/")) onNavigate(href);
    else window.open(href, "_blank", "noopener,noreferrer");
  }

  return (
    <div onClick={onClick}>
      <EditorContent editor={editor} />
    </div>
  );
}
