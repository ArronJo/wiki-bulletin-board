"use client";

import { useMemo, useState, type FormEvent } from "react";
import { useTranslations } from "next-intl";
import { Modal } from "@/components/Modal";
import { isAllowedHref } from "@/lib/extensions";
import { useShell } from "@/components/WikiShell";
import { ErrorText, TextInput } from "@/components/ui";
import { useFeatures } from "@/lib/features";

// 링크 대화상자 — URL(http · https) / 위키 페이지 고르기 (FR-22, docs/design/06 §4-4)
export function LinkDialog({
  initialHref,
  onApply,
  onRemove,
  onCancel,
}: {
  initialHref: string;
  /** asCard — 글자 링크 대신 미리보기 카드로 넣는다 (FR-144) */
  onApply: (href: string, external: boolean, asCard?: boolean) => void;
  onRemove: () => void;
  onCancel: () => void;
}) {
  const t = useTranslations("editor.linkDialog");
  const tc = useTranslations("common");
  const { rows, projects, projectId } = useShell();
  const projectName = (id: number) => projects.find((p) => p.id === id)?.name ?? "";
  const [tab, setTab] = useState<"url" | "page">(initialHref.startsWith("/pages/") ? "page" : "url");
  const [url, setUrl] = useState(initialHref.startsWith("/") ? "" : initialHref);
  const [query, setQuery] = useState("");
  const [error, setError] = useState<string | null>(null);
  const features = useFeatures();
  const [asCard, setAsCard] = useState(false);

  const matches = useMemo(() => {
    const q = query.trim().toLowerCase();
    // 지금 프로젝트의 페이지를 먼저 보인다. 다른 프로젝트는 제목이 같을 수 있어 프로젝트 이름을 붙인다
    return rows
      // 남의 개인 스페이스 페이지(primary-owner 트리에만 있다)는 링크로 고르지 않는다 — 다른 사람에게는 열리지 않는다 (FR-145)
      .filter((r) => projects.find((p) => p.id === r.project_id)?.personal?.mine !== false)
      .filter((r) => !q || r.title.toLowerCase().includes(q))
      .sort((a, b) => Number(b.project_id === projectId) - Number(a.project_id === projectId))
      .slice(0, 50);
  }, [rows, query, projectId, projects]);

  function submitUrl(e: FormEvent) {
    e.preventDefault();
    let u = url.trim();
    if (u && !/^[a-z][a-z0-9+.-]*:/i.test(u)) u = `https://${u}`;
    if (!isAllowedHref(u) || u.startsWith("/")) {
      setError(t("urlOnly"));
      return;
    }
    onApply(u, true, !!features?.link_preview && asCard);
  }

  return (
    <Modal title={t("title")} onClose={onCancel}>
      <div>
        <div role="tablist" className="flex gap-1 border-b border-slate-200">
          {(["url", "page"] as const).map((k) => (
            <button
              key={k}
              role="tab"
              type="button"
              aria-selected={tab === k}
              onClick={() => setTab(k)}
              className={`-mb-px border-b-2 px-3 py-2 text-sm ${tab === k ? "border-blue-700 font-semibold text-blue-800" : "border-transparent text-slate-600"}`}
            >
              {k === "url" ? t("tabUrl") : t("tabPage")}
            </button>
          ))}
        </div>

        {tab === "url" ? (
          <form onSubmit={submitUrl} className="mt-4 space-y-3">
            <ErrorText>{error}</ErrorText>
            <TextInput value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://" autoFocus aria-label="URL" />
            {features?.link_preview && (
              <label className="flex items-start gap-2 text-sm text-slate-700">
                <input type="checkbox" checked={asCard} onChange={(e) => setAsCard(e.target.checked)} className="mt-0.5" />
                <span>
                  {t("asCard")}
                  <span className="block text-xs text-slate-500">{t("asCardHint")}</span>
                </span>
              </label>
            )}
            <div className="flex justify-between">
              <button type="button" onClick={onRemove} className="rounded px-3 py-2 text-sm text-red-700 hover:bg-red-50">{t("remove")}</button>
              <div className="flex gap-2">
                <button type="button" onClick={onCancel} className="rounded px-4 py-2 text-sm text-slate-700 hover:bg-slate-100">{tc("cancel")}</button>
                <button type="submit" className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800">{t("apply")}</button>
              </div>
            </div>
          </form>
        ) : (
          <div className="mt-4 space-y-3">
            <TextInput value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t("searchPlaceholder")} autoFocus aria-label={t("searchLabel")} />
            <ul className="max-h-64 overflow-auto rounded border border-slate-200">
              {matches.length === 0 && <li className="px-3 py-2 text-sm text-slate-500">{t("noMatches")}</li>}
              {matches.map((r) => (
                <li key={r.id}>
                  <button type="button" onClick={() => onApply(`/pages/${r.id}`, false)} className="block w-full truncate px-3 py-2 text-left text-sm hover:bg-blue-50">
                    {r.title}
                    {r.project_id !== projectId && <span className="ml-2 text-xs text-slate-500">{projectName(r.project_id)}</span>}
                  </button>
                </li>
              ))}
            </ul>
            <div className="flex justify-between">
              <button type="button" onClick={onRemove} className="rounded px-3 py-2 text-sm text-red-700 hover:bg-red-50">{t("remove")}</button>
              <button type="button" onClick={onCancel} className="rounded px-4 py-2 text-sm text-slate-700 hover:bg-slate-100">{tc("cancel")}</button>
            </div>
          </div>
        )}
      </div>
    </Modal>
  );
}
