"use client";

import { useState } from "react";
import { Lock } from "lucide-react";
import { useTranslations } from "next-intl";
import { useShell } from "@/components/WikiShell";
import { ProjectAvatar } from "@/components/ProjectAvatar";
import { StarButton } from "@/components/StarButton";
import { api, ApiError } from "@/lib/api";
import { formatKst, type ProjectSummary } from "@/lib/types";

// 나만의 스페이스 (FR-145, docs/design/06 §4-20). 개인 스페이스는 '모든 스페이스' 에 나오지 않고 여기서만 보인다.
// 나와 primary-owner 만 볼 수 있다. primary-owner 에게는 아래에 다른 사람의 개인 스페이스가 보인다 (읽기 전용 · 열면 감사 로그)

export default function MySpace() {
  const t = useTranslations("shell");
  const { projects, me, reloadProjects, navigate } = useShell();
  const mine = projects.find((p) => p.personal?.mine);
  const others = projects.filter((p) => p.personal && !p.personal.mine).sort((a, b) => (a.owner?.name ?? "").localeCompare(b.owner?.name ?? ""));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function create() {
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ id: number }>("/api/projects/personal", { method: "POST", body: {} });
      await reloadProjects();
      navigate(`/projects/${r.id}`);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("mySpaces.createFailed"));
      setBusy(false);
    }
  }

  return (
    <article className="mx-auto max-w-4xl px-8 py-8">
      <h1 className="text-2xl font-bold text-slate-900">{t("mainNav.mySpaces")}</h1>
      <p className="mt-1 text-sm text-slate-600">
        {t("mySpaces.desc")}
      </p>
      {error && <p role="alert" className="mt-4 rounded bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}

      <section className="mt-6">
        {mine ? (
          <SpaceRow p={mine} onOpen={() => navigate(`/projects/${mine.id}`)} />
        ) : (
          <div className="rounded-lg border border-dashed border-slate-300 px-6 py-8 text-center">
            <Lock size={22} strokeWidth={2} aria-hidden className="mx-auto text-slate-400" />
            <p className="mt-2 text-sm text-slate-700">{t("mySpaces.empty")}</p>
            <button
              type="button"
              onClick={create}
              disabled={busy}
              className="mt-4 rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50"
            >
              {t("mySpaces.create")}
            </button>
            <p className="mt-2 text-xs text-slate-500">{t("mySpaces.nameHint", { name: me.display_name })}</p>
          </div>
        )}
      </section>

      {me.role === "primary-owner" && (
        <section className="mt-10">
          <h2 className="text-base font-semibold text-slate-900">
            {t("sidebar.personalOther")} <span className="ml-1 text-sm font-normal text-slate-500">{others.length}</span>
          </h2>
          {others.length > 0 && (
            <ul className="mt-3 space-y-2">
              {others.map((p) => (
                <li key={p.id}>
                  <SpaceRow p={p} onOpen={() => navigate(`/projects/${p.id}`)} showOwner />
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </article>
  );
}

function SpaceRow({ p, onOpen, showOwner = false }: { p: ProjectSummary; onOpen: () => void; showOwner?: boolean }) {
  const t = useTranslations("shell");
  return (
    <div className="flex items-center gap-3 rounded-lg border border-slate-200 bg-white px-4 py-3 hover:border-slate-300">
      <ProjectAvatar id={p.id} name={p.name} avatar={p.avatar} size="md" />
      <button type="button" onClick={onOpen} disabled={!!p.locked} className="min-w-0 flex-1 text-left disabled:opacity-50">
        <span className="flex items-center gap-1.5 truncate font-semibold text-slate-900 hover:text-blue-700">
          {p.name}
          <Lock size={13} strokeWidth={2.25} aria-label={t("spaces.personal")} className="shrink-0 text-slate-400" />
        </span>
        <span className="block text-xs text-slate-500">
          {showOwner && p.owner ? `${p.owner.deleted ? t("mySpaces.ownerDeleted", { name: p.owner.name }) : p.owner.name} · ` : ""}
          {t("mySpaces.pageCount", { count: p.page_count })}
          {p.last_updated_at ? t("mySpaces.lastUpdated", { when: formatKst(p.last_updated_at) }) : ""}
        </span>
      </button>
      {!showOwner && <StarButton id={p.id} name={p.name} starred={p.starred} />}
    </div>
  );
}
