"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { api, ApiError } from "@/lib/api";
import type { PageWidthMode } from "@/lib/types";

// 페이지 가로 폭 (FR-153). 보기 · 편집 화면이 같은 class 를 써서 폭이 달라지지 않는다.

// 바꿀 때 폭이 0.2초 동안 부드럽게 넓어지고 좁아진다 (2026-12-01 요청자 지시). 'none' 은 애니메이션이 되지 않아 넓게는 100% 로 쓴다
// (블록 상자라 max-width: 100% 와 none 은 같은 폭이다). 움직임 줄이기를 켠 사용자에게는 바로 바뀐다
const WIDTH_MOTION = "transition-[max-width] duration-200 ease-out motion-reduce:transition-none";
export const PAGE_WIDTH_CLASS: Record<PageWidthMode, string> = { narrow: `max-w-4xl ${WIDTH_MOTION}`, wide: `max-w-full ${WIDTH_MOTION}` };

// 이름 · 설명은 messages/{ko,en}/editor.json pageWidth.<value> · pageWidth.<value>Title
const OPTIONS: PageWidthMode[] = ["narrow", "wide"];

export function PageWidthToggle({ pageId, value, onChange, onError }: {
  pageId: number;
  value: PageWidthMode;
  onChange: (v: PageWidthMode) => void;
  onError: (message: string) => void;
}) {
  const t = useTranslations("editor.pageWidth");
  const [busy, setBusy] = useState(false);

  async function pick(next: PageWidthMode) {
    if (next === value || busy) return;
    setBusy(true);
    try {
      await api(`/api/pages/${pageId}/width`, { method: "PUT", body: { width_mode: next } });
      onChange(next);
    } catch (e) {
      onError(e instanceof ApiError ? e.message : t("failed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div role="group" aria-label={t("label")} className="inline-flex h-9 shrink-0 rounded-md border border-slate-200 bg-white p-0.5">
      {OPTIONS.map((o) => (
        <button
          key={o}
          type="button"
          title={t(`${o}Title`)}
          aria-pressed={value === o}
          disabled={busy}
          onClick={() => pick(o)}
          className={`rounded px-2.5 text-xs font-medium transition-colors duration-200 motion-reduce:transition-none ${value === o ? "bg-slate-800 text-white" : "text-slate-600 hover:bg-slate-100"}`}
        >
          {t(o)}
        </button>
      ))}
    </div>
  );
}
