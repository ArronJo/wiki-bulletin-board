"use client";

import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { ChevronDown, FileText, History, Users } from "lucide-react";
import { useTranslations } from "next-intl";
import { useShell } from "@/components/WikiShell";
import { api, ApiError } from "@/lib/api";

// 왼쪽 메뉴 '최근' 을 누르면 뜨는 작은 팝업 메뉴 — 내 최근 작업 · 다른 분들의 최신 업데이트를 RECENT_ROWS 개씩 보이고,
// 나머지는 아래 '모든 최근 항목 보기' 로 첫 화면(/). 스페이스 메뉴(SpacesMenu)와 같은 방식이다:
// 입력을 받는 팝업(모달)이 아니라 고르는 메뉴라, 바깥을 누르거나 Esc 를 누르거나 하나를 고르면 닫힌다. 배경을 잠그지 않는다.

/** 묶음마다 보이는 페이지 수 — 화면 표시용 값이라 화면에 둔다 */
const RECENT_ROWS = 5;

type Row = { id: number; title: string; project_name: string };
type Section = { pages: Row[] } | { error: string };
type Lists = { mine?: Section; others?: Section };

async function load(url: string, fallback: string): Promise<Section> {
  try {
    const r = await api<{ pages: Row[] }>(url);
    return { pages: r.pages.slice(0, RECENT_ROWS) };
  } catch (e) {
    return { error: e instanceof ApiError ? e.message : fallback };
  }
}

type Props = { collapsed?: boolean; active?: boolean; icon?: ReactNode };

export function RecentMenu({ collapsed = false, active = false, icon }: Props) {
  const t = useTranslations("shell");
  const tc = useTranslations("common");
  const { navigate } = useShell();
  const [open, setOpen] = useState(false);
  const [lists, setLists] = useState<Lists>({});
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const loadNo = useRef(0); // 빠르게 다시 열었을 때 늦게 온 옛 응답을 버린다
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

  const toggle = () => {
    if (open) {
      setOpen(false);
      return;
    }
    setOpen(true);
    setLists({}); // 열 때마다 새로 읽는다 — 방금 저장한 페이지가 바로 보이게
    const no = ++loadNo.current;
    void load("/api/recent", t("recent.loadFailed")).then((mine) => {
      if (no === loadNo.current) setLists((l) => ({ ...l, mine }));
    });
    void load("/api/recent/updates", t("recent.loadFailed")).then((others) => {
      if (no === loadNo.current) setLists((l) => ({ ...l, others }));
    });
  };

  const go = (href: string) => {
    setOpen(false);
    navigate(href);
  };

  const section = (s: Section | undefined, empty: string) => {
    if (!s) return <p className="px-2 py-2 text-sm text-slate-500">{tc("loading")}</p>;
    if ("error" in s) return <p role="alert" className="px-2 py-2 text-sm text-red-700">{s.error}</p>;
    if (!s.pages.length) return <p className="px-2 py-2 text-sm text-slate-500">{empty}</p>;
    return (
      <ul>
        {s.pages.map((p) => (
          <li key={p.id}>
            <button
              type="button"
              role="menuitem"
              onClick={() => go(`/pages/${p.id}`)}
              title={`${p.title} · ${p.project_name}`}
              className="flex w-full min-w-0 items-center gap-2.5 rounded-md px-2 py-1.5 text-left hover:bg-slate-100"
            >
              <FileText size={16} strokeWidth={2.25} aria-hidden className="shrink-0 text-slate-400" />
              {/* 한 줄로 '스페이스 - 페이지'. 둘 다 길면 스페이스 이름을 먼저 줄인다 */}
              <span className="flex min-w-0 flex-1 items-baseline gap-1">
                <span className="max-w-[45%] shrink-0 truncate text-xs text-slate-500">{p.project_name}</span>
                <span aria-hidden className="shrink-0 text-xs text-slate-500">-</span>
                <span className="min-w-0 flex-1 truncate text-sm text-slate-800">{p.title}</span>
              </span>
            </button>
          </li>
        ))}
      </ul>
    );
  };

  return (
    <div ref={box} className="relative">
      <button
        ref={button}
        type="button"
        onClick={toggle}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        aria-label={collapsed ? t("recent.title") : undefined}
        title={collapsed ? t("recent.title") : undefined}
        className={`flex h-9 w-full items-center gap-3 rounded-md text-sm font-medium ${collapsed ? "justify-center" : "px-3"} ${
          active || open ? "bg-blue-100 text-blue-900" : "text-slate-700 hover:bg-slate-100"
        }`}
      >
        {icon}
        {!collapsed && <span className="flex-1 text-left">{t("recent.title")}</span>}
        {!collapsed && <ChevronDown size={14} strokeWidth={2.25} aria-hidden className={`-rotate-90 transition-transform ${open ? "rotate-0" : ""}`} />}
      </button>
      {open && (
        <div
          id={menuId}
          role="menu"
          aria-label={t("recent.title")}
          className="absolute left-full top-0 z-40 ml-2 flex w-80 flex-col overflow-hidden rounded-lg border border-slate-200 bg-white shadow-xl"
        >
          <div className="max-h-96 overflow-y-auto overscroll-contain p-2">
            <p className="flex items-center gap-1.5 px-2 pb-1 pt-1 text-xs font-semibold text-slate-500">
              <History size={12} strokeWidth={2.25} aria-hidden />
              {t("recent.mine")}
            </p>
            <div className="mb-2">{section(lists.mine, t("recent.mineEmpty"))}</div>
            <p className="flex items-center gap-1.5 px-2 pb-1 pt-1 text-xs font-semibold text-slate-500">
              <Users size={12} strokeWidth={2.25} aria-hidden />
              {t("recent.others")}
            </p>
            {section(lists.others, t("recent.othersEmpty"))}
          </div>
          <button
            type="button"
            role="menuitem"
            onClick={() => go("/")}
            className="border-t border-slate-200 bg-slate-50 px-4 py-2.5 text-left text-sm font-semibold text-blue-700 hover:bg-blue-50"
          >
            {t("recent.viewAll")}
          </button>
        </div>
      )}
    </div>
  );
}
