"use client";

import type { Editor } from "@tiptap/react";
import { useEditorState } from "@tiptap/react";
import { BubbleMenu } from "@tiptap/react/menus";
import { ExternalLink } from "lucide-react";
import { useTranslations } from "next-intl";
import { currentLink, setLinkView, type LinkView } from "@/lib/linkView";

// 링크 보기 방식 메뉴 (FR-144-1, docs/design/06 §4-19). 편집 중 바깥 링크(URL 글자 · 인라인 · 카드)를 누르면 위에 뜬다.
// 고르는 메뉴라 바깥을 누르면 사라진다 (Tiptap BubbleMenu).

// 이름 · 설명은 messages/{ko,en}/editor.json linkMenu.<key> · linkMenu.<key>Hint
const VIEWS: { key: LinkView }[] = [{ key: "url" }, { key: "inline" }, { key: "card" }];

export function LinkMenu({ editor, previewOn }: { editor: Editor; previewOn: boolean }) {
  const t = useTranslations("editor.linkMenu");
  const cur = useEditorState({ editor, selector: ({ editor: e }) => (e ? currentLink(e) : null) });
  return (
    <BubbleMenu
      editor={editor}
      pluginKey="linkViewMenu"
      shouldShow={({ editor: e }) => e.isEditable && currentLink(e) !== null}
      options={{ placement: "top-start", offset: 6 }}
    >
      {cur && (
        <div role="menu" aria-label={t("label")} className="flex items-center gap-1 rounded-lg border border-slate-200 bg-white p-1 shadow-lg">
          {VIEWS.filter((v) => v.key === "url" || previewOn || v.key === cur.view).map((v) => (
            <button
              key={v.key}
              type="button"
              role="menuitemradio"
              aria-checked={cur.view === v.key}
              title={t(`${v.key}Hint`)}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => setLinkView(editor, cur, v.key)}
              className={`rounded px-2.5 py-1 text-xs font-medium ${cur.view === v.key ? "bg-blue-100 text-blue-900" : "text-slate-700 hover:bg-slate-100"}`}
            >
              {t(v.key)}
            </button>
          ))}
          <span className="mx-0.5 h-4 w-px bg-slate-200" aria-hidden />
          <button
            type="button"
            role="menuitem"
            title={cur.href}
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => {
              if (/^https?:\/\//i.test(cur.href)) window.open(cur.href, "_blank", "noopener,noreferrer");
            }}
            className="flex items-center gap-1 rounded px-2 py-1 text-xs text-slate-700 hover:bg-slate-100"
          >
            <ExternalLink size={12} strokeWidth={2.25} aria-hidden />
            {t("open")}
          </button>
        </div>
      )}
    </BubbleMenu>
  );
}
