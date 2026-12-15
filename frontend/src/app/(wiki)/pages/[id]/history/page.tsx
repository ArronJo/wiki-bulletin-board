"use client";

import { WikiLink } from "@/components/WikiLink";
import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { api, ApiError } from "@/lib/api";
import { formatKst, type HistoryPage } from "@/lib/types";
import { Breadcrumb } from "@/components/PageHeader";

// 버전 이력 목록 (FR-32, docs/design/06 §4-6)

type Row = { version_no: number; title: string; created_at: string; created_by_name: string; source_author?: string | null; restored_from: number | null };

export default function History() {
  const t = useTranslations("pages");
  const tc = useTranslations("common");
  const { id } = useParams<{ id: string }>();
  const [data, setData] = useState<{ id: string; page?: HistoryPage; versions?: Row[]; error?: string } | null>(null);
  const cur = data?.id === id ? data : null;

  useEffect(() => {
    api<{ page: HistoryPage; versions: Row[] }>(`/api/pages/${id}/versions`)
      .then((r) => setData({ id, ...r }))
      .catch((e) => setData({ id, error: e instanceof ApiError ? e.message : t("loadFailed") }));
  }, [id, t]);

  if (cur?.error) return <p className="p-8 text-slate-600">{cur.error}</p>;
  if (!cur?.page || !cur.versions) return <p className="p-8 text-slate-400">{tc("loading")}</p>;
  const page = cur.page;

  return (
    <div className="mx-auto max-w-4xl px-10 py-6">
      <Breadcrumb page={page} />
      <h1 className="mt-4 text-2xl font-bold text-slate-900">{t("history.title")}</h1>
      <table className="mt-6 w-full text-sm">
        <thead>
          <tr className="border-b border-slate-200 text-left text-slate-500">
            <th className="py-2 pr-4 font-medium">{t("history.version")}</th>
            <th className="py-2 pr-4 font-medium">{t("history.pageTitle")}</th>
            <th className="py-2 pr-4 font-medium">{t("history.savedBy")}</th>
            <th className="py-2 font-medium">{t("history.time")}</th>
          </tr>
        </thead>
        <tbody>
          {cur.versions.map((v) => (
            <tr key={v.version_no} className="border-b border-slate-100 hover:bg-slate-50">
              <td className="py-2 pr-4">
                <WikiLink href={`/pages/${page.id}/history/${v.version_no}`} className="font-medium text-blue-700 hover:underline">
                  v{v.version_no}
                </WikiLink>
                {v.version_no === page.version_no && <span className="ml-2 rounded bg-blue-50 px-1.5 py-0.5 text-xs text-blue-800">{t("history.current")}</span>}
              </td>
              <td className="py-2 pr-4 text-slate-800">
                {v.title}
                {v.restored_from !== null && <span className="ml-2 text-xs text-slate-500">{t("history.restoredFrom", { no: v.restored_from })}</span>}
              </td>
              <td className="py-2 pr-4 text-slate-700">
                {v.created_by_name}
                {v.source_author && <span className="ml-1.5 text-xs text-slate-500" title={t("sourceAuthorTitle")}>{t("history.source", { name: v.source_author })}</span>}
              </td>
              <td className="py-2 text-slate-600">{formatKst(v.created_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
