"use client";

import { WikiLink } from "@/components/WikiLink";
import { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import type { JSONContent } from "@tiptap/react";
import { api, ApiError } from "@/lib/api";
import { formatKst, type HistoryPage } from "@/lib/types";
import { useShell } from "@/components/WikiShell";
import { Breadcrumb } from "@/components/PageHeader";
import { RichContent } from "@/components/RichContent";
import { ConfirmDialog } from "@/components/ConfirmDialog";

// 지난 버전 보기 · 되돌리기 (FR-32 · FR-33, docs/design/06 §4-6)
type Version = { page: HistoryPage; version_no: number; title: string; body: JSONContent; created_at: string; created_by_name: string };

export default function VersionView() {
  const t = useTranslations("pages");
  const tc = useTranslations("common");
  const { id, no } = useParams<{ id: string; no: string }>();
  const key = `${id}/${no}`;
  const router = useRouter();
  const { navigate, reloadTree } = useShell();
  const [data, setData] = useState<{ key: string; v?: Version; error?: string } | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const cur = data?.key === key ? data : null;

  useEffect(() => {
    api<Version>(`/api/pages/${id}/versions/${no}`)
      .then((v) => setData({ key, v }))
      .catch((e) => setData({ key, error: e instanceof ApiError ? e.message : t("loadFailed") }));
  }, [id, no, key, t]);

  if (cur?.error) return <p className="p-8 text-slate-600">{cur.error}</p>;
  if (!cur?.v) return <p className="p-8 text-slate-400">{tc("loading")}</p>;
  const v = cur.v;
  const isCurrent = v.version_no === v.page.version_no;

  async function restore() {
    setBusy(true);
    setActionError(null);
    try {
      await api(`/api/pages/${id}/versions/${no}/restore`, { method: "POST", body: { base_version_no: v.page.version_no } });
      await reloadTree();
      router.push(`/pages/${id}`);
    } catch (e) {
      setActionError(e instanceof ApiError ? e.message : t("versionView.restoreFailed"));
      setBusy(false);
      setConfirm(false);
    }
  }

  return (
    <article className="mx-auto max-w-4xl px-10 py-6">
      <Breadcrumb page={v.page} />
      <div className="mt-4 rounded border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
        v{v.version_no} · {formatKst(v.created_at)} · {v.created_by_name} — {isCurrent ? t("versionView.isCurrent") : t("versionView.isPast")}
        <span className="ml-3">
          <WikiLink href={`/pages/${id}/history`} className="text-blue-700 hover:underline">
            {t("versionView.backToHistory")}
          </WikiLink>
        </span>
      </div>
      {actionError && <p role="alert" className="mt-3 rounded bg-red-50 px-3 py-2 text-sm text-red-800">{actionError}</p>}
      <div className="mt-4 flex items-start gap-3">
        <h1 className="min-w-0 flex-1 break-words text-3xl font-bold text-slate-900">{v.title}</h1>
        {v.page.can_restore && !isCurrent && (
          <button type="button" onClick={() => setConfirm(true)} className="rounded border border-slate-300 px-4 py-1.5 text-sm text-slate-800 hover:bg-slate-50">
            {t("versionView.restoreButton")}
          </button>
        )}
      </div>
      <hr className="my-6 border-slate-200" />
      <RichContent content={v.body} pageId={v.page.id} onNavigate={navigate} />
      {confirm && (
        <ConfirmDialog title={t("versionView.confirmTitle", { no: v.version_no })} confirmLabel={t("versionView.confirmLabel")} busy={busy} onCancel={() => setConfirm(false)} onConfirm={restore}>
          {t("versionView.confirmBody", { no: v.version_no })}
        </ConfirmDialog>
      )}
    </article>
  );
}
