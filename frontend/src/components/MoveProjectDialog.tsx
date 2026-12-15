"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { Modal } from "@/components/Modal";
import { ErrorText } from "@/components/ui";
import { useShell } from "@/components/WikiShell";
import { api, ApiError } from "@/lib/api";
import type { PageDetail } from "@/lib/types";

// 다른 프로젝트로 옮기기 (FR-113-1, docs/design/06 §4-17). 하위 페이지도 함께, 옮겨 간 프로젝트의 맨 끝 최상위로.
export function MoveProjectDialog({ page, onMoved, onClose }: { page: PageDetail; onMoved: () => void; onClose: () => void }) {
  const t = useTranslations("pages.moveDialog");
  const tc = useTranslations("common");
  const { projects, rows } = useShell();
  const [to, setTo] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // 남의 개인 스페이스로는 옮길 수 없다 (서버가 거부한다, FR-145)
  const others = projects.filter((p) => p.id !== page.project.id && p.personal?.mine !== false);

  // 함께 옮겨지는 하위 페이지 수 (지금 트리 기준. 판정은 서버가 다시 한다)
  const count = (() => {
    let n = 0;
    const stack = [page.id];
    while (stack.length) {
      const id = stack.pop()!;
      for (const r of rows) {
        if (r.parent_id !== id) continue;
        n++;
        stack.push(r.id);
      }
    }
    return n;
  })();

  async function move() {
    setBusy(true);
    setError(null);
    try {
      await api(`/api/pages/${page.id}/move`, { method: "POST", body: { new_parent_id: null, new_project_id: Number(to), new_position: 1_000_000 } });
      onMoved();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("failed"));
      setBusy(false);
    }
  }

  return (
    <Modal title={t("title")} onClose={onClose}>
      <div className="space-y-4 text-sm">
        <p className="text-slate-600">
          {t("desc", { title: page.title, count })}
        </p>
        <ErrorText>{error}</ErrorText>
        {others.length === 0 ? (
          <p className="text-slate-500">{t("noOther")}</p>
        ) : (
          <select value={to} onChange={(e) => setTo(e.target.value)} aria-label={t("selectLabel")} className="h-9 w-full rounded border border-slate-300 bg-white px-2">
            <option value="">{t("selectPlaceholder")}</option>
            {others.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        )}
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="rounded px-4 py-2 text-slate-700 hover:bg-slate-100">{tc("cancel")}</button>
          <button type="button" onClick={move} disabled={!to || busy} className="rounded bg-blue-700 px-4 py-2 font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
            {t("move")}
          </button>
        </div>
      </div>
    </Modal>
  );
}
