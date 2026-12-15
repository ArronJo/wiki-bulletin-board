"use client";

import { useState, type FormEvent } from "react";
import { useTranslations } from "next-intl";
import { api, ApiError } from "@/lib/api";
import { normalizeReason } from "@/lib/files";
import { Modal } from "@/components/Modal";
import { ErrorText } from "@/components/ui";
import { ReasonField, reasonOk } from "@/components/files/parts";
import { ChunkedDownloadDialog } from "@/components/files/ChunkedDownloadDialog";

// 파일 다운로드 (FR-167) — 1) 사유 → POST /api/files/{id}/download 가 감사 로그에 남기고 표(ticket)를 준다
// 2) 표로 조각(Range)을 차례로 받아 모은 뒤 SHA-256 을 서버 값과 비교한다. 다르면 저장하지 않는다.
// 진행 창은 다 받아도 스스로 닫지 않는다 — 결과(무결성 확인)를 사람이 보고 닫는다.

type Ticket = { ticket: string; name: string; size: number; sha256: string; mime_type: string; chunk_size: number };

export function FileDownloadFlow({ fileId, fileName, reasonMax, onClose }: { fileId: number; fileName: string; reasonMax: number; onClose: () => void }) {
  const [reason, setReason] = useState("");
  const [ticket, setTicket] = useState<Ticket | null>(null);
  const [run, setRun] = useState(0); // 다시 받기마다 새로 — 진행 창을 새로 띄운다

  if (!ticket) {
    return (
      <ReasonStep
        fileId={fileId}
        fileName={fileName}
        reasonMax={reasonMax}
        reason={reason}
        setReason={setReason}
        onCancel={onClose}
        onTicket={(t) => {
          setTicket(t);
          setRun((n) => n + 1);
        }}
      />
    );
  }
  const source = {
    url: `/api/files/download/${encodeURIComponent(ticket.ticket)}`,
    name: ticket.name, size: ticket.size, sha256: ticket.sha256, mime: ticket.mime_type, chunkSize: ticket.chunk_size,
  };
  return <ChunkedDownloadDialog key={run} source={source} onClose={onClose} onRetry={() => setTicket(null)} />;
}

function ReasonStep({ fileId, fileName, reasonMax, reason, setReason, onCancel, onTicket }: {
  fileId: number;
  fileName: string;
  reasonMax: number;
  reason: string;
  setReason: (v: string) => void;
  onCancel: () => void;
  onTicket: (t: Ticket) => void;
}) {
  const t = useTranslations("pages.files");
  const tc = useTranslations("common");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const ok = reasonOk(reason, reasonMax);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!ok || busy) return;
    setBusy(true);
    setError(null);
    try {
      onTicket(await api<Ticket>(`/api/files/${fileId}/download`, { method: "POST", body: { reason: normalizeReason(reason) }, fresh: true }));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("download.failed"));
      setBusy(false);
    }
  }

  return (
    <Modal title={t("download.reasonTitle")} onClose={onCancel}>
      <form onSubmit={submit} className="space-y-3">
        <p className="break-all text-sm font-medium text-slate-800">{fileName}</p>
        <p className="text-sm text-slate-600">{t("download.reasonDesc")}</p>
        <ErrorText>{error}</ErrorText>
        <ReasonField label={t("download.reasonLabel")} value={reason} onChange={setReason} max={reasonMax} autoFocus />
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onCancel} className="rounded px-4 py-2 text-sm text-slate-700 hover:bg-slate-100">{tc("cancel")}</button>
          <button type="submit" disabled={!ok || busy} className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
            {t("download.start")}
          </button>
        </div>
      </form>
    </Modal>
  );
}
