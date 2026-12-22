"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { CalendarRange } from "lucide-react";
import { ProjectAvatar } from "@/components/ProjectAvatar";
import { WikiLink } from "@/components/WikiLink";
import { useShell } from "@/components/WikiShell";
import { api, ApiError } from "@/lib/api";
import { formatKst } from "@/lib/types";

// 스페이스 대시보드 (FR-173, docs/design/06 §4-15-1) — 머리(이름 · 수 · 레이블) · 최근 업데이트 · 타임라인

type RecentPage = { id: number; title: string; updated_at: string; by_name: string; created: boolean };

const card = "rounded-xl border border-slate-200 bg-white";
const note = `${card} px-5 py-8 text-center text-sm`;

function Updates({ projectId }: { projectId: number }) {
  const t = useTranslations("pages.projectHome");
  const ts = useTranslations("shell");
  const tc = useTranslations("common");
  const [data, setData] = useState<{ pages?: RecentPage[]; error?: string } | null>(null);

  useEffect(() => {
    let alive = true;
    api<{ pages: RecentPage[] }>(`/api/projects/${projectId}/recent`)
      .then((r) => alive && setData(r))
      .catch((e) => alive && setData({ error: e instanceof ApiError ? e.message : t("updatesFailed") }));
    return () => {
      alive = false;
    };
  }, [projectId, t]);

  if (data === null) return <p className={`${note} text-slate-500`}>{tc("loading")}</p>;
  if (!data.pages) return <p className={`${note} text-red-700`}>{data.error}</p>;
  return (
    <ul className={`${card} divide-y divide-slate-100 overflow-hidden`}>
      {data.pages.map((p) => (
        <li key={p.id}>
          <WikiLink href={`/pages/${p.id}`} className="group block px-5 py-3 hover:bg-slate-50">
            <span className="block truncate font-semibold text-slate-900 group-hover:text-blue-700" title={p.title}>{p.title}</span>
            <span className="mt-1 block truncate text-xs text-slate-500">
              {ts.rich(p.created ? "home.createdBy" : "home.editedBy", {
                name: p.by_name,
                b: (c) => <span className="font-medium text-slate-700">{c}</span>,
              })}
              <span className="tabular-nums"> · {formatKst(p.updated_at)}</span>
            </span>
          </WikiLink>
        </li>
      ))}
    </ul>
  );
}

export default function ProjectHome() {
  const t = useTranslations("pages.projectHome");
  const tb = useTranslations("pages.timeline.board");
  const { id } = useParams<{ id: string }>();
  const { projectRows, treeLoaded, projects, timelines, upcomingDays, openNewPage, readOnlySpace } = useShell();
  const project = projects.find((p) => p.id === Number(id));

  if (project?.locked)
    return (
      <div className="mx-auto max-w-xl px-8 py-24 text-center">
        <h1 className="text-xl font-bold text-slate-900">{t("locked", { name: project.name })}</h1>
        <p className="mt-2 text-sm text-slate-600">
          {project.locked === "export" ? t("lockedExport") : t("lockedImport")}
        </p>
      </div>
    );
  if (projects.length && !project) return <p className="p-8 text-slate-600">{t("notFound")}</p>;
  if (!treeLoaded || !project) return null;

  return (
    <article className="mx-auto max-w-4xl px-8 py-8">
      <header className="flex items-center gap-4">
        <ProjectAvatar id={project.id} name={project.name} avatar={project.avatar} size="md" />
        <div className="min-w-0 flex-1">
          <h1 className="break-words text-2xl font-bold text-slate-900">{project.name}</h1>
          <p className="mt-1 text-sm text-slate-600">
            {t("counts", { pages: projectRows.length, timelines: timelines.length })}
            {project.owner && !project.owner.deleted && ` · ${t("owner", { name: project.owner.name })}`}
          </p>
          {project.labels.length > 0 && (
            <ul className="mt-2 flex flex-wrap gap-1.5">
              {project.labels.map((l) => (
                <li key={l} className="rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-700">{l}</li>
              ))}
            </ul>
          )}
        </div>
        {!readOnlySpace && (
          <button type="button" onClick={() => openNewPage(null)} className="shrink-0 rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800">
            {t("newPage")}
          </button>
        )}
      </header>

      <section aria-labelledby="space-updates-h" className="mt-8">
        <h2 id="space-updates-h" className="mb-3 text-lg font-bold text-slate-900">{t("updates")}</h2>
        {projectRows.length === 0 ? (
          <p className={`${note} text-slate-600`}>
            {t("empty", { name: project.name })}
            <span className="mt-1 block text-slate-500">{readOnlySpace ? t("readOnly") : t("startHint")}</span>
          </p>
        ) : (
          <Updates key={project.id} projectId={project.id} />
        )}
      </section>

      {timelines.length > 0 && (
        <section aria-labelledby="space-timelines-h" className="mt-8">
          <h2 id="space-timelines-h" className="mb-3 text-lg font-bold text-slate-900">{tb("section")}</h2>
          <ul className={`${card} divide-y divide-slate-100 overflow-hidden`}>
            {timelines.map((tl) => (
              <li key={tl.id}>
                <WikiLink href={`/projects/${project.id}/timelines/${tl.id}`} className="flex items-center gap-3 px-5 py-3 hover:bg-slate-50">
                  <CalendarRange size={18} aria-hidden className="shrink-0 text-slate-500" />
                  <span className="min-w-0 flex-1 truncate font-medium text-slate-900" title={tl.name}>{tl.name}</span>
                  {tl.upcoming > 0 && (
                    <span className="shrink-0 rounded-full bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-900 ring-1 ring-amber-200">
                      {tb("upcoming", { days: upcomingDays, count: tl.upcoming, kids: "no" })}
                    </span>
                  )}
                  <span className="shrink-0 text-sm text-slate-500">{tb("itemCount", { n: tl.items })}</span>
                </WikiLink>
              </li>
            ))}
          </ul>
        </section>
      )}
    </article>
  );
}
