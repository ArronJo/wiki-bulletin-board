"use client";

import { useState, type FormEvent } from "react";
import { useTranslations } from "next-intl";
import { ApiError } from "@/lib/api";
import { normalizeReason } from "@/lib/files";
import { postWithPassword } from "@/lib/passwordEnvelope";
import { Modal } from "@/components/Modal";
import { ErrorText, PasswordField } from "@/components/ui";
import { ReasonField, reasonOk } from "@/components/files/parts";

// 파일 삭제 (FR-167) — 사유 + 현재 비밀번호(봉투). 판정은 서버가 한다: 권한 · 비밀번호(틀리면 file.delete_fail)
// 바로 숨기고 보관 기간이 지나면 영구 삭제한다. 그 전에는 관리자가 파일 관리에서 되살린다
export function FileDeleteDialog({ fileId, fileName, reasonMax, retentionDays, onCancel, onDeleted }: {
  fileId: number;
  fileName: string;
  reasonMax: number;
  retentionDays?: number | null;
  onCancel: () => void;
  onDeleted: () => void;
}) {
  const t = useTranslations("pages.files");
  const tc = useTranslations("common");
  const [reason, setReason] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const ok = reasonOk(reason, reasonMax) && password !== "";

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!ok || busy) return;
    setBusy(true);
    setError(null);
    try {
      await postWithPassword(`/api/files/${fileId}/delete`, "reauth", { password }, { reason: normalizeReason(reason) });
      setPassword("");
      onDeleted();
    } catch (err) {
      setPassword(""); // 비밀번호를 화면에 남기지 않는다
      setError(err instanceof ApiError ? err.message : t("delete.failed"));
      setBusy(false);
    }
  }

  return (
    <Modal title={t("delete.title")} onClose={onCancel}>
      <form onSubmit={submit} className="space-y-3">
        <p className="break-all text-sm font-medium text-slate-800">{fileName}</p>
        <p className="rounded bg-amber-50 px-3 py-2 text-sm text-amber-900">
          {retentionDays ? t("delete.warnDays", { days: retentionDays }) : t("delete.warn")}
        </p>
        <ErrorText>{error}</ErrorText>
        <ReasonField label={t("delete.reasonLabel")} value={reason} onChange={setReason} max={reasonMax} autoFocus />
        <PasswordField label={t("delete.password")} value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required />
        <p className="text-xs text-slate-500">{t("delete.passwordHint")}</p>
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onCancel} className="rounded px-4 py-2 text-sm text-slate-700 hover:bg-slate-100">{tc("cancel")}</button>
          <button type="submit" disabled={!ok || busy} className="rounded bg-red-700 px-4 py-2 text-sm font-semibold text-white hover:bg-red-800 disabled:opacity-50">
            {busy ? t("delete.busy") : tc("delete")}
          </button>
        </div>
      </form>
    </Modal>
  );
}
