"use client";

import { useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Download, FileText, Paperclip, X } from "lucide-react";
import { ApiError, api } from "@/lib/api";
import { useCheckedUpload } from "@/components/CheckedUpload";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import type { TimelineFile } from "@/components/TimelineChart";

// 타임라인 일정에 붙인 문서 (2026-12-02 요청자 지시). 종류 판정 · 권한은 서버(backend/app/timeline_api.py · doc_types.py)가 한다.
// 내려받기는 서버가 attachment 로만 준다 — 브라우저 안에서 열리지 않는다

export type FileLimits = { accept: string; maxBytes: number; maxCount: number };

export function formatSize(n: number, locale: string): string {
  if (n < 1024) return `${n.toLocaleString(locale)} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toLocaleString(locale, { maximumFractionDigits: 0 })} KB`;
  return `${(n / 1024 / 1024).toLocaleString(locale, { maximumFractionDigits: 1 })} MB`;
}

/** base — 타임라인 하나의 API 주소 (`/api/projects/{스페이스}/timelines/{타임라인}`) */
export const fileUrl = (base: string, itemId: number, fileId: number) => `${base}/items/${itemId}/files/${fileId}`;

/** 한 개씩 올린다 — 진행 팝업에 '보내기 → 서버 검사 → 완료' 를 보인다 (useCheckedUpload). 실패한 것은 그 까닭을 모아 돌려준다 */
export async function uploadFiles(base: string, itemId: number, files: File[], limits: FileLimits,
  msg: { tooLarge: string; failed: (name: string, reason: string) => string }, upload: CheckedUploader): Promise<string[]> {
  const big = files.filter((f) => f.size > limits.maxBytes);
  const r = await upload(files.filter((f) => f.size <= limits.maxBytes), () => `${base}/items/${itemId}/files`, (f, reason) => msg.failed(f.name, reason));
  return [...big.map((f) => msg.failed(f.name, msg.tooLarge)), ...r.failed.map((x) => x.message)];
}

export type CheckedUploader = ReturnType<typeof useCheckedUpload>["upload"];

