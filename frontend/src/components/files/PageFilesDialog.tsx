"use client";

import { useCallback, useEffect, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { api, ApiError } from "@/lib/api";
import { formatKst } from "@/lib/types";
import { formatBytes, type WikiFile } from "@/lib/files";
import { Modal } from "@/components/Modal";
import { ErrorText } from "@/components/ui";
import { FileThumb } from "@/components/files/parts";
import { FileDownloadFlow } from "@/components/files/FileDownloadFlow";
import { FileDeleteDialog } from "@/components/files/FileDeleteDialog";

// 페이지 '...' 메뉴 → 파일 보기 (FR-167). 이 페이지에 올린 파일 (삭제한 것은 빼고 개수만)
type Result = { files: WikiFile[]; deleted_count: number; can_delete: boolean; reason_max: number };

export function PageFilesDialog({ pageId, onClose }: { pageId: number; onClose: () => void }) {
  const t = useTranslations("pages.files");
  const tc = useTranslations("common");
  const locale = useLocale();
  const [data, setData] = useState<Result | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [downloading, setDownloading] = useState<WikiFile | null>(null);
  const [deleting, setDeleting] = useState<WikiFile | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await api<Result>(`/api/pages/${pageId}/files`, { fresh: true }));
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("loadFailed"));
    }
  }, [pageId, t]);

  useEffect(() => {
    api<Result>(`/api/pages/${pageId}/files`)
      .then(setData)
      .catch((e) => setError(e instanceof ApiError ? e.message : t("loadFailed")));
  }, [pageId, t]);

  return (
    <>
    <Modal title={t("dialogTitle")} onClose={onClose} size="lg">
      <div className="space-y-3">
        <ErrorText>{error}</ErrorText>
        {!data && !error && <p className="text-sm text-slate-400">{tc("loading")}</p>}
        {data && data.files.length === 0 && <p className="text-sm text-slate-500">{t("empty")}</p>}
        {data && data.files.length > 0 && (
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-slate-200 text-left text-xs text-slate-500">
                <th className="py-2 pr-2 font-medium">{t("col.thumb")}</th>
                <th className="py-2 pr-2 font-medium">{t("col.name")}</th>
                <th className="py-2 pr-2 font-medium">{t("col.size")}</th>
                <th className="py-2 pr-2 font-medium">{t("col.uploader")}</th>
                <th className="py-2 pr-2 font-medium">{t("col.uploadedAt")}</th>
                <th className="py-2 font-medium"><span className="sr-only">{t("col.actions")}</span></th>
              </tr>
            </thead>
            <tbody>
              {data.files.map((f) => (
                <tr key={f.id} className="border-b border-slate-100 align-middle">
                  <td className="py-2 pr-2"><FileThumb src={f.url} alt={f.name} mime={f.mime_type} /></td>
                  <td className="max-w-[12rem] break-all py-2 pr-2 text-slate-800">{f.name}</td>
                  <td className="whitespace-nowrap py-2 pr-2 text-slate-600">{formatBytes(f.size, locale)}</td>
                  <td className="py-2 pr-2 text-slate-600">{f.uploaded_by_name ?? "—"}</td>
                  <td className="whitespace-nowrap py-2 pr-2 text-xs text-slate-600">{formatKst(f.uploaded_at)}</td>
                  <td className="whitespace-nowrap py-2 text-right">
                    <button type="button" onClick={() => setDownloading(f)} className="rounded border border-slate-300 px-2 py-1 text-xs text-slate-700 hover:bg-slate-50">
                      {t("download.action")}
                    </button>
                    {data.can_delete && (
                      <button type="button" onClick={() => setDeleting(f)} className="ml-1 rounded px-2 py-1 text-xs text-red-700 hover:bg-red-50">
                        {tc("delete")}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {data && data.deleted_count > 0 && <p className="text-xs text-slate-500">{t("deletedNote", { count: data.deleted_count })}</p>}
        <div className="flex justify-end pt-1">
          <button type="button" onClick={onClose} className="rounded px-4 py-2 text-sm text-slate-700 hover:bg-slate-100">{tc("close")}</button>
        </div>
      </div>
    </Modal>
      {downloading && data && (
        <FileDownloadFlow fileId={downloading.id} fileName={downloading.name} reasonMax={data.reason_max} onClose={() => setDownloading(null)} />
      )}
      {deleting && data && (
        <FileDeleteDialog
          fileId={deleting.id}
          fileName={deleting.name}
          reasonMax={data.reason_max}
          onCancel={() => setDeleting(null)}
          onDeleted={() => {
            setDeleting(null);
            load();
          }}
        />
      )}
    </>
  );
}
