"use client";

import { useEffect, useState } from "react";
import { Star } from "lucide-react";
import { useTranslations } from "next-intl";
import { api } from "@/lib/api";

// 페이지 별표(즐겨찾기) 켜고 끄기 (FR-156). 페이지 머리와 '즐겨찾기' 메뉴가 같이 쓴다.
// 한쪽에서 바꾸면 EVENT 로 다른 쪽 표시도 맞춘다.
const EVENT = "wiki:page-star";
type Detail = { pageId: number; starred: boolean };

type Props = { pageId: number; title: string; starred: boolean; size?: number; inMenu?: boolean };

export function PageStarButton({ pageId, title, starred, size = 18, inMenu = false }: Props) {
  const t = useTranslations("shell");
  const [busy, setBusy] = useState(false);
  const [on, setOn] = useState(starred);
  const [seen, setSeen] = useState(starred);
  if (seen !== starred) {
    setSeen(starred);
    setOn(starred);
  }

  useEffect(() => {
    const sync = (e: Event) => {
      const d = (e as CustomEvent<Detail>).detail;
      if (d.pageId === pageId) setOn(d.starred);
    };
    window.addEventListener(EVENT, sync);
    return () => window.removeEventListener(EVENT, sync);
  }, [pageId]);

  async function toggle() {
    if (busy) return;
    const next = !on;
    setOn(next);
    setBusy(true);
    try {
      await api(`/api/pages/${pageId}/star`, { method: next ? "PUT" : "DELETE" });
      window.dispatchEvent(new CustomEvent<Detail>(EVENT, { detail: { pageId, starred: next } }));
    } catch {
      setOn(!next);
    } finally {
      setBusy(false);
    }
  }

  return (
    <button
      type="button"
      onClick={toggle}
      {...(inMenu ? { role: "menuitemcheckbox", "aria-checked": on } : { "aria-pressed": on })}
      aria-label={on ? t("pageStar.unfavoriteNamed", { title }) : t("pageStar.favoriteNamed", { title })}
      title={on ? t("pageStar.unfavorite") : t("pageStar.favoriteHint")}
      className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-md transition-colors hover:bg-amber-50 ${on ? "text-amber-500" : "text-slate-400 hover:text-amber-500"}`}
    >
      <Star size={size} strokeWidth={2.25} fill={on ? "currentColor" : "none"} aria-hidden />
    </button>
  );
}
