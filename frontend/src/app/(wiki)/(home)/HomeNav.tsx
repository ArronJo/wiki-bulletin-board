"use client";

import { Star } from "lucide-react";
import { useTranslations } from "next-intl";
import { WikiLink } from "@/components/WikiLink";
import { ProjectAvatar } from "@/components/ProjectAvatar";
import { useShell } from "@/components/WikiShell";
import { MainNavItems } from "@/components/MainNav";
import { useSidebarCollapsed, useSidebarMounted } from "@/components/SidebarToggle";

// 첫 화면 왼쪽 메뉴
export function HomeNav() {
  const t = useTranslations("shell");
  const { projects } = useShell();
  const starred = projects.filter((p) => p.starred && p.personal?.mine !== false);
  const [collapsed] = useSidebarCollapsed();
  useSidebarMounted(); // 상단바 로고 왼쪽 접기 버튼이 이 메뉴를 접고 편다

  return (
    <nav
      aria-label={t("homeNav.label")}
      className={`flex shrink-0 flex-col border-r border-slate-200 bg-white transition-[width] duration-150 ${collapsed ? "w-14" : "w-60"}`}
    >
      <div className="px-2 pt-2">
        <MainNavItems collapsed={collapsed} />
      </div>

      {/* 별표한 스페이스 (FR-138) — 스페이스 목록 · 스페이스 머리의 ☆ 로 붙이고 뗀다 */}
      <div className={`mt-5 min-h-0 flex-1 overflow-y-auto pb-3 px-2`}>
        {collapsed ? (
          <div className="mb-1 flex justify-center text-amber-500" title={t("homeNav.starred")}>
            <Star size={14} strokeWidth={2.25} fill="currentColor" aria-hidden />
          </div>
        ) : (
          <p className="mb-1 flex items-center gap-1.5 px-3 text-xs font-semibold text-slate-500">
            <Star size={13} strokeWidth={2.25} fill="currentColor" aria-hidden className="text-amber-500" />
            {t("homeNav.starred")}
          </p>
        )}
        {starred.length === 0 ? (
          !collapsed && <p className="px-3 py-1 text-xs leading-5 text-slate-400">{t("homeNav.empty")}</p>
        ) : (
          <ul className="flex flex-col gap-0.5" aria-label={t("homeNav.starred")}>
            {starred.map((p) => (
              <li key={p.id}>
                <WikiLink
                  href={`/projects/${p.id}`}
                  title={collapsed ? p.name : p.locked ? t("homeNav.locked") : undefined}
                  className={`flex h-9 items-center gap-2.5 rounded-md text-sm text-slate-700 hover:bg-slate-100 ${collapsed ? "justify-center" : "px-3"} ${p.locked ? "opacity-60" : ""}`}
                >
                  <ProjectAvatar id={p.id} name={p.name} avatar={p.avatar} size="sm" />
                  {collapsed ? <span className="sr-only">{p.name}</span> : <span className="truncate">{p.name}</span>}
                </WikiLink>
              </li>
            ))}
          </ul>
        )}
      </div>
    </nav>
  );
}
