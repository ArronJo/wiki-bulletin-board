"use client";

import { useCallback, useEffect, useSyncExternalStore } from "react";
import { PanelLeftClose, PanelLeftOpen } from "lucide-react";
import { useTranslations } from "next-intl";

// 왼쪽 메뉴 접기 · 펼치기. 사이드바가 있는 모든 화면이 이 버튼과 같은 상태를 쓴다.
// 접은 상태는 이 브라우저에만 기억한다 (사람마다 편의 설정)
const KEY = "wiki.home.nav.collapsed";
const EVENT = "wiki:sidebar";

function read(): boolean {
  try {
    return localStorage.getItem(KEY) === "1";
  } catch {
    return false;
  }
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener(EVENT, onChange);
  window.addEventListener("storage", onChange); // 다른 탭에서 바꾼 것도 따라간다
  return () => {
    window.removeEventListener(EVENT, onChange);
    window.removeEventListener("storage", onChange);
  };
}

export function useSidebarCollapsed(): [boolean, () => void] {
  const collapsed = useSyncExternalStore(subscribe, read, () => false);
  const toggle = useCallback(() => {
    try {
      localStorage.setItem(KEY, read() ? "0" : "1");
    } catch {}
    window.dispatchEvent(new Event(EVENT));
  }, []);
  return [collapsed, toggle];
}

// 왼쪽 메뉴가 지금 화면에 있는가 — 첫 화면 메뉴(HomeNav)가 떠 있는 동안 알린다. 상단바가 접기 버튼을 보일지 정한다
// (스페이스 사이드바는 WikiShell 이 직접 안다). 메뉴가 없는 화면(관리 등)에서는 버튼을 숨긴다
let mounted = 0;
const PRESENT = "wiki:sidebar-present";
function subscribePresent(onChange: () => void): () => void {
  window.addEventListener(PRESENT, onChange);
  return () => window.removeEventListener(PRESENT, onChange);
}

export function useSidebarPresent(): boolean {
  return useSyncExternalStore(subscribePresent, () => mounted > 0, () => false);
}

/** 왼쪽 메뉴를 그리는 부품이 부른다 — 떠 있는 동안 상단바에 접기 버튼이 보인다 */
export function useSidebarMounted(): void {
  useEffect(() => {
    mounted += 1;
    window.dispatchEvent(new Event(PRESENT));
    return () => {
      mounted -= 1;
      window.dispatchEvent(new Event(PRESENT));
    };
  }, []);
}

// 접기 · 펼치기 버튼 — 상단바 로고 왼쪽에 둔다 (메뉴 맨 위 한 줄을 비워 페이지 목록이 한 줄 더 보이게, 2026-11-24 요청자 지시)
export function SidebarToggle({ collapsed, onToggle }: { collapsed: boolean; onToggle: () => void }) {
  const t = useTranslations("shell");
  const Icon = collapsed ? PanelLeftOpen : PanelLeftClose;
  const label = collapsed ? t("sidebar.expand") : t("sidebar.collapse");
  return (
    <button
      type="button"
      onClick={onToggle}
      aria-expanded={!collapsed}
      aria-label={label}
      title={label}
      className="-ml-1 flex h-8 w-8 shrink-0 items-center justify-center rounded text-slate-600 hover:bg-slate-100 hover:text-slate-900"
    >
      <Icon size={18} strokeWidth={2.25} aria-hidden />
    </button>
  );
}
