"use client";

import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { ChevronDown, FileText } from "lucide-react";
import { useTranslations } from "next-intl";
import { useShell } from "@/components/WikiShell";
import { PageStarButton } from "@/components/PageStarButton";
import { api, ApiError } from "@/lib/api";

// 왼쪽 메뉴 '즐겨찾기' — 내가 별표한 페이지를 최근 별표 순으로 보이는 팝업 메뉴 (FR-156).
// 고르는 메뉴라 바깥을 누르거나 Esc 를 누르거나 하나를 고르면 닫힌다. 배경을 잠그지 않는다.
// 메뉴에서 별표를 끈 줄은 다시 켤 수 있게 남겨 두고, 다음에 열 때 빠진다.

type Row = { id: number; title: string; project_name: string };
type List = { pages: Row[]; limit: number } | { error: string };

export function FavoritesMenu({ collapsed = false, icon }: { collapsed?: boolean; icon?: ReactNode }) {
  const t = useTranslations("shell");
  const tc = useTranslations("common");
  const { navigate } = useShell();
  const [open, setOpen] = useState(false);
  const [list, setList] = useState<List | null>(null);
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
    setList(null); // 열 때마다 새로 읽는다
    const no = ++loadNo.current;
    api<{ pages: Row[]; limit: number }>("/api/favorites")
      .then((r) => {
        if (no === loadNo.current) setList(r);
      })
      .catch((e) => {
        if (no === loadNo.current) setList({ error: e instanceof ApiError ? e.message : t("favorites.loadFailed") });
      });
  };

  const go = (href: string) => {
    setOpen(false);
    navigate(href);
  };

  let content: ReactNode;
  if (!list) content = <p className="px-2 py-2 text-sm text-slate-500">{tc("loading")}</p>;
  else if ("error" in list) content = <p role="alert" className="px-2 py-2 text-sm text-red-700">{list.error}</p>;
  else if (!list.pages.length) content = <p className="px-2 py-2 text-sm text-slate-500">{t("favorites.empty")}</p>;
  else
    content = (
      <>
        <ul>
          {list.pages.map((p) => (
            <li key={p.id} className="flex items-center gap-1">
              <button
                type="button"
                role="menuitem"
                onClick={() => go(`/pages/${p.id}`)}
                title={`${p.title} · ${p.project_name}`}
                className="flex min-w-0 flex-1 items-center gap-2.5 rounded-md px-2 py-1.5 text-left hover:bg-slate-100"
              >
                <FileText size={16} strokeWidth={2.25} aria-hidden className="shrink-0 text-slate-400" />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm text-slate-800">{p.title}</span>
                  <span className="block truncate text-xs text-slate-500">{p.project_name}</span>
                </span>
              </button>
              <PageStarButton pageId={p.id} title={p.title} starred size={15} inMenu />
            </li>
          ))}
        </ul>
        {list.pages.length >= list.limit && <p className="px-2 pt-2 text-xs text-slate-500">{t("favorites.limit", { limit: list.limit })}</p>}
      </>
    );

  return (
    <div ref={box} className="relative">
      <button
        ref={button}
        type="button"
        onClick={toggle}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        aria-label={collapsed ? t("favorites.title") : undefined}
        title={collapsed ? t("favorites.title") : undefined}
        className={`flex h-9 w-full items-center gap-3 rounded-md text-sm font-medium ${collapsed ? "justify-center" : "px-3"} ${
          open ? "bg-blue-100 text-blue-900" : "text-slate-700 hover:bg-slate-100"
        }`}
      >
        {icon}
        {!collapsed && <span className="flex-1 text-left">{t("favorites.title")}</span>}
        {!collapsed && <ChevronDown size={14} strokeWidth={2.25} aria-hidden className={`-rotate-90 transition-transform ${open ? "rotate-0" : ""}`} />}
      </button>
      {open && (
        <div
          id={menuId}
          role="menu"
          aria-label={t("favorites.title")}
          className="absolute left-full top-0 z-40 ml-2 w-80 overflow-hidden rounded-lg border border-slate-200 bg-white shadow-xl"
        >
          <div className="max-h-96 overflow-y-auto overscroll-contain p-2">{content}</div>
        </div>
      )}
    </div>
  );
}
