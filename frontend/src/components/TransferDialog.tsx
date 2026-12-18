"use client";

import { useEffect, useRef } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Check, CircleAlert, CircleCheck, Download, LoaderCircle, Upload, X } from "lucide-react";
import { Modal } from "@/components/Modal";

// 업로드 · 다운로드 진행 팝업 (FR-162-1) — 공통 팝업 틀(Modal)을 쓴다.
// - 업로드: 끝나면 1초 뒤 저절로 닫힌다 (onClose 에 done=true)
// - 다운로드: 저절로 닫히지 않는다 — 받은 파일을 확인할 때까지 남긴다
// - 진행 중에 닫으면(X · Esc) 취소다 (onClose 에 done=false)

export const UPLOAD_AUTO_CLOSE_MS = 1000;

export type TransferState =
  | { status: "running"; phase: string; loaded: number; total: number }
  | { status: "done"; loaded: number; total: number; message?: string }
  | { status: "error"; message: string; loaded?: number; total?: number };

/** 단계 표시 (업로드 → 서버 검사 → 완료, CheckedUpload) */
export type TransferStep = { label: string; state: "todo" | "doing" | "done" | "fail" };

const kb = (n: number, locale: string) => `${Math.ceil(n / 1024).toLocaleString(locale)}KB`;

export function TransferDialog({
  kind,
  fileName,
  state,
  steps,
  closable = true,
  onClose,
}: {
  kind: "upload" | "download";
  fileName: string;
  state: TransferState;
  steps?: TransferStep[];
  closable?: boolean;
  onClose: (done: boolean) => void;
}) {
  const t = useTranslations("pages.transfer");
  const locale = useLocale();
  const done = state.status === "done";
  const closeRef = useRef(onClose); // 부모가 다시 그려져도 1초 타이머를 새로 걸지 않게
  useEffect(() => {
    closeRef.current = onClose;
  }, [onClose]);
  useEffect(() => {
    if (kind !== "upload" || !done) return; // 다운로드는 저절로 닫지 않는다
    const t = setTimeout(() => closeRef.current(true), UPLOAD_AUTO_CLOSE_MS);
    return () => clearTimeout(t);
  }, [kind, done]);

  const total = state.total ?? 0;
  const loaded = state.loaded ?? 0;
  const pct = total > 0 ? Math.min(100, Math.floor((loaded / total) * 100)) : done ? 100 : 0;
  const Icon = kind === "upload" ? Upload : Download;
  const bar = state.status === "error" ? "bg-red-500" : done ? "bg-emerald-500" : "bg-blue-600";

  return (
    <Modal title={t(`${kind}${state.status === "running" ? "Running" : state.status === "done" ? "Done" : "Error"}`)} onClose={() => onClose(done)} closable={closable} closeHint={t("checkingNoClose")}>
      <div className="space-y-3">
        <p className="flex min-w-0 items-center gap-2 text-sm text-slate-700">
          <Icon size={16} strokeWidth={2.25} aria-hidden className="shrink-0 text-slate-500" />
          <span className="truncate" title={fileName}>{fileName}</span>
        </p>
        {steps && (
          <ol className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs" aria-label={t("steps")}>
            {steps.map((s, i) => (
              <li key={s.label} className="flex items-center gap-1" aria-current={s.state === "doing" ? "step" : undefined}>
                {i > 0 && <span aria-hidden className="text-slate-300">›</span>}
                {s.state === "done" && <Check size={13} strokeWidth={2.75} aria-hidden className="text-emerald-600" />}
                {s.state === "doing" && <LoaderCircle size={13} strokeWidth={2.5} aria-hidden className="animate-spin text-blue-600" />}
                {s.state === "fail" && <X size={13} strokeWidth={2.75} aria-hidden className="text-red-600" />}
                <span className={s.state === "doing" ? "font-semibold text-blue-700" : s.state === "done" ? "text-emerald-700"
                  : s.state === "fail" ? "font-semibold text-red-700" : "text-slate-400"}>
                  {s.label}
                  <span className="sr-only"> — {t(`stepState.${s.state}`)}</span>
                </span>
              </li>
            ))}
          </ol>
        )}
        <div
          role="progressbar"
          aria-label={t(`${kind}Progress`)}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={pct}
          className="h-2 overflow-hidden rounded-full bg-slate-100"
        >
          <div className={`h-full rounded-full transition-[width] duration-150 ${bar}`} style={{ width: `${pct}%` }} />
        </div>
        <div className="flex items-center justify-between gap-3 text-xs text-slate-500" aria-live="polite">
          <span className="flex items-center gap-1.5">
            {state.status === "running" && state.phase}
            {done && (
              <>
                <CircleCheck size={14} strokeWidth={2.5} aria-hidden className="text-emerald-600" />
                <span className="text-emerald-700">{state.message ?? t("done")}{kind === "upload" && t("autoClose")}</span>
              </>
            )}
            {state.status === "error" && (
              <>
                <CircleAlert size={14} strokeWidth={2.5} aria-hidden className="text-red-600" />
                <span role="alert" className="text-red-700">{state.message}</span>
              </>
            )}
          </span>
          {total > 0 && (
            <span className="shrink-0 tabular-nums">
              {kb(loaded, locale)} / {kb(total, locale)} · {pct}%
            </span>
          )}
        </div>
      </div>
    </Modal>
  );
}
