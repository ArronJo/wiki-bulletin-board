"use client";

import { useMemo, useState } from "react";
import { Search, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { useShell } from "@/components/WikiShell";
import { ManageProjectDialog, NewProjectDialog } from "@/components/ProjectDialog";
import { formatKst } from "@/lib/types";
import { ProjectAvatar } from "@/components/ProjectAvatar";
import { StarButton } from "@/components/StarButton";

// 첫 화면 · 모든 스페이스 (FR-115 · FR-139, docs/design/06 §4-15). 코드 · API 이름은 project 그대로 (D-55)
// 표: 별표 · 스페이스 이름 · 레이블 · 소유자 · 작업(관리 — 관리자만)

const norm = (t: string) => t.normalize("NFC").toLowerCase().replace(/\s+/g, " ").trim();

export default function Spaces() {
  const t = useTranslations("shell");
  const { projects, canAdminProjects, reloadProjects, navigate } = useShell();
  const [creating, setCreating] = useState(false);
  const [managing, setManaging] = useState<number | null>(null);
  const [q, setQ] = useState("");

  // 이름 · 레이블 · 소유자로 거른다. 목록은 이미 받아 둔 것이라 서버에 묻지 않는다
  // 개인 스페이스는 여기 나오지 않는다 — '나만의 스페이스' 에서만 (FR-145)
  const spaces = useMemo(() => projects.filter((p) => !p.personal), [projects]);
  const shown = useMemo(() => {
    const k = norm(q);
    if (!k) return spaces;
    return spaces.filter((p) =>
      norm(p.name).includes(k) || p.labels.some((l) => norm(l).includes(k)) || (p.owner && norm(p.owner.name).includes(k)),
    );
  }, [spaces, q]);

  const th = "px-3 py-2.5 text-left text-xs font-semibold text-slate-600";
  return (
    <article className="mx-auto max-w-6xl px-8 py-8">
      <div className="flex items-center gap-3">
        <h1 className="flex-1 text-2xl font-bold text-slate-900">
          {t("allSpaces.title")} <span className="ml-1 text-base font-medium text-slate-500">{spaces.length}</span>
        </h1>
        {canAdminProjects && (
          <button type="button" onClick={() => setCreating(true)} className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800">
            {t("allSpaces.newSpace")}
          </button>
        )}
      </div>
      <p className="mt-1 text-sm text-slate-600">{t("allSpaces.desc")}</p>

      {spaces.length > 0 && (
        <div className="mt-5 flex items-center gap-3">
          <div className="relative w-full max-w-md">
            <Search size={16} strokeWidth={2.25} aria-hidden className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
            <input
              type="search"
              aria-label={t("allSpaces.searchLabel")}
              value={q}
              onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Escape" && q) {
                  e.preventDefault();
                  setQ("");
                }
              }}
              placeholder={t("allSpaces.searchPlaceholder")}
              maxLength={100}
              autoFocus
              className="w-full rounded-md border border-slate-300 bg-white py-2 pl-9 pr-9 text-sm outline-none placeholder:text-slate-400 focus:border-blue-600 focus:ring-2 focus:ring-blue-100 [&::-webkit-search-cancel-button]:hidden"
            />
            {q && (
              <button
                type="button"
                onClick={() => setQ("")}
                aria-label={t("allSpaces.clearSearch")}
                className="absolute right-2 top-1/2 flex h-6 w-6 -translate-y-1/2 items-center justify-center rounded text-slate-500 hover:bg-slate-100 hover:text-slate-800"
              >
                <X size={14} strokeWidth={2.5} aria-hidden />
              </button>
            )}
          </div>
          {q.trim() && (
            <span className="shrink-0 text-sm text-slate-500" aria-live="polite">
              {t.rich("allSpaces.filterCount", {
                total: spaces.length,
                shown: shown.length,
                b: (c) => <span className="font-semibold text-slate-800">{c}</span>,
              })}
            </span>
          )}
        </div>
      )}

      {spaces.length === 0 ? (
        <p className="mt-6 rounded-xl border border-slate-200 bg-white px-5 py-8 text-center text-sm text-slate-500">
          {canAdminProjects ? t("allSpaces.emptyAdmin") : t("allSpaces.emptyMember")}
        </p>
      ) : shown.length === 0 ? (
        <p className="mt-4 rounded-xl border border-slate-200 bg-white px-5 py-8 text-center text-sm text-slate-500">
          {t("allSpaces.noMatches", { q: q.trim() })}
        </p>
      ) : (
        <div className="mt-4 overflow-x-auto rounded-xl border border-slate-200 bg-white">
          <table className="w-full min-w-[720px] text-sm">
            <thead className="border-b border-slate-200 bg-slate-50">
              <tr>
                <th className="w-10 px-2 py-2.5"><span className="sr-only">{t("allSpaces.colStar")}</span></th>
                <th className={th}>{t("allSpaces.colName")}</th>
                <th className={`${th} w-[28%]`}>{t("allSpaces.colLabels")}</th>
                <th className={`${th} w-[16%]`}>{t("allSpaces.colOwner")}</th>
                {canAdminProjects && <th className={`${th} w-20 text-center`}>{t("allSpaces.colActions")}</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {shown.map((p) => (
                <tr key={p.id} className="group hover:bg-slate-50">
                  <td className="px-1 py-2 align-middle">
                    <StarButton id={p.id} name={p.name} starred={p.starred} />
                  </td>
                  <td className="px-3 py-2.5">
                    <button
                      type="button"
                      onClick={() => navigate(`/projects/${p.id}`)}
                      disabled={!!p.locked}
                      title={p.locked ? t("spaces.lockedHint") : undefined}
                      className="flex min-w-0 max-w-full items-center gap-3 text-left disabled:cursor-not-allowed disabled:opacity-60"
                    >
                      <ProjectAvatar id={p.id} name={p.name} avatar={p.avatar} size="md" />
                      <span className="min-w-0">
                        <span className="flex items-center gap-1.5">
                          <span className="truncate font-semibold text-slate-900 group-hover:text-blue-700" title={p.name}>{p.name}</span>
                          {p.is_editor && <span className="shrink-0 rounded-full bg-blue-50 px-1.5 text-[11px] font-medium text-blue-800 ring-1 ring-blue-200">{t("allSpaces.editor")}</span>}
                          {p.locked && (
                            <span className="shrink-0 rounded-full bg-amber-50 px-1.5 text-[11px] font-medium text-amber-900 ring-1 ring-amber-200">
                              {p.locked === "export" ? t("allSpaces.exporting") : t("allSpaces.importing")}
                            </span>
                          )}
                        </span>
                        <span className="mt-0.5 block truncate text-xs text-slate-500">
                          {t.rich("allSpaces.pageCount", {
                            count: p.page_count,
                            b: (c) => <span className="font-semibold tabular-nums text-slate-700">{c}</span>,
                          })}
                          {p.last_updated_at ? t("allSpaces.lastUpdated", { when: formatKst(p.last_updated_at) }) : t("allSpaces.noPagesYet")}
                        </span>
                      </span>
                    </button>
                  </td>
                  <td className="px-3 py-2.5">
                    {p.labels.length ? (
                      <span className="flex flex-wrap gap-1">
                        {p.labels.map((l) => (
                          <button
                            key={l}
                            type="button"
                            onClick={() => setQ(l)}
                            title={t("allSpaces.filterByLabel", { label: l })}
                            className="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-700 ring-1 ring-slate-200 hover:bg-blue-50 hover:text-blue-800 hover:ring-blue-200"
                          >
                            {l}
                          </button>
                        ))}
                      </span>
                    ) : (
                      <span className="text-xs text-slate-400">—</span>
                    )}
                  </td>
                  <td className="px-3 py-2.5">
                    {p.owner ? (
                      <span className="flex min-w-0 items-center gap-2">
                        <span aria-hidden className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-slate-200 text-[11px] font-bold text-slate-700">
                          {Array.from(p.owner.name.trim())[0] ?? "?"}
                        </span>
                        <span className={`truncate ${p.owner.deleted ? "text-slate-400 line-through" : "text-slate-800"}`} title={p.owner.deleted ? t("allSpaces.deletedUser") : undefined}>
                          {p.owner.name}
                        </span>
                      </span>
                    ) : (
                      <span className="text-xs text-slate-400">—</span>
                    )}
                  </td>
                  {canAdminProjects && (
                    <td className="px-3 py-2.5 text-center">
                      {!p.locked && (
                        <button
                          type="button"
                          onClick={() => setManaging(p.id)}
                          aria-label={t("sidebar.manageLabel", { name: p.name })}
                          className="rounded-md border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-600 transition-colors hover:border-blue-300 hover:bg-blue-50 hover:text-blue-700 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                        >
                          {t("sidebar.manage")}
                        </button>
                      )}
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {creating && (
        <NewProjectDialog
          onClose={() => setCreating(false)}
          onCreated={async (id) => {
            setCreating(false);
            await reloadProjects();
            navigate(`/projects/${id}`);
          }}
        />
      )}
      {managing !== null && (
        <ManageProjectDialog
          projectId={managing}
          onClose={() => setManaging(null)}
          onChanged={() => reloadProjects().catch(() => {})}
          onDeleted={() => {
            setManaging(null);
            reloadProjects().catch(() => {});
          }}
        />
      )}
    </article>
  );
}
