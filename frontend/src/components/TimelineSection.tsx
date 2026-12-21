"use client";

import { useId, useMemo, useState } from "react";
import { useTranslations } from "next-intl";
import { CalendarPlus, CalendarRange } from "lucide-react";
import { MenuButton } from "@/components/CreateMenu";
import type { TimelineSummary } from "@/components/TimelineNameDialog";

// 스페이스 왼쪽 메뉴의 '타임라인' 묶음 (2026-12-02) — 페이지의 '콘텐츠' 묶음처럼 이름을 누르면 접고 펴고,
// 오른쪽 '+' 로 새 타임라인을 만든다. 아래에 이 스페이스의 타임라인이 만든 순서로 늘어선다.
// 하위 타임라인 (2026-12-03 요청자 지시) — 페이지 트리처럼 줄 앞 화살표로 접고 펴고, 줄에 마우스를 올리면 나오는 '+' 로
// 그 아래에 만든다. 단계 상한은 서버 값(depth_max, policy.TIMELINE_DEPTH_MAX)
// 오른쪽 숫자 (2026-12-03 요청자 지시) — 전체 항목 수는 숨기고, 곧 시작하는 일정(서버 upcoming, policy.TIMELINE_UPCOMING_DAYS)이
// 있을 때만 색 숫자로 띄운다. 접은 타임라인은 숨은 하위의 수까지 더한다. 색만으로 알리지 않게 글(title · aria-label)을 붙인다

type Props = {
  timelines: TimelineSummary[];
  activeId: number | null;
  canCreate: boolean;
  depthMax: number;
  upcomingDays: number;
  onOpen: (id: number) => void;
  onCreate: (parent?: { id: number; name: string }) => void;
};

const COLLAPSED_KEY = "wiki.timelines.collapsed"; // 접은 타임라인 번호 — 처음에는 모두 펼쳐 둔다

function loadCollapsed(): Set<number> {
  if (typeof window === "undefined") return new Set();
  try {
    return new Set(JSON.parse(localStorage.getItem(COLLAPSED_KEY) ?? "[]") as number[]);
  } catch {
    return new Set();
  }
}

