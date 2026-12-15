"use client";

import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { ChevronDown, Clock, Lock, Plus, Star } from "lucide-react";
import { useTranslations } from "next-intl";
import { useShell } from "@/components/WikiShell";
import { ProjectAvatar } from "@/components/ProjectAvatar";
import { StarButton } from "@/components/StarButton";
import { NewProjectDialog } from "@/components/ProjectDialog";
import type { ProjectSummary } from "@/lib/types";

// '스페이스' 를 누르면 뜨는 작은 팝업 메뉴 — 별표한 것 · 최근 들어간 스페이스(RECENT_SPACES 개)를 보이고,
// 나머지는 아래 '모든 스페이스 보기' 로 /spaces (FR-140 · FR-142). 관리자(owner 이상)에게는 '스페이스 만들기' 도 보인다.
// 입력을 받는 팝업(모달)이 아니라 고르는 메뉴라, 바깥을 누르거나 Esc 를 누르거나 하나를 고르면 닫힌다. 배경을 잠그지 않는다.

/** 팝업에 보이는 최근 스페이스 수 (FR-142) — 화면 표시용 값이라 화면에 둔다 */
const RECENT_SPACES = 5;

type Props = {
  /** header: 상단 메뉴 단추(아래로 펼침) · nav: 첫 화면 왼쪽 메뉴 항목(오른쪽으로 펼침) */
  variant: "header" | "nav";
  collapsed?: boolean;
  active?: boolean;
  icon?: ReactNode;
};

export function SpacesMenu({ variant, collapsed = false, active = false, icon }: Props) {
  const t = useTranslations("shell");
  const { projects, navigate, canAdminProjects, reloadProjects } = useShell();
  const [open, setOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const menuId = useId();

  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        setOpen(false);
        button.current?.focus();
      }
    };
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const go = (href: string) => {
    setOpen(false);
    navigate(href);
  };

  // 남의 개인 스페이스(primary-owner 에게만 온다)는 이 메뉴에 두지 않는다 — '나만의 스페이스' 화면에서만 (FR-145)
  const mineOrPublic = projects.filter((p) => p.personal?.mine !== false);
  const starred = mineOrPublic.filter((p) => p.starred);
  const recent = mineOrPublic
    .filter((p) => p.visited_at)
    .sort((a, b) => (b.visited_at ?? "").localeCompare(a.visited_at ?? ""))
    .slice(0, RECENT_SPACES);
  const row = (p: ProjectSummary) => (
    <li key={p.id} className="flex items-center gap-1">
      <button
        type="button"
        role="menuitem"
        onClick={() => go(`/projects/${p.id}`)}
        disabled={!!p.locked}
        title={p.locked ? t("spaces.lockedHint") : p.name}
        className="flex min-w-0 flex-1 items-center gap-2.5 rounded-md px-2 py-1.5 text-left text-sm text-slate-800 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50"
      >
        <ProjectAvatar id={p.id} name={p.name} avatar={p.avatar} size="sm" />
        <span className="min-w-0 flex-1 truncate">{p.name}</span>
        {p.personal && <Lock size={12} strokeWidth={2.25} aria-label={t("spaces.personal")} className="shrink-0 text-slate-400" />}
      </button>
      {/* 스페이스로 이동하는 버튼과 나란히 둔다 — 눌러도 이동하지 않고 메뉴도 닫히지 않는다 (FR-138) */}
      <StarButton id={p.id} name={p.name} starred={p.starred} size={15} inMenu />
    </li>
  );

  const trigger =
    variant === "header" ? (
      <button
        ref={button}
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        className={`flex items-center gap-1 rounded px-2 py-1 text-sm hover:bg-slate-100 hover:text-slate-900 ${open ? "bg-slate-100 text-slate-900" : "text-slate-700"}`}
      >
        {t("spaces.title")}
        <ChevronDown size={14} strokeWidth={2.25} aria-hidden className={`transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
    ) : (
      <button
        ref={button}
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        aria-label={collapsed ? t("spaces.title") : undefined}
        title={collapsed ? t("spaces.title") : undefined}
        className={`flex h-9 w-full items-center gap-3 rounded-md text-sm font-medium ${collapsed ? "justify-center" : "px-3"} ${
          active || open ? "bg-blue-100 text-blue-900" : "text-slate-700 hover:bg-slate-100"
        }`}
      >
        {icon}
        {!collapsed && <span className="flex-1 text-left">{t("spaces.title")}</span>}
        {!collapsed && <ChevronDown size={14} strokeWidth={2.25} aria-hidden className={`-rotate-90 transition-transform ${open ? "rotate-0" : ""}`} />}
      </button>
    );

  return (
    <div ref={box} className="relative">
      {trigger}
      {open && (
        <div
          id={menuId}
          role="menu"
          aria-label={t("spaces.title")}
          className={`absolute z-40 flex w-80 flex-col overflow-hidden rounded-lg border border-slate-200 bg-white shadow-xl ${
            variant === "header" ? "left-0 top-full mt-1" : "left-full top-0 ml-2"
          }`}
        >
          <div className="max-h-96 overflow-y-auto overscroll-contain p-2">
            {starred.length > 0 && (
              <>
                <p className="flex items-center gap-1.5 px-2 pb-1 pt-1 text-xs font-semibold text-slate-500">
                  <Star size={12} strokeWidth={2.25} fill="currentColor" aria-hidden className="text-amber-500" />
                  {t("spaces.starred")}
                </p>
                <ul className="mb-2">{starred.map(row)}</ul>
              </>
            )}
            <p className="flex items-center gap-1.5 px-2 pb-1 pt-1 text-xs font-semibold text-slate-500">
              <Clock size={12} strokeWidth={2.25} aria-hidden />
              {t("spaces.recent")}
            </p>
            {recent.length ? (
              <ul>{recent.map(row)}</ul>
            ) : (
              <p className="px-2 py-2 text-sm text-slate-500">{t("spaces.recentEmpty")}</p>
            )}
          </div>
          <button
            type="button"
            role="menuitem"
            onClick={() => go("/spaces")}
            className="border-t border-slate-200 bg-slate-50 px-4 py-2.5 text-left text-sm font-semibold text-blue-700 hover:bg-blue-50"
          >
            {t("spaces.viewAll")}
          </button>
          {canAdminProjects && (
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                setOpen(false);
                setCreating(true);
              }}
              className="flex items-center gap-2 border-t border-slate-200 bg-slate-50 px-4 py-2.5 text-left text-sm font-semibold text-slate-800 hover:bg-blue-50"
            >
              <Plus size={16} strokeWidth={2.25} aria-hidden />
              {t("spaces.create")}
            </button>
          )}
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
    </div>
  );
}
