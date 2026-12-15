"use client";

import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { useShell } from "@/components/WikiShell";
import { WikiLink } from "@/components/WikiLink";
import { api, ApiError } from "@/lib/api";
import { formatKst } from "@/lib/types";
import { ProjectAvatar } from "@/components/ProjectAvatar";

// 첫 화면 · 최근 — 위: 내가 만들거나 고친 페이지 (FR-136), 아래: 다른 사람이 최근 저장한 페이지 (FR-137). docs/design/06 §4-15

type RecentPage = {
  id: number;
  title: string;
  project_id: number;
  project_name: string;
  my_saved_at: string;
  i_created: boolean;
  updated_at: string;
  updated_by_name: string;
};

type UpdatePage = {
  id: number;
  title: string;
  project_id: number;
  project_name: string;
  saved_at: string;
  by_name: string;
  created: boolean;
  excerpt: string;
};

function Updates() {
  const t = useTranslations("shell");
  const tc = useTranslations("common");
  const { projects } = useShell();
  const [data, setData] = useState<{ pages?: UpdatePage[]; limit?: number; error?: string } | null>(null);

  useEffect(() => {
    api<{ pages: UpdatePage[]; limit: number }>("/api/recent/updates")
      .then((r) => setData(r))
      .catch((e) => setData({ error: e instanceof ApiError ? e.message : t("home.updatesLoadFailed") }));
  }, [t]);

  return (
    <section aria-labelledby="updates-h" className="mt-12">
      <h2 id="updates-h" className="text-xl font-bold text-slate-900">{t("home.updatesTitle")}</h2>
      <p className="mt-1 text-sm text-slate-600">
        {t("home.updatesDesc")}
        {data?.limit ? t("home.upToLimit", { limit: data.limit }) : ""}
      </p>
      <div className="mt-4">
        {data === null ? (
          <p className="rounded-xl border border-slate-200 bg-white px-5 py-8 text-center text-sm text-slate-500">{tc("loading")}</p>
        ) : data.error ? (
          <p className="rounded-xl border border-slate-200 bg-white px-5 py-8 text-center text-sm text-red-700">{data.error}</p>
        ) : !data.pages?.length ? (
          <p className="rounded-xl border border-slate-200 bg-white px-5 py-8 text-center text-sm text-slate-500">{t("home.updatesEmpty")}</p>
        ) : (
          <ul className="divide-y divide-slate-100 overflow-hidden rounded-xl border border-slate-200 bg-white">
            {data.pages.map((r) => {
              const space = projects.find((p) => p.id === r.project_id);
              return (
                <li key={r.id}>
                  <WikiLink href={`/pages/${r.id}`} className="group block px-5 py-4 hover:bg-slate-50">
                    <span className="flex min-w-0 items-center gap-1.5 text-xs text-slate-500">
                      <ProjectAvatar id={r.project_id} name={r.project_name} avatar={space?.avatar} size="sm" />
                      <span className="truncate">{r.project_name}</span>
                    </span>
                    <span className="mt-1.5 block truncate font-semibold text-slate-900 group-hover:text-blue-700" title={r.title}>
                      {r.title}
                    </span>
                    {r.excerpt ? (
                      <span className="mt-1 line-clamp-3 text-sm leading-6 text-slate-600">{r.excerpt}</span>
                    ) : (
                      <span className="mt-1 block text-sm text-slate-400">{t("home.noBody")}</span>
                    )}
                    <span className="mt-2.5 flex items-center gap-2 text-xs text-slate-500">
                      <span aria-hidden className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-slate-200 text-[11px] font-bold text-slate-700">
                        {Array.from(r.by_name.trim())[0] ?? "?"}
                      </span>
                      <span>
                        {t.rich(r.created ? "home.createdBy" : "home.editedBy", {
                          name: r.by_name,
                          b: (c) => <span className="font-medium text-slate-800">{c}</span>,
                        })}
                      </span>
                      <span aria-hidden>·</span>
                      <span className="tabular-nums">{formatKst(r.saved_at)}</span>
                    </span>
                  </WikiLink>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </section>
  );
}

export default function Recent() {
  const t = useTranslations("shell");
  const tc = useTranslations("common");
  const { projects } = useShell();
  const [data, setData] = useState<{ pages?: RecentPage[]; limit?: number; error?: string } | null>(null);

  useEffect(() => {
    api<{ pages: RecentPage[]; limit: number }>("/api/recent")
      .then((r) => setData(r))
      .catch((e) => setData({ error: e instanceof ApiError ? e.message : t("home.recentLoadFailed") }));
  }, [t]);

  return (
    <article className="mx-auto max-w-4xl px-8 py-8">
      <h1 className="text-2xl font-bold text-slate-900">{t("home.recentTitle")}</h1>
      <p className="mt-1 text-sm text-slate-600">
        {t("home.recentDesc")}
        {data?.limit ? t("home.upToLimit", { limit: data.limit }) : ""}
      </p>
      <div className="mt-6">
        {data === null ? (
          <p className="rounded-xl border border-slate-200 bg-white px-5 py-8 text-center text-sm text-slate-500">{tc("loading")}</p>
        ) : data.error ? (
          <p className="rounded-xl border border-slate-200 bg-white px-5 py-8 text-center text-sm text-red-700">{data.error}</p>
        ) : !data.pages?.length ? (
          <p className="rounded-xl border border-slate-200 bg-white px-5 py-8 text-center text-sm text-slate-500">
            {t.rich("home.recentEmpty", {
              link: (c) => (
                <WikiLink href="/spaces" className="text-blue-700 hover:underline">
                  {c}
                </WikiLink>
              ),
            })}
          </p>
        ) : (
          <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {data.pages.map((r) => {
              const space = projects.find((p) => p.id === r.project_id);
              const othersAfter = r.updated_at > r.my_saved_at;
              return (
                <li key={r.id} className="min-w-0">
                  <WikiLink
                    href={`/pages/${r.id}`}
                    className="group flex h-full flex-col rounded-xl border border-slate-200 bg-white p-4 transition hover:-translate-y-0.5 hover:border-slate-300 hover:shadow-md"
                  >
                    <span className="flex min-w-0 items-center gap-1.5 text-xs text-slate-500">
                      <ProjectAvatar id={r.project_id} name={r.project_name} avatar={space?.avatar} size="sm" />
                      <span className="truncate">{r.project_name}</span>
                    </span>
                    <span className="mt-2 line-clamp-2 font-semibold text-slate-900 group-hover:text-blue-700" title={r.title}>
                      {r.title}
                    </span>
                    <span className="mt-auto pt-3 text-xs text-slate-500">
                      <span className="font-medium text-slate-700">{r.i_created ? t("home.iCreated") : t("home.iEdited")}</span>
                      <span className="tabular-nums"> · {formatKst(r.my_saved_at)}</span>
                      {othersAfter && <span className="mt-0.5 block truncate">{t("home.editedAfter", { name: r.updated_by_name })}</span>}
                    </span>
                  </WikiLink>
                </li>
              );
            })}
          </ul>
        )}
      </div>
      <Updates />
    </article>
  );
}
