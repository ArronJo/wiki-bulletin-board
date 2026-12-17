"use client";

import { useCallback, useEffect, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { api, ApiError } from "@/lib/api";
import { formatKst } from "@/lib/types";
import { formatBytes, type WikiFile } from "@/lib/files";
import { useShell } from "@/components/WikiShell";
import { WikiLink } from "@/components/WikiLink";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { ErrorText } from "@/components/ui";
import { FileThumb } from "@/components/files/parts";
import { FileDownloadFlow } from "@/components/files/FileDownloadFlow";
import { FileDeleteDialog } from "@/components/files/FileDeleteDialog";

// 관리 — 파일 관리 (FR-167). owner 이상. 남의 개인 스페이스 파일은 서버가 뺀다 (backend/app/files_api.py)
type Status = "active" | "deleted" | "all";
type ListResult = {
  files: WikiFile[];
  next_before_id: number | null;
  totals: { active: number; deleted: number; active_bytes: number };
  retention_days: number;
  reason_max: number;
};
const TABS: Status[] = ["active", "deleted", "all"];

function query(status: Status, q: string, beforeId?: number): string {
  const p = new URLSearchParams({ status });
  if (q.trim()) p.set("q", q.trim());
  if (beforeId) p.set("before_id", String(beforeId));
  return p.toString();
}

export default function AdminFiles() {
  const { me } = useShell();
  const t = useTranslations("admin");
  const tf = useTranslations("pages.files");
  const tc = useTranslations("common");
  const locale = useLocale();
  const isAdmin = me.role !== "member";
  const [status, setStatus] = useState<Status>("active");
  const [q, setQ] = useState("");
  const [applied, setApplied] = useState("");
  const [data, setData] = useState<ListResult | null>(null);
  const [rows, setRows] = useState<WikiFile[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(isAdmin);
  const [downloading, setDownloading] = useState<WikiFile | null>(null);
  const [deleting, setDeleting] = useState<WikiFile | null>(null);
  const [restoring, setRestoring] = useState<WikiFile | null>(null);
  const [restoreBusy, setRestoreBusy] = useState(false);

  // 응답이 온 뒤에만 화면 상태를 바꾼다 (첫 불러오기는 effect 안에서 부른다)
  const fetchPage = useCallback(async (s: Status, text: string, beforeId?: number) => {
    try {
      const r = await api<ListResult>(`/api/admin/files?${query(s, text, beforeId)}`, { fresh: true });
      setData(r);
      setRows((prev) => (beforeId ? [...prev, ...r.files] : r.files));
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("loadFailed"));
    } finally {
      setBusy(false);
    }
  }, [t]);

  function load(s: Status, text: string, beforeId?: number) {
    setBusy(true);
    fetchPage(s, text, beforeId);
  }

  useEffect(() => {
    if (!isAdmin) return;
    api<ListResult>(`/api/admin/files?${query("active", "")}`)
      .then((r) => {
        setData(r);
        setRows(r.files);
      })
      .catch((e) => setError(e instanceof ApiError ? e.message : t("loadFailed")))
      .finally(() => setBusy(false));
  }, [isAdmin, t]);

  async function restore(f: WikiFile) {
    setRestoreBusy(true);
    try {
      await api(`/api/admin/files/${f.id}/restore`, { method: "POST" });
      load(status, applied);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("files.restoreFailed"));
    } finally {
      setRestoreBusy(false);
      setRestoring(null);
    }
  }

  if (!isAdmin) return <p className="p-8 text-slate-600">{t("files.adminOnly")}</p>;

  return (
    <article className="mx-auto max-w-7xl px-8 py-6">
      <h1 className="text-3xl font-bold text-slate-900">{t("files.title")}</h1>
      <p className="mt-2 text-sm text-slate-600">{t("files.intro")}</p>
      {data && <p className="mt-2 text-xs text-slate-500">{t("files.retention", { days: data.retention_days })}</p>}

      <div className="mt-4 flex flex-wrap items-center gap-3">
        <div role="tablist" aria-label={t("files.col.status")} className="inline-flex rounded-md border border-slate-200 bg-slate-50 p-0.5 text-sm">
          {TABS.map((s) => (
            <button
              key={s}
              type="button"
              role="tab"
              aria-selected={status === s}
              onClick={() => {
                if (s === status) return;
                setStatus(s);
                load(s, applied);
              }}
              className={`rounded px-3 py-1.5 ${status === s ? "bg-white font-semibold text-slate-900 shadow-sm" : "text-slate-600 hover:text-slate-900"}`}
            >
              {t(`files.tabs.${s}`)}
            </button>
          ))}
        </div>
        <form
          className="flex items-center gap-2 text-sm"
          onSubmit={(e) => {
            e.preventDefault();
            setApplied(q);
            load(status, q);
          }}
        >
          <input
            type="search"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder={t("files.searchLabel")}
            aria-label={t("files.searchLabel")}
            maxLength={100}
            className="h-9 w-64 rounded border border-slate-300 px-2"
          />
          <button type="submit" disabled={busy} className="h-9 rounded bg-blue-700 px-4 font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
            {t("files.search")}
          </button>
        </form>
        {data && (
          <p className="ml-auto text-sm text-slate-600">
            {t("files.totals", { active: data.totals.active, deleted: data.totals.deleted, size: formatBytes(data.totals.active_bytes, locale) })}
          </p>
        )}
      </div>

      <div className="mt-3">
        <ErrorText>{error}</ErrorText>
      </div>
      <table className="mt-3 w-full text-sm">
        <thead>
          <tr className="border-b border-slate-200 text-left text-xs text-slate-500">
            <th className="py-2 pr-2 font-medium">{t("files.col.thumb")}</th>
            <th className="py-2 pr-2 font-medium">{t("files.col.name")}</th>
            <th className="py-2 pr-2 font-medium">{t("files.col.space")}</th>
            <th className="py-2 pr-2 font-medium">{t("files.col.page")}</th>
            <th className="py-2 pr-2 font-medium">{t("files.col.size")}</th>
            <th className="py-2 pr-2 font-medium">{t("files.col.uploader")}</th>
            <th className="py-2 pr-2 font-medium">{t("files.col.uploadedAt")}</th>
            <th className="py-2 pr-2 font-medium">{t("files.col.status")}</th>
            <th className="py-2 font-medium"><span className="sr-only">{t("files.col.actions")}</span></th>
          </tr>
        </thead>
        <tbody>
          {rows.map((f) => (
            <tr key={f.id} className={`border-b border-slate-100 align-top ${f.deleted_at ? "bg-slate-50" : ""}`}>
              <td className="py-2 pr-2"><FileThumb src={f.url} alt={f.name} mime={f.mime_type} /></td>
              <td className="max-w-[14rem] break-all py-2 pr-2 text-slate-800">{f.name}</td>
              <td className="py-2 pr-2 text-slate-600">{f.project_name}</td>
              <td className="max-w-[14rem] py-2 pr-2">
                {/* 휴지통의 페이지는 휴지통 보기 화면으로 */}
                <WikiLink href={f.page_deleted ? `/admin/trash/${f.page_id}` : `/pages/${f.page_id}`} className="break-words text-blue-700 hover:underline">
                  {f.page_title}
                </WikiLink>
                {f.page_deleted && <span className="ml-1 rounded bg-amber-100 px-1.5 py-0.5 text-xs text-amber-900">{t("files.pageInTrash")}</span>}
              </td>
              <td className="whitespace-nowrap py-2 pr-2 text-slate-600">{formatBytes(f.size, locale)}</td>
              <td className="py-2 pr-2 text-slate-600">{f.uploaded_by_name ?? "—"}</td>
              <td className="whitespace-nowrap py-2 pr-2 text-xs text-slate-600">{formatKst(f.uploaded_at)}</td>
              <td className="py-2 pr-2 text-xs">
                {f.deleted_at ? (
                  <div className="space-y-0.5 text-slate-600">
                    <span className="inline-block rounded-full bg-red-100 px-2 py-0.5 font-semibold text-red-800 ring-1 ring-red-200">{t("files.status.deleted")}</span>
                    <p>{t("files.deletedBy", { name: f.deleted_by_name ?? "—", time: formatKst(f.deleted_at) })}</p>
                    {f.delete_reason && <p className="break-words">{t("files.reason", { reason: f.delete_reason })}</p>}
                    {f.purge_at && <p className="text-red-700">{t("files.purgeAt", { time: formatKst(f.purge_at) })}</p>}
                  </div>
                ) : (
                  <span className="inline-block rounded-full bg-emerald-50 px-2 py-0.5 font-medium text-emerald-800 ring-1 ring-emerald-200">{t("files.status.active")}</span>
                )}
              </td>
              <td className="whitespace-nowrap py-2 text-right">
                <button type="button" onClick={() => setDownloading(f)} className="rounded border border-slate-300 px-2 py-1 text-xs text-slate-700 hover:bg-slate-50">
                  {tf("download.action")}
                </button>
                {f.deleted_at ? (
                  <button type="button" onClick={() => setRestoring(f)} className="ml-1 rounded border border-slate-300 px-2 py-1 text-xs text-blue-700 hover:bg-blue-50">
                    {t("files.restore")}
                  </button>
                ) : (
                  <button type="button" onClick={() => setDeleting(f)} className="ml-1 rounded px-2 py-1 text-xs text-red-700 hover:bg-red-50">
                    {tc("delete")}
                  </button>
                )}
              </td>
            </tr>
          ))}
          {!busy && rows.length === 0 && (
            <tr>
              <td colSpan={9} className="py-6 text-center text-slate-500">{t("files.empty")}</td>
            </tr>
          )}
        </tbody>
      </table>
      {busy && rows.length === 0 && <p className="mt-4 text-center text-sm text-slate-400">{tc("loading")}</p>}
      {data?.next_before_id && (
        <div className="mt-4 text-center">
          <button type="button" onClick={() => load(status, applied, data.next_before_id ?? undefined)} disabled={busy} className="rounded border border-slate-300 px-4 py-2 text-sm text-slate-700 hover:bg-slate-100 disabled:opacity-50">
            {busy ? tc("loading") : t("files.more")}
          </button>
        </div>
      )}

      {downloading && data && (
        <FileDownloadFlow fileId={downloading.id} fileName={downloading.name} reasonMax={data.reason_max} onClose={() => setDownloading(null)} />
      )}
      {deleting && data && (
        <FileDeleteDialog
          fileId={deleting.id}
          fileName={deleting.name}
          reasonMax={data.reason_max}
          retentionDays={data.retention_days}
          onCancel={() => setDeleting(null)}
          onDeleted={() => {
            setDeleting(null);
            load(status, applied);
          }}
        />
      )}
      {restoring && (
        <ConfirmDialog
          title={t("files.restoreTitle")}
          confirmLabel={t("files.restore")}
          busy={restoreBusy}
          onCancel={() => setRestoring(null)}
          onConfirm={() => restore(restoring)}
        >
          {t("files.restoreBody", { name: restoring.name })}
        </ConfirmDialog>
      )}
    </article>
  );
}
