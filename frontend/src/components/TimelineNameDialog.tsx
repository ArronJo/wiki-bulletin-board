"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { ApiError, api } from "@/lib/api";
import { Modal } from "@/components/Modal";

// 타임라인 만들기 · 이름 바꾸기 팝업 (2026-12-02). 이름 규칙 · 겹침 검사는 서버(backend/app/timeline_api.py)가 한다
export type TimelineSummary = { id: number; name: string; items: number; upcoming: number; can_edit: boolean; parent_id: number | null };
export type TimelineListResponse = { timelines: TimelineSummary[]; can_create: boolean; depth_max: number; upcoming_days: number };

export function TimelineNameDialog({ projectId, rename, parent, onDone, onClose }: {
  projectId: number;
  rename?: { id: number; name: string }; // 없으면 새로 만든다
  parent?: { id: number; name: string }; // 새로 만들 때 — 이 타임라인 아래에 (하위 타임라인)
  onDone: (id: number) => void;
  onClose: () => void;
}) {
  const t = useTranslations("pages.timeline.board");
  const [name, setName] = useState(rename?.name ?? "");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit() {
    if (!name.trim()) return setError(t("nameRequired"));
    setBusy(true);
    try {
      if (rename) {
        await api(`/api/projects/${projectId}/timelines/${rename.id}`, { method: "PATCH", body: { name } });
        onDone(rename.id);
      } else {
        const r = await api<{ id: number }>(`/api/projects/${projectId}/timelines`, { method: "POST", body: { name, parent_id: parent?.id ?? null } });
        onDone(r.id);
      }
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("saveFailed"));
      setBusy(false);
    }
  }

  return (
    <Modal title={rename ? t("renameTitle") : parent ? t("createChildTitle") : t("createTitle")} onClose={onClose}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        {parent && !rename && <p className="mb-3 text-sm text-slate-600">{t("createUnder", { name: parent.name })}</p>}
        <label className="block text-xs font-medium text-slate-600">
          {t("name")}
          <input
            autoFocus
            value={name}
            maxLength={100}
            onChange={(e) => (setName(e.target.value), setError(null))}
            placeholder={t("namePlaceholder")}
            className="mt-1 w-full rounded border border-slate-300 px-3 py-2 text-sm outline-none focus:border-blue-600"
          />
        </label>
        {error && <p role="alert" className="mt-2 text-sm text-red-700">{error}</p>}
        <div className="mt-5 flex justify-end gap-2">
          <button type="button" onClick={onClose} className="rounded px-4 py-2 text-sm text-slate-700 hover:bg-slate-100">
            {t("cancel")}
          </button>
          <button type="submit" disabled={busy} className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
            {rename ? t("save") : t("create")}
          </button>
        </div>
      </form>
    </Modal>
  );
}
