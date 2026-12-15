"use client";

import { usePathname } from "next/navigation";
import { useTranslations } from "next-intl";
import { Clock, LayoutGrid, Lock, Star, type LucideIcon } from "lucide-react";
import { WikiLink } from "@/components/WikiLink";
import { FavoritesMenu } from "@/components/FavoritesMenu";
import { RecentMenu } from "@/components/RecentMenu";
import { SpacesMenu } from "@/components/SpacesMenu";

// 기본 메뉴 — 최근 · 즐겨찾기 · 스페이스 · 나만의 스페이스. 첫 화면 왼쪽 메뉴와 스페이스 사이드바 맨 위가 같이 쓴다

function Item({ href, label, icon: Icon, collapsed }: { href: string; label: string; icon: LucideIcon; collapsed: boolean }) {
  const on = usePathname() === href;
  return (
    <li>
      <WikiLink
        href={href}
        title={collapsed ? label : undefined}
        current={on}
        className={`flex h-9 items-center gap-3 rounded-md text-sm font-medium ${collapsed ? "justify-center" : "px-3"} ${
          on ? "bg-blue-100 text-blue-900" : "text-slate-700 hover:bg-slate-100"
        }`}
      >
        <Icon size={18} strokeWidth={2.25} aria-hidden />
        {collapsed ? <span className="sr-only">{label}</span> : <span>{label}</span>}
      </WikiLink>
    </li>
  );
}

export function MainNavItems({ collapsed = false }: { collapsed?: boolean }) {
  const t = useTranslations("shell");
  const pathname = usePathname();
  return (
    <ul className="flex flex-col gap-0.5">
      {/* 최근 — 누르면 팝업 메뉴, 그 아래 '모든 최근 항목 보기' 로 첫 화면 */}
      <li>
        <RecentMenu collapsed={collapsed} active={pathname === "/"} icon={<Clock size={18} strokeWidth={2.25} aria-hidden />} />
      </li>
      {/* 즐겨찾기 — 내가 별표한 페이지 팝업 메뉴 (FR-156) */}
      <li>
        <FavoritesMenu collapsed={collapsed} icon={<Star size={18} strokeWidth={2.25} aria-hidden />} />
      </li>
      {/* 스페이스 — 누르면 팝업 메뉴, 그 아래 '모든 스페이스 보기' 로 /spaces (FR-140) */}
      <li>
        <SpacesMenu variant="nav" collapsed={collapsed} active={pathname === "/spaces"} icon={<LayoutGrid size={18} strokeWidth={2.25} aria-hidden />} />
      </li>
      {/* 나만의 스페이스 (FR-145) — 개인 스페이스는 '모든 스페이스' 에 나오지 않고 여기서만 */}
      <Item href="/spaces/mine" label={t("mainNav.mySpaces")} icon={Lock} collapsed={collapsed} />
    </ul>
  );
}
