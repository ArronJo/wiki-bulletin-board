"use client";

import { useTranslations } from "next-intl";
import { WikiLink } from "@/components/WikiLink";
import { useShell } from "@/components/WikiShell";
import type { PageDetail } from "@/lib/types";

// 경로(breadcrumb) — 프로젝트 › 상위 › 현재 (FR-12 · FR-116)
export function Breadcrumb({ page }: { page: Pick<PageDetail, "ancestors" | "title" | "id"> }) {
  const t = useTranslations("pages.breadcrumb");
  const { rows, projects } = useShell();
  const projectId = rows.find((r) => r.id === page.id)?.project_id;
  const project = projects.find((p) => p.id === projectId);
  const items = [
    { key: "project", href: project ? `/projects/${project.id}` : "/", title: project?.name ?? t("space") },
    ...page.ancestors.map((a) => ({ key: String(a.id), href: `/pages/${a.id}`, title: a.title })),
  ];
  return (
    <nav aria-label={t("label")} className="flex flex-wrap items-center gap-1 text-sm text-slate-500">
      {items.map((a) => (
        <span key={a.key} className="flex items-center gap-1">
          <WikiLink href={a.href} className="hover:text-blue-700 hover:underline">
            {a.title}
          </WikiLink>
          <span aria-hidden>›</span>
        </span>
      ))}
      <span className="text-slate-700">{page.title}</span>
    </nav>
  );
}
