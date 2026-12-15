"use client";

import { WikiLink } from "@/components/WikiLink";
import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { useTranslations } from "next-intl";
import type { JSONContent } from "@tiptap/react";
import { api, ApiError } from "@/lib/api";
import { formatKst } from "@/lib/types";
import { useShell } from "@/components/WikiShell";
import { RichContent } from "@/components/RichContent";

// 관리 — 휴지통 페이지 보기 (읽기 전용)
type Trashed = { id: number; title: string; body: JSONContent; author: { name: string }; deleted_at: string };

export default function TrashedPage() {
  const { pageId } = useParams<{ pageId: string }>();
  const { navigate } = useShell();
  const t = useTranslations("admin");
  const tc = useTranslations("common");
  const [data, setData] = useState<{ id: string; page?: Trashed; error?: string } | null>(null);
  const cur = data?.id === pageId ? data : null;

  useEffect(() => {
    api<Trashed>(`/api/admin/trash/pages/${pageId}`)
      .then((page) => setData({ id: pageId, page }))
      .catch((e) => setData({ id: pageId, error: e instanceof ApiError ? e.message : t("loadFailed") }));
  }, [pageId, t]);

  if (cur?.error) return <p className="p-8 text-slate-600">{cur.error}</p>;
  if (!cur?.page) return <p className="p-8 text-slate-400">{tc("loading")}</p>;
  const p = cur.page;

  return (
    <article className="mx-auto max-w-4xl px-10 py-6">
      <div className="rounded border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-900">
        {t("trash.pageBanner", { time: formatKst(p.deleted_at) })}
        <WikiLink href="/admin/trash" className="ml-3 text-blue-700 hover:underline">
          {t("trash.backToTrash")}
        </WikiLink>
      </div>
      <h1 className="mt-4 text-3xl font-bold text-slate-900">{p.title}</h1>
      <p className="mt-2 text-sm text-slate-500">{t("trash.author", { name: p.author.name })}</p>
      <hr className="my-6 border-slate-200" />
      <RichContent content={p.body} pageId={p.id} onNavigate={navigate} />
    </article>
  );
}
