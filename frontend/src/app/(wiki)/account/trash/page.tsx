"use client";

import { useCallback, useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { api, ApiError } from "@/lib/api";
import { formatKst } from "@/lib/types";
import { useShell } from "@/components/WikiShell";
import { ConfirmDialog } from "@/components/ConfirmDialog";

// 내 휴지통 (2026-11-30 요청자 지시) — 내가 지운 묶음만 보고 되살린다. 관리자 휴지통(관리 ▾ → 휴지통)은 전체.
// 서버가 다시 판정한다: 묶음의 모든 페이지를 내가 지웠을 때만 · 제목 겹침 · 잠금 · 남의 개인 스페이스 (trash_api._restore)
type Batch = {
  batch: string;
  pages: { id: number; title: string; excerpt?: string }[];
  count: number;
  deleted_at: string;
  purge_at: string;
};

export default function MyTrash() {
  const { reloadTree } = useShell();
  const t = useTranslations("admin");
  const ts = useTranslations("shell.myTrash");
  const tc = useTranslations("common");
  const [data, setData] = useState<{ batches: Batch[]; retention_days: number } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [restoring, setRestoring] = useState<Batch | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setData(await api<{ batches: Batch[]; retention_days: number }>("/api/trash/mine"));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("loadFailed"));
    }
  }, [t]);

  useEffect(() => {
    api<{ batches: Batch[]; retention_days: number }>("/api/trash/mine")
      .then(setData)
      .catch((e) => setError(e instanceof ApiError ? e.message : t("loadFailed")));
  }, [t]);

  async function restore(b: Batch) {
    setBusy(true);
    setError(null);
    try {
      await api(`/api/trash/mine/${b.batch}/restore`, { method: "POST" });
      await Promise.all([load(), reloadTree()]);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("trash.restoreFailed"));
    } finally {
      setBusy(false);
      setRestoring(null);
    }
  }

  const batches = data?.batches ?? null;
  return (
    <div className="mx-auto max-w-5xl px-10 py-6">
      <h1 className="text-2xl font-bold text-slate-900">{ts("title")}</h1>
      <p className="mt-1 text-sm text-slate-600">{ts("intro", { days: data?.retention_days ?? 30 })}</p>
      {error && <p role="alert" className="mt-3 rounded bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      {batches === null && !error && <p className="mt-6 text-slate-400">{tc("loading")}</p>}
      {batches?.length === 0 && <p className="mt-6 text-slate-500">{ts("empty")}</p>}
      {batches && batches.length > 0 && (
        <table className="mt-6 w-full text-sm">
          <thead>
            <tr className="border-b border-slate-200 text-left text-slate-500">
              <th className="py-2 pr-4 font-medium">{t("trash.col.page")}</th>
              <th className="py-2 pr-4 font-medium">{t("trash.col.together")}</th>
              <th className="w-44 min-w-44 whitespace-nowrap py-2 pr-4 font-medium">{t("trash.col.deletedAt")}</th>
              <th className="w-44 min-w-44 whitespace-nowrap py-2 pr-4 font-medium">{t("trash.col.purgeAt")}</th>
              <th className="py-2" />
            </tr>
          </thead>
          <tbody>
            {batches.map((b) => (
              <tr key={b.batch} className="border-b border-slate-100">
                <td className="py-2 pr-4 align-top">
                  {/* 제목 + 본문 앞부분 3줄 (넘치면 '…') */}
                  {b.pages.map((p) => (
                    <div key={p.id} className="mb-1 last:mb-0">
                      <span className="font-medium text-slate-900">{p.title}</span>
                      {p.excerpt && <p className="mt-0.5 line-clamp-3 text-xs leading-5 text-slate-500">{p.excerpt}</p>}
                    </div>
                  ))}
                </td>
                <td className="whitespace-nowrap py-2 pr-4 align-top text-slate-700">{t("trash.count", { count: b.count })}</td>
                <td className="w-44 min-w-44 whitespace-nowrap py-2 pr-4 align-top tabular-nums text-slate-600">{formatKst(b.deleted_at)}</td>
                <td className="w-44 min-w-44 whitespace-nowrap py-2 pr-4 align-top tabular-nums text-slate-600">{formatKst(b.purge_at)}</td>
                <td className="py-2 text-right align-top">
                  <button type="button" onClick={() => setRestoring(b)} className="rounded border border-slate-300 px-3 py-1 text-sm hover:bg-slate-50">
                    {t("trash.restore")}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {restoring && (
        <ConfirmDialog
          title={t("trash.confirmTitle")}
          confirmLabel={t("trash.restore")}
          busy={busy}
          onCancel={() => setRestoring(null)}
          onConfirm={() => restore(restoring)}
        >
          {t("trash.confirmBody", { titles: restoring.pages.map((p) => p.title).join(", "), count: restoring.count })}
        </ConfirmDialog>
      )}
    </div>
  );
}
