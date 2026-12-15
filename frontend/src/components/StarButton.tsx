"use client";

import { useState } from "react";
import { Star } from "lucide-react";
import { useTranslations } from "next-intl";
import { api } from "@/lib/api";
import { useShell } from "@/components/WikiShell";

// 스페이스 별표(즐겨찾기) 켜고 끄기 (FR-138). 별표한 스페이스는 첫 화면 왼쪽 메뉴에 모인다
// inMenu: 스페이스 팝업 메뉴 안의 항목 — 스크린리더에 메뉴의 켜고 끄는 항목으로 알린다
export function StarButton({ id, name, starred, size = 18, inMenu = false }: { id: number; name: string; starred: boolean; size?: number; inMenu?: boolean }) {
  const t = useTranslations("shell");
  const { reloadProjects } = useShell();
  const [busy, setBusy] = useState(false);
  const [on, setOn] = useState(starred);
  const [seen, setSeen] = useState(starred);
  if (seen !== starred) {
    setSeen(starred);
    setOn(starred);
  }

  async function toggle() {
    if (busy) return;
    const next = !on;
    setOn(next);
    setBusy(true);
    try {
      await api(`/api/projects/${id}/star`, { method: next ? "PUT" : "DELETE" });
      await reloadProjects();
    } catch {
      setOn(!next);
    } finally {
      setBusy(false);
    }
  }

  const label = on ? t("star.unstarNamed", { name }) : t("star.starNamed", { name });
  return (
    <button
      type="button"
      onClick={toggle}
      {...(inMenu ? { role: "menuitemcheckbox", "aria-checked": on } : { "aria-pressed": on })}
      aria-label={label}
      title={on ? t("star.unstar") : t("star.starHint")}
      className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-md transition-colors hover:bg-amber-50 ${on ? "text-amber-500" : "text-slate-400 hover:text-amber-500"}`}
    >
      <Star size={size} strokeWidth={2.25} fill={on ? "currentColor" : "none"} aria-hidden />
    </button>
  );
}
