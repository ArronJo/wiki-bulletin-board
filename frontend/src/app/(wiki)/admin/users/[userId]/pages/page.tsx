"use client";

import { WikiLink } from "@/components/WikiLink";
import { useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { api, ApiError } from "@/lib/api";
import { formatKst } from "@/lib/types";
import { useShell } from "@/components/WikiShell";
import { ConfirmDialog } from "@/components/ConfirmDialog";

// 관리 — 작성자별 글 찾기 · 일괄 삭제 (FR-86, docs/design/06 §4-8)
type Data = {
  user: { id: number; login_id: string; display_name: string; deleted: boolean };
  pages: { id: number; title: string; updated_at: string }[];
};

export default function AuthorPages() {
  const { userId } = useParams<{ userId: string }>();
  const { reloadTree } = useShell();
  const t = useTranslations("admin");
  const tc = useTranslations("common");
  const [data, setData] = useState<{ id: string; d?: Data; error?: string } | null>(null);
  const [checked, setChecked] = useState<Set<number>>(new Set());
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const cur = data?.id === userId ? data : null;

  const load = useCallback(async () => {
    try {
      const d = await api<Data>(`/api/admin/users/${userId}/pages`);
      setData({ id: userId, d });
    } catch (e) {
      setData({ id: userId, error: e instanceof ApiError ? e.message : t("loadFailed") });
    }
  }, [userId, t]);

  useEffect(() => {
    api<Data>(`/api/admin/users/${userId}/pages`)
      .then((d) => setData({ id: userId, d }))
      .catch((e) => setData({ id: userId, error: e instanceof ApiError ? e.message : t("loadFailed") }));
  }, [userId, t]);

  if (cur?.error) return <p className="p-8 text-slate-600">{cur.error}</p>;
  if (!cur?.d) return <p className="p-8 text-slate-400">{tc("loading")}</p>;
  const { user, pages } = cur.d;
  const all = pages.length > 0 && checked.size === pages.length;

  async function bulkDelete() {
    setBusy(true);
    try {
      const r = await api<{ deleted: number[] }>("/api/admin/pages/bulk-delete", { method: "POST", body: { page_ids: [...checked] } });
      setNotice(t("authorPages.moved", { count: r.deleted.length }));
      setChecked(new Set());
      await Promise.all([load(), reloadTree()]);
    } finally {
      setBusy(false);
      setConfirm(false);
    }
  }

  return (
    <div className="mx-auto max-w-4xl px-10 py-6">
      <WikiLink href="/admin/users" className="text-sm text-blue-700 hover:underline">
        {t("authorPages.back")}
      </WikiLink>
      <div className="mt-3 flex items-center gap-3">
        <h1 className="flex-1 text-2xl font-bold text-slate-900">
          {t.rich("authorPages.heading", {
            name: user.display_name,
            loginId: user.login_id,
            deletedMark: user.deleted ? t("authorPages.deletedMark") : "",
            muted: (c) => <span className="text-base font-normal text-slate-500">{c}</span>,
          })}
        </h1>
        <button
          type="button"
          disabled={checked.size === 0}
          onClick={() => setConfirm(true)}
          className="rounded bg-red-700 px-4 py-1.5 text-sm font-semibold text-white hover:bg-red-800 disabled:opacity-40"
        >
          {t("authorPages.deleteSelected", { count: checked.size })}
        </button>
      </div>
      {notice && <p role="status" className="mt-3 rounded bg-blue-50 px-3 py-2 text-sm text-blue-900">{notice}</p>}
      {pages.length === 0 ? (
        <p className="mt-6 text-slate-500">{t("authorPages.empty")}</p>
      ) : (
        <table className="mt-6 w-full text-sm">
          <thead>
            <tr className="border-b border-slate-200 text-left text-slate-500">
              <th className="w-8 py-2">
                <input
                  type="checkbox"
                  aria-label={t("authorPages.selectAll")}
                  checked={all}
                  onChange={() => setChecked(all ? new Set() : new Set(pages.map((p) => p.id)))}
                />
              </th>
              <th className="py-2 pr-4 font-medium">{t("authorPages.colTitle")}</th>
              <th className="py-2 font-medium">{t("authorPages.colUpdated")}</th>
            </tr>
          </thead>
          <tbody>
            {pages.map((p) => (
              <tr key={p.id} className="border-b border-slate-100">
                <td className="py-2">
                  <input
                    type="checkbox"
                    aria-label={t("authorPages.selectOne", { title: p.title })}
                    checked={checked.has(p.id)}
                    onChange={() =>
                      setChecked((prev) => {
                        const next = new Set(prev);
                        if (next.has(p.id)) next.delete(p.id);
                        else next.add(p.id);
                        return next;
                      })
                    }
                  />
                </td>
                <td className="py-2 pr-4">
                  <WikiLink href={`/pages/${p.id}`} className="text-blue-700 hover:underline">
                    {p.title}
                  </WikiLink>
                </td>
                <td className="py-2 text-slate-600">{formatKst(p.updated_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {confirm && (
        <ConfirmDialog title={t("authorPages.confirmTitle", { count: checked.size })} confirmLabel={tc("delete")} danger busy={busy} onCancel={() => setConfirm(false)} onConfirm={bulkDelete}>
          {t("authorPages.confirmBody")}
        </ConfirmDialog>
      )}
    </div>
  );
}
