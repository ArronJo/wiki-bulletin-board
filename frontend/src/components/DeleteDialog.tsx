"use client";

import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { Modal } from "@/components/Modal";
import { api, ApiError } from "@/lib/api";

// 삭제 대화상자 (FR-41 · 42, docs/design/06 §4-5)

type Brief = { id: number; title: string; author_name: string };
type Preview = { has_children: boolean; with_children: { trashed: Brief[]; lifted: Brief[] } };

export function DeleteDialog({
  page,
  onDeleted,
  onCancel,
}: {
  page: { id: number; title: string };
  onDeleted: () => void;
  onCancel: () => void;
}) {
  const t = useTranslations("pages");
  const tc = useTranslations("common");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [mode, setMode] = useState<"keep" | "delete">("keep");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<Preview>(`/api/pages/${page.id}/delete-preview`)
      .then(setPreview)
      .catch((e) => setError(e instanceof ApiError ? e.message : t("loadFailed")));
  }, [page.id, t]);

  async function submit() {
    setBusy(true);
    setError(null);
    try {
      const q = preview?.has_children ? `?children=${mode}` : "";
      await api(`/api/pages/${page.id}${q}`, { method: "DELETE" });
      onDeleted();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("deleteDialog.failed"));
      setBusy(false);
    }
  }

  const lifted = preview?.with_children.lifted ?? [];
  const trashedChildren = (preview?.with_children.trashed ?? []).filter((p) => p.id !== page.id);

  return (
    <Modal title={t("deleteDialog.title", { title: page.title })} onClose={onCancel} size="lg">
      <div>
        <p className="text-sm text-slate-600">{t("deleteDialog.desc")}</p>
        {error && <p role="alert" className="mt-3 rounded bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}

        {preview?.has_children && (
          <fieldset className="mt-4 space-y-2">
            <legend className="text-sm font-medium text-slate-800">{t("deleteDialog.hasChildren")}</legend>
            <label className="flex items-start gap-2 text-sm">
              <input type="radio" name="children" checked={mode === "keep"} onChange={() => setMode("keep")} className="mt-1" />
              <span>{t("deleteDialog.keepChildren")}</span>
            </label>
            <label className="flex items-start gap-2 text-sm">
              <input type="radio" name="children" checked={mode === "delete"} onChange={() => setMode("delete")} className="mt-1" />
              <span>
                {t("deleteDialog.deleteChildren")}
                {mode === "delete" && trashedChildren.length > 0 && (
                  <span className="block text-xs text-slate-500">{t("deleteDialog.alsoDeleted", { titles: trashedChildren.map((p) => p.title).join(", ") })}</span>
                )}
              </span>
            </label>
            {mode === "delete" && lifted.length > 0 && (
              <div className="rounded border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                {t("deleteDialog.liftedNote")}
                <ul className="mt-1 list-disc pl-4">
                  {lifted.map((p) => (
                    <li key={p.id}>
                      {p.title} <span className="text-amber-700">({p.author_name})</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </fieldset>
        )}

        <div className="mt-6 flex justify-end gap-2">
          <button type="button" onClick={onCancel} className="rounded px-4 py-2 text-sm text-slate-700 hover:bg-slate-100">{tc("cancel")}</button>
          <button
            type="button"
            onClick={submit}
            disabled={busy || !preview}
            className="rounded bg-red-700 px-4 py-2 text-sm font-semibold text-white hover:bg-red-800 disabled:opacity-50"
          >
            {tc("delete")}
          </button>
        </div>
      </div>
    </Modal>
  );
}