export function TimelineSection({ timelines, activeId, canCreate, depthMax, upcomingDays, onOpen, onCreate }: Props) {
  const t = useTranslations("pages.timeline.board");
  const [open, setOpen] = useState(true);
  const [collapsed, setCollapsed] = useState<Set<number>>(loadCollapsed);
  const bodyId = useId();

  // 부모 번호 → 하위 목록 (만든 순서 그대로). 부모가 목록에 없으면 맨 위로 둔다
  const children = useMemo(() => {
    const ids = new Set(timelines.map((tl) => tl.id));
    const m = new Map<number | null, TimelineSummary[]>();
    for (const tl of timelines) {
      const key = tl.parent_id !== null && ids.has(tl.parent_id) ? tl.parent_id : null;
      m.set(key, [...(m.get(key) ?? []), tl]);
    }
    return m;
  }, [timelines]);

  /** 이 타임라인과 그 아래 전부의 곧 시작 수 */
  function upcomingAll(tl: TimelineSummary): number {
    return (children.get(tl.id) ?? []).reduce((n, k) => n + upcomingAll(k), tl.upcoming ?? 0);
  }

  function toggle(id: number) {
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      try {
        localStorage.setItem(COLLAPSED_KEY, JSON.stringify([...next]));
      } catch {}
      return next;
    });
  }

  function rows(parent: number | null, depth: number) {
    return (children.get(parent) ?? []).map((tl) => {
      const kids = children.get(tl.id) ?? [];
      const expanded = kids.length > 0 && !collapsed.has(tl.id);
      const active = activeId === tl.id;
      const soon = kids.length > 0 && !expanded ? upcomingAll(tl) : (tl.upcoming ?? 0); // 접혀 있으면 숨은 하위까지
      const soonLabel = soon ? t("upcoming", { days: upcomingDays, count: soon, kids: kids.length > 0 && !expanded ? "yes" : "no" }) : "";
      return (
        <li key={tl.id} role="treeitem" aria-expanded={kids.length ? expanded : undefined} aria-selected={active}>
          <div
            style={{ paddingLeft: depth ? depth * 16 - 4 : 4 }} // 페이지 트리(PageTree)와 같은 들여쓰기
            className={`group flex h-8 items-center rounded text-sm ${active ? "bg-blue-100 font-semibold text-blue-900" : "text-slate-800 hover:bg-slate-100"}`}
          >
            <button
              type="button"
              onClick={() => toggle(tl.id)}
              aria-label={expanded ? t("collapse", { name: tl.name }) : t("expand", { name: tl.name })}
              className={`flex h-6 w-6 shrink-0 items-center justify-center rounded text-slate-500 hover:bg-slate-300/60 ${kids.length ? "" : "invisible"}`}
            >
              <span className={`inline-block text-[10px] transition-transform ${expanded ? "rotate-90" : ""}`}>▶</span>
            </button>
            <button
              type="button"
              onClick={() => onOpen(tl.id)}
              aria-current={active ? "page" : undefined}
              className="flex min-w-0 flex-1 items-center gap-2 px-1 py-1 text-left"
            >
              <span className="min-w-0 flex-1 truncate" title={tl.name}>{tl.name}</span>
              {soon > 0 && (
                <span title={soonLabel} className="shrink-0 rounded-full bg-amber-100 px-1.5 text-[11px] font-semibold tabular-nums text-amber-800">
                  <span aria-hidden>{soon}</span>
                  <span className="sr-only">{soonLabel}</span>
                </span>
              )}
            </button>
            {canCreate && depth + 1 < depthMax && (
              <MenuButton
                label={t("createUnderLabel", { name: tl.name })}
                items={[{ icon: CalendarPlus, label: t("createChildTitle"), desc: t("createUnder", { name: tl.name }), onSelect: () => onCreate({ id: tl.id, name: tl.name }) }]}
                size={15}
                placement="right"
                className={(o) => `mr-1 h-6 w-6 shrink-0 items-center justify-center rounded text-slate-500 hover:bg-slate-300/60 group-hover:flex ${o ? "flex bg-slate-300/60" : "hidden"}`}
              />
            )}
          </div>
          {expanded && <ul role="group">{rows(tl.id, depth + 1)}</ul>}
        </li>
      );
    });
  }

  return (
    <section aria-label={t("section")} className="shrink-0 pb-3">
      <div className="flex items-center gap-1 px-3 pb-1 pt-1">
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          aria-controls={bodyId}
          className="flex min-w-0 flex-1 items-center gap-1.5 rounded px-1 py-1 text-left text-sm font-semibold text-slate-700 hover:bg-slate-100 hover:text-slate-900"
        >
          <CalendarRange size={16} strokeWidth={2.25} aria-hidden className="shrink-0 text-slate-500" />
          {t("section")}
        </button>
        {canCreate && (
          <MenuButton
            label={t("createTitle")}
            items={[{ icon: CalendarPlus, label: t("createTitle"), desc: t("createTopDesc"), onSelect: () => onCreate() }]}
            className={(o) => `flex h-6 w-6 shrink-0 items-center justify-center rounded ${o ? "bg-blue-100 text-blue-900" : "text-slate-500 hover:bg-slate-100 hover:text-slate-800"}`}
          />
        )}
      </div>
      <div id={bodyId} hidden={!open} className="max-h-52 overflow-auto pb-1 pl-2">
        {timelines.length === 0 ? (
          <p className="px-3 py-1 text-xs text-slate-500">{t("none")}</p>
        ) : (
          <ul role="tree" aria-label={t("section")} className="px-2">{rows(null, 0)}</ul>
        )}
      </div>
    </section>
  );
}
