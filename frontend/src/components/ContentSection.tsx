"use client";

import { useId, useState, type ReactNode } from "react";
import { FileText } from "lucide-react";
import { useTranslations } from "next-intl";
import { CreateMenu } from "@/components/CreateMenu";

// 스페이스 왼쪽 메뉴의 '콘텐츠' 묶음 (FR-160) — 페이지 이름 찾기 · 페이지 트리를 이 안에 둔다.
// 오른쪽 '+' 는 만들기 메뉴(CreateMenu — 새 페이지 · 업로드 페이지). 페이지 트리 줄의 '+' 와 같은 메뉴다.
// 읽기 전용 스페이스(남의 개인 스페이스)에서는 '+' 를 두지 않는다.

type Props = { canCreate: boolean; onNewPage: () => void; onMdUpload: () => void; children: ReactNode };

export function ContentSection({ canCreate, onNewPage, onMdUpload, children }: Props) {
  const t = useTranslations("editor.contentSection");
  const [open, setOpen] = useState(true);
  const bodyId = useId();

  return (
    <section aria-label={t("label")} className="flex min-h-0 flex-1 flex-col">
      <div className="relative flex items-center gap-1 px-3 pb-1 pt-2">
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          aria-controls={bodyId}
          className="flex min-w-0 flex-1 items-center gap-1.5 rounded px-1 py-1 text-left text-sm font-semibold text-slate-700 hover:bg-slate-100 hover:text-slate-900"
        >
          <FileText size={16} strokeWidth={2.25} aria-hidden className="shrink-0 text-slate-500" />
          {t("label")}
        </button>
        {canCreate && (
          <CreateMenu
            label={t("create")}
            where={t("where")}
            onNewPage={onNewPage}
            onMdUpload={onMdUpload}
            className={(o) => `flex h-6 w-6 shrink-0 items-center justify-center rounded ${o ? "bg-blue-100 text-blue-900" : "text-slate-500 hover:bg-slate-100 hover:text-slate-800"}`}
          />
        )}
      </div>
      <div id={bodyId} hidden={!open} className="min-h-0 flex-1 overflow-auto pb-6 pl-2">
        {children}
      </div>
    </section>
  );
}
