"use client";

import { WikiLink } from "@/components/WikiLink";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useTranslations } from "next-intl";
import { api, ApiError } from "@/lib/api";
import { formatKst } from "@/lib/types";
import { useShell } from "@/components/WikiShell";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { Modal } from "@/components/Modal";
import { ErrorText, PasswordField } from "@/components/ui";
import { postWithPassword } from "@/lib/passwordEnvelope";

// 관리 — 휴지통 (FR-43~45, docs/design/06 §4-9)
type Batch = {
  batch: string;
  pages: { id: number; title: string; excerpt?: string }[];
  count: number;
  deleted_at: string;
  deleted_by_name: string;
  purge_at: string;
};

export default function Trash() {
  const { reloadTree } = useShell();
  const t = useTranslations("admin");
  const tc = useTranslations("common");
  const [batches, setBatches] = useState<Batch[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [restoring, setRestoring] = useState<Batch | null>(null);
  const [purging, setPurging] = useState<Batch | null>(null); // 완전 삭제 확인 (2026-12-04 요청자 지시) — 되돌릴 수 없다
  const [emptying, setEmptying] = useState(false); // 휴지통 비우기 (2026-12-04 요청자 지시) — 비밀번호를 다시 받는다
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setBatches(await api<Batch[]>("/api/admin/trash"));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("loadFailed"));
    }
  }, [t]);

  useEffect(() => {
    api<Batch[]>("/api/admin/trash")
      .then(setBatches)
      .catch((e) => setError(e instanceof ApiError ? e.message : t("loadFailed")));
  }, [t]);

  async function restore(b: Batch) {
    setBusy(true);
    try {
      await api(`/api/admin/trash/${b.batch}/restore`, { method: "POST" });
      await Promise.all([load(), reloadTree()]);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("trash.restoreFailed"));
    } finally {
      setBusy(false);
      setRestoring(null);
    }
  }

  async function purge(b: Batch) {
    setBusy(true);
    try {
      await api(`/api/admin/trash/${b.batch}`, { method: "DELETE" });
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("trash.purgeFailed"));
    } finally {
      setBusy(false);
      setPurging(null);
    }
  }

  return (
    <div className="mx-auto max-w-5xl px-10 py-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">{t("trash.title")}</h1>
          <p className="mt-1 text-sm text-slate-600">{t("trash.intro")}</p>
        </div>
        {batches && batches.length > 0 && (
          <button type="button" onClick={() => setEmptying(true)} className="shrink-0 rounded bg-red-700 px-4 py-2 text-sm font-semibold text-white hover:bg-red-800">
            {t("trash.empty_all")}
          </button>
        )}
      </div>
      {error && <p role="alert" className="mt-3 rounded bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      {batches === null && !error && <p className="mt-6 text-slate-400">{tc("loading")}</p>}
      {batches?.length === 0 && <p className="mt-6 text-slate-500">{t("trash.empty")}</p>}
      {batches && batches.length > 0 && (
        <table className="mt-6 w-full text-sm">
          <thead>
            <tr className="border-b border-slate-200 text-left text-slate-500">
              <th className="py-2 pr-4 font-medium">{t("trash.col.page")}</th>
              <th className="w-28 min-w-28 whitespace-nowrap py-2 pr-4 font-medium">{t("trash.col.together")}</th>
              <th className="py-2 pr-4 font-medium">{t("trash.col.deletedBy")}</th>
              <th className="w-44 min-w-44 whitespace-nowrap py-2 pr-4 font-medium">{t("trash.col.deletedAt")}</th>
              <th className="w-44 min-w-44 whitespace-nowrap py-2 pr-4 font-medium">{t("trash.col.purgeAt")}</th>
              <th className="py-2" />
            </tr>
          </thead>
          <tbody>
            {batches.map((b) => (
              <tr key={b.batch} className="border-b border-slate-100">
                <td className="py-2 pr-4 align-top">
                  {/* 제목 + 본문 앞부분 3줄 (넘치면 '…') — 무엇을 지웠는지 열지 않고 알아보게 */}
                  {b.pages.map((p) => (
                    <div key={p.id} className="mb-1 last:mb-0">
                      <WikiLink href={`/admin/trash/${p.id}`} className="font-medium text-blue-700 hover:underline">
                        {p.title}
                      </WikiLink>
                      {p.excerpt && <p className="mt-0.5 line-clamp-3 text-xs leading-5 text-slate-500">{p.excerpt}</p>}
                    </div>
                  ))}
                </td>
                <td className="w-28 min-w-28 whitespace-nowrap py-2 pr-4 align-top tabular-nums text-slate-700">{t("trash.count", { count: b.count })}</td>
                <td className="whitespace-nowrap py-2 pr-4 align-top text-slate-700">{b.deleted_by_name}</td>
                <td className="w-44 min-w-44 whitespace-nowrap py-2 pr-4 align-top tabular-nums text-slate-600">{formatKst(b.deleted_at)}</td>
                <td className="w-44 min-w-44 whitespace-nowrap py-2 pr-4 align-top tabular-nums text-slate-600">{formatKst(b.purge_at)}</td>
                <td className="whitespace-nowrap py-2 text-right align-top">
                  <button type="button" onClick={() => setRestoring(b)} className="rounded border border-slate-300 px-3 py-1 text-sm hover:bg-slate-50">
                    {t("trash.restore")}
                  </button>
                  <button type="button" onClick={() => setPurging(b)} className="ml-2 rounded border border-red-300 px-3 py-1 text-sm text-red-700 hover:bg-red-50">
                    {t("trash.purge")}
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
      {emptying && batches && (
        <EmptyTrashDialog
          rows={batches.length}
          pages={batches.reduce((n, b) => n + b.count, 0)}
          onCancel={() => setEmptying(false)}
          onDone={async () => {
            setEmptying(false);
            await load();
          }}
        />
      )}
      {purging && (
        <ConfirmDialog
          title={t("trash.purgeTitle")}
          confirmLabel={t("trash.purge")}
          danger
          busy={busy}
          onCancel={() => setPurging(null)}
          onConfirm={() => purge(purging)}
        >
          {t("trash.purgeBody", { titles: purging.pages.map((p) => p.title).join(", "), count: purging.count })}
        </ConfirmDialog>
      )}
    </div>
  );
}

/** 휴지통 비우기 — 지울 수 있는 휴지통 페이지 전부를 지금 영구 삭제한다. 현재 비밀번호를 봉투로 보내 서버가 다시 확인한다 */
function EmptyTrashDialog({ rows, pages, onCancel, onDone }: { rows: number; pages: number; onCancel: () => void; onDone: () => void }) {
  const t = useTranslations("admin.trash");
  const tc = useTranslations("common");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!password || busy) return;
    setBusy(true);
    setError(null);
    try {
      await postWithPassword("/api/admin/trash/empty", "reauth", { password });
      setPassword("");
      onDone();
    } catch (err) {
      setPassword(""); // 비밀번호를 화면에 남기지 않는다
      setError(err instanceof ApiError ? err.message : t("emptyFailed"));
      setBusy(false);
    }
  }

  return (
    <Modal title={t("emptyTitle")} onClose={onCancel}>
      <form onSubmit={submit} className="space-y-3">
        <p className="rounded bg-red-50 px-3 py-2 text-sm text-red-800">{t("emptyWarn", { rows, pages })}</p>
        <p className="text-xs text-slate-500">{t("emptyPersonal")}</p>
        <ErrorText>{error}</ErrorText>
        <PasswordField label={t("emptyPassword")} value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" autoFocus required />
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onCancel} className="rounded px-4 py-2 text-sm text-slate-700 hover:bg-slate-100">{tc("cancel")}</button>
          <button type="submit" disabled={!password || busy} className="rounded bg-red-700 px-4 py-2 text-sm font-semibold text-white hover:bg-red-800 disabled:opacity-50">
            {busy ? t("emptyBusy") : t("empty_all")}
          </button>
        </div>
      </form>
    </Modal>
  );
}
