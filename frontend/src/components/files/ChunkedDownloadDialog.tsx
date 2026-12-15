"use client";

import { useEffect, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { CheckCircle2 } from "lucide-react";
import { ApiError, noteApiActivity } from "@/lib/api";
import { formatBytes } from "@/lib/files";
import { Modal } from "@/components/Modal";
import { ErrorText } from "@/components/ui";

// 조각 다운로드 — 큰 파일을 Range 로 나눠 받으며 진행을 보여 주고, 해시가 있으면 원본과 같은지 확인한 뒤 저장한다

type Phase = "receiving" | "verifying" | "done" | "error" | "cancelled";

/** 조각 응답의 오류 → ApiError (서버가 문구를 이미 화면 언어로 준다) */
async function toError(res: Response, fallback: string): Promise<ApiError> {
  const data = (await res.json().catch(() => ({}))) as Record<string, unknown>;
  return new ApiError(res.status, String(data.code ?? `HTTP_${res.status}`), String(data.message ?? fallback), data);
}

function hex(buf: ArrayBuffer): string {
  return Array.from(new Uint8Array(buf), (b) => b.toString(16).padStart(2, "0")).join("");
}

function save(bytes: Uint8Array<ArrayBuffer>, name: string, mime: string) {
  const url = URL.createObjectURL(new Blob([bytes], { type: mime || "application/octet-stream" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.rel = "noopener";
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000); // 브라우저가 저장을 시작할 시간을 둔다
}

export type ChunkedSource = {
  url: string; // Range 조각을 받는 주소
  name: string; // 저장할 파일 이름
  size: number;
  sha256: string | null; // 없으면 무결성 확인 없이 저장한다 (해시를 남기기 전에 만든 내보내기 파일)
  mime: string;
  chunkSize: number;
};

/** 조각(Range) 다운로드 진행 창 — 파일 관리(FR-167) · 데이터 내보내기가 같이 쓴다.
 *  다 받아도 스스로 닫지 않는다. 받는 중에 닫으면(X · Esc) 받던 것을 멈춘다. onRetry 가 있으면 실패 · 취소 뒤 '다시 받기' */
export function ChunkedDownloadDialog({ source, onClose, onRetry }: { source: ChunkedSource; onClose: () => void; onRetry?: () => void }) {
  const t = useTranslations("pages.files");
  return (
    <Modal title={t("download.progressTitle")} onClose={onClose}>
      <ChunkedDownloadBody source={source} onClose={onClose} onRetry={onRetry} />
    </Modal>
  );
}

/** 진행 창의 내용만 — 다른 팝업 안에 넣을 때 (데이터 내보내기: 만들기 → 받기를 한 창에서) */
export function ChunkedDownloadBody({ source, onClose, onRetry }: { source: ChunkedSource; onClose: () => void; onRetry?: () => void }) {
  const t = useTranslations("pages.files");
  const tc = useTranslations("common");
  const locale = useLocale();
  // 값으로 꺼내 둔다 — 부르는 쪽이 그릴 때마다 source 객체를 새로 만들어도 받기를 다시 시작하지 않게
  const { url, name, mime, sha256 } = source;
  const total = source.size;
  const chunkSize = Math.max(1, source.chunkSize);
  const chunks = Math.max(1, Math.ceil(total / chunkSize));
  const [phase, setPhase] = useState<Phase>("receiving");
  const [done, setDone] = useState(0);
  const [chunk, setChunk] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const ctrl = useRef<AbortController | null>(null);

  useEffect(() => {
    const ac = new AbortController();
    ctrl.current = ac;
    const { signal } = ac;

    (async () => {
      const bytes = new Uint8Array(total);
      let got = 0;
      for (let i = 0; i < chunks; i++) {
        const start = i * chunkSize;
        const end = Math.min(total, start + chunkSize) - 1;
        // 0 바이트 파일은 Range 없이 (bytes=0--1 은 잘못된 범위)
        const res = await fetch(url, { credentials: "same-origin", cache: "no-store", signal, headers: total > 0 ? { Range: `bytes=${start}-${end}` } : undefined });
        if (!res.ok) throw await toError(res, t("download.failed"));
        const buf = new Uint8Array(await res.arrayBuffer());
        noteApiActivity();
        if (res.status === 200) {
          // 서버(또는 중간 장비)가 Range 를 무시하고 전체를 줬다 — 그대로 쓴다
          if (buf.byteLength !== total) throw new Error("size");
          bytes.set(buf);
          got = total;
          if (!signal.aborted) {
            setDone(got);
            setChunk(chunks);
          }
          break;
        }
        if (buf.byteLength !== end - start + 1) throw new Error("size");
        bytes.set(buf, start);
        got += buf.byteLength;
        if (signal.aborted) return;
        setDone(got);
        setChunk(i + 1);
      }
      if (signal.aborted) return;
      if (got !== total) throw new Error("size");
      if (sha256) {
        setPhase("verifying");
        // crypto.subtle 은 https · localhost 에서만 있다. 없으면 확인할 수 없으므로 저장하지 않는다
        if (!globalThis.crypto?.subtle) throw new Error("integrity");
        const digest = hex(await crypto.subtle.digest("SHA-256", bytes));
        if (signal.aborted) return;
        if (digest !== sha256.toLowerCase()) throw new Error("integrity");
      }
      save(bytes, name, mime);
      setPhase("done");
    })().catch((e: unknown) => {
      if (signal.aborted) return;
      setPhase("error");
      if (e instanceof ApiError) setError(e.message);
      else if (e instanceof Error && e.message === "integrity") setError(t("download.mismatch"));
      else if (e instanceof Error && e.message === "size") setError(t("download.sizeMismatch"));
      else setError(t("download.failed"));
    });
    return () => ac.abort(); // 창을 닫으면 받던 것을 멈춘다
  }, [url, name, mime, sha256, total, chunks, chunkSize, t]);

  function cancel() {
    ctrl.current?.abort();
    setPhase("cancelled");
  }

  const pct = total > 0 ? Math.floor((done / total) * 100) : phase === "receiving" ? 0 : 100;
  const active = phase === "receiving" || phase === "verifying";
  return (
    <div className="space-y-3">
        <p className="break-all text-sm font-medium text-slate-800">{source.name}</p>
        <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-200" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct} aria-label={t("download.progressTitle")}>
          <div className={`h-full transition-[width] ${phase === "error" || phase === "cancelled" ? "bg-red-600" : phase === "done" ? "bg-emerald-600" : "bg-blue-700"}`} style={{ width: `${pct}%` }} />
        </div>
        <div className="flex flex-wrap justify-between gap-x-4 text-xs text-slate-600">
          <span>{t("download.bytes", { done: formatBytes(done, locale), total: formatBytes(total, locale) })}</span>
          <span>{t("download.chunks", { done: chunk, total: chunks })}</span>
          <span className="font-semibold text-slate-800">{pct}%</span>
        </div>
        {phase === "receiving" && <p className="text-sm text-slate-600">{t("download.receiving")}</p>}
        {phase === "verifying" && <p className="text-sm text-slate-600">{t("download.verifying")}</p>}
        {phase === "done" && (
          <div className="space-y-1 rounded bg-emerald-50 px-3 py-2 text-sm text-emerald-900">
            {source.sha256 ? (
              <>
                <p className="flex items-center gap-1.5 font-semibold">
                  <CheckCircle2 size={16} aria-hidden />
                  {t("download.verified")}
                </p>
                <p>{t("download.saved")}</p>
              </>
            ) : (
              <p>{t("download.savedNoHash")}</p>
            )}
          </div>
        )}
        {phase === "cancelled" && <p className="rounded bg-slate-100 px-3 py-2 text-sm text-slate-700">{t("download.cancelled")}</p>}
        <ErrorText>{phase === "error" ? error : null}</ErrorText>
        <div className="flex justify-end gap-2 pt-1">
          {active ? (
            <button type="button" onClick={cancel} disabled={phase === "verifying"} className="rounded px-4 py-2 text-sm text-slate-700 hover:bg-slate-100 disabled:opacity-50">
              {tc("cancel")}
            </button>
          ) : (
            <>
              {onRetry && (phase === "error" || phase === "cancelled") && (
                <button type="button" onClick={onRetry} className="rounded border border-slate-300 px-4 py-2 text-sm text-slate-700 hover:bg-slate-50">
                  {t("download.retry")}
                </button>
              )}
              <button type="button" onClick={onClose} className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800">
                {tc("close")}
              </button>
            </>
          )}
        </div>
      </div>
  );
}