/** 고르기만 하는 칸 — 새 일정을 넣을 때 (일정이 만들어진 뒤 올린다) */
export function FilePicker({ files, setFiles, limits, disabled }: { files: File[]; setFiles: (f: File[]) => void; limits: FileLimits; disabled?: boolean }) {
  const t = useTranslations("pages.timeline.files");
  const locale = useLocale();
  const input = useRef<HTMLInputElement>(null);
  return (
    <div>
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" disabled={disabled} onClick={() => input.current?.click()} className="flex items-center gap-1.5 rounded border border-slate-300 px-3 py-1.5 text-sm text-slate-700 hover:bg-slate-50 disabled:opacity-50">
          <Paperclip size={14} aria-hidden />
          {t("pick")}
        </button>
        <span className="text-xs text-slate-500">{t("hint", { max: Math.round(limits.maxBytes / 1024 / 1024), count: limits.maxCount })}</span>
        <input
          ref={input}
          type="file"
          multiple
          hidden
          accept={limits.accept}
          onChange={(e) => {
            setFiles([...files, ...Array.from(e.target.files ?? [])].slice(0, limits.maxCount));
            e.target.value = "";
          }}
        />
      </div>
      {files.length > 0 && (
        <ul className="mt-2 space-y-1" aria-label={t("picked", { n: files.length })}>
          {files.map((f, i) => (
            <li key={`${f.name}-${i}`} className="flex items-center gap-2 text-sm text-slate-700">
              <FileText size={14} aria-hidden className="shrink-0 text-slate-400" />
              <span className="min-w-0 truncate">{f.name}</span>
              <span className="shrink-0 text-xs text-slate-400">{formatSize(f.size, locale)}</span>
              <button type="button" onClick={() => setFiles(files.filter((_, k) => k !== i))} aria-label={t("remove")} className="rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700">
                <X size={14} aria-hidden />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** 이미 붙은 문서 — 내려받기 · (고칠 수 있으면) 지우기 · 올리기 */
export function ItemFiles({ base, itemId, files, canEdit, limits, onChanged }: { base: string; itemId: number; files: TimelineFile[]; canEdit: boolean; limits: FileLimits; onChanged: () => Promise<unknown> }) {
  const t = useTranslations("pages.timeline.files");
  const locale = useLocale();
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const { upload, dialog } = useCheckedUpload();
  const [errors, setErrors] = useState<string[]>([]);
  const [removing, setRemoving] = useState<TimelineFile | null>(null);

  async function add(picked: File[]) {
    if (!picked.length) return;
    if (files.length + picked.length > limits.maxCount) return setErrors([t("tooMany", { count: limits.maxCount })]);
    setBusy(picked.map((f) => f.name).join(", "));
    const errs = await uploadFiles(base, itemId, picked, limits,
      { tooLarge: t("tooLarge", { max: Math.round(limits.maxBytes / 1024 / 1024) }), failed: (name, reason) => t("uploadFailed", { name, reason }) },
      upload);
    setBusy(null);
    setErrors(errs);
    await onChanged();
  }

  async function remove(f: TimelineFile) {
    try {
      await api(fileUrl(base, itemId, f.id), { method: "DELETE" });
      setErrors([]);
    } catch (e) {
      setErrors([e instanceof ApiError ? e.message : t("deleteFailed")]);
    }
    setRemoving(null);
    await onChanged();
  }

  return (
    <section className="mt-4 border-t border-slate-100 pt-3" aria-label={t("title")}>
      {dialog}
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold text-slate-800">
          {t("title")} <span className="font-normal text-slate-500">{files.length ? t("count", { n: files.length }) : ""}</span>
        </h3>
        {canEdit && (
          <>
            <button type="button" disabled={busy !== null} onClick={() => input.current?.click()} className="flex items-center gap-1.5 rounded border border-slate-300 px-2.5 py-1 text-xs text-slate-700 hover:bg-slate-50 disabled:opacity-50">
              <Paperclip size={13} aria-hidden />
              {t("add")}
            </button>
            <input
              ref={input}
              type="file"
              multiple
              hidden
              accept={limits.accept}
              onChange={(e) => {
                const picked = Array.from(e.target.files ?? []);
                e.target.value = "";
                add(picked);
              }}
            />
          </>
        )}
      </div>
      {canEdit && <p className="mt-1 text-xs text-slate-500">{t("hint", { max: Math.round(limits.maxBytes / 1024 / 1024), count: limits.maxCount })}</p>}
      {files.length ? (
        <ul className="mt-2 divide-y divide-slate-100 rounded border border-slate-200">
          {files.map((f) => (
            <li key={f.id} className="flex items-center gap-2 px-3 py-2 text-sm">
              <FileText size={15} aria-hidden className="shrink-0 text-slate-400" />
              <a href={fileUrl(base, itemId, f.id)} download={f.name} className="min-w-0 flex-1 truncate text-blue-700 hover:underline" aria-label={t("download", { name: f.name })} title={f.name}>
                {f.name}
              </a>
              <span className="shrink-0 text-xs text-slate-400">{formatSize(f.size, locale)} · {f.uploader}</span>
              <a href={fileUrl(base, itemId, f.id)} download={f.name} aria-label={t("download", { name: f.name })} className="rounded p-1 text-slate-500 hover:bg-slate-100 hover:text-slate-800">
                <Download size={14} aria-hidden />
              </a>
              {canEdit && (
                <button type="button" onClick={() => setRemoving(f)} aria-label={t("delete", { name: f.name })} className="rounded p-1 text-slate-400 hover:bg-red-50 hover:text-red-700">
                  <X size={14} aria-hidden />
                </button>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-2 text-xs text-slate-500">{t("none")}</p>
      )}
      {busy && <p className="mt-2 text-xs text-slate-600" role="status">{t("uploading", { name: busy })}</p>}
      {errors.map((e) => (
        <p key={e} role="alert" className="mt-2 text-sm text-red-700">{e}</p>
      ))}
      {removing && (
        <ConfirmDialog title={t("deleteTitle")} confirmLabel={t("deleteTitle")} danger onConfirm={() => remove(removing)} onCancel={() => setRemoving(null)}>
          {t("deleteConfirm", { name: removing.name })}
        </ConfirmDialog>
      )}
    </section>
  );
}
