"use client";

import { useMemo } from "react";
import { useParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { CalendarRange } from "lucide-react";
import { useShell } from "@/components/WikiShell";
import type { TimelineSummary } from "@/components/TimelineNameDialog";

// 스페이스의 타임라인 모음 (FR-170) — 접은 왼쪽 메뉴의 달력 아이콘이 여기로 온다. 목록은 WikiShell 이 받아 둔 것을 쓴다
export default function TimelinesHome() {
  const t = useTranslations("pages.timeline.board");
  const { id } = useParams<{ id: string }>();
  const { projects, timelines, navigate, openNewTimeline, readOnlySpace } = useShell();
  const project = projects.find((p) => p.id === Number(id));
  // 하위 타임라인은 부모 바로 아래에 들여 쓴다 (2026-12-03). 부모가 목록에 없으면 맨 위로
  const ordered = useMemo(() => {
    const ids = new Set(timelines.map((tl) => tl.id));
    const kids = new Map<number | null, TimelineSummary[]>();
    for (const tl of timelines) {
      const key = tl.parent_id !== null && ids.has(tl.parent_id) ? tl.parent_id : null;
      kids.set(key, [...(kids.get(key) ?? []), tl]);
    }
    const out: { tl: TimelineSummary; depth: number }[] = [];
    const walk = (parent: number | null, depth: number) => {
      for (const tl of kids.get(parent) ?? []) {
        out.push({ tl, depth });
        walk(tl.id, depth + 1);
      }
    };
    walk(null, 0);
    return out;
  }, [timelines]);

  return (
    <div className="mx-auto max-w-3xl px-8 py-8">
      <div className="flex items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">{t("section")}</h1>
          <p className="mt-1 text-sm text-slate-600">{t("homeSubtitle", { name: project?.name ?? "" })}</p>
        </div>
        {!readOnlySpace && (
          <button type="button" onClick={() => openNewTimeline()} className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800">
            {t("createTitle")}
          </button>
        )}
      </div>
      {timelines.length === 0 ? (
        <p className="mt-8 rounded-lg border border-dashed border-slate-300 bg-white px-6 py-10 text-center text-sm text-slate-500">{t("homeEmpty")}</p>
      ) : (
        <ul className="mt-6 divide-y divide-slate-100 rounded-lg border border-slate-200 bg-white">
          {ordered.map(({ tl, depth }) => (
            <li key={tl.id}>
              <button type="button" onClick={() => navigate(`/projects/${id}/timelines/${tl.id}`)} style={{ paddingLeft: 16 + depth * 24 }} className="flex w-full items-center gap-3 py-3 pr-4 text-left hover:bg-slate-50">
                <CalendarRange size={18} aria-hidden className="shrink-0 text-slate-500" />
                <span className="min-w-0 flex-1 truncate font-medium text-slate-900">{tl.name}</span>
                <span className="shrink-0 text-sm text-slate-500">{t("itemCount", { n: tl.items })}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
