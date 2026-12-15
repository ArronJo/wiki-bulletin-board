"use client";

import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Globe } from "lucide-react";
import { LanguageDialog } from "@/components/LanguageDialog";
import { LOCALE_NAMES } from "../../../../../messages";

// 내 설정 — 나에게만 적용되는 설정. 지금은 화면 언어 하나 (다국어, FR-166).
// 언어는 팝업 목록에서 고른다 — 언어가 늘면 목록에 한 줄씩 더해진다 (components/LanguageDialog.tsx)
export default function MySettings() {
  const t = useTranslations("shell");
  const locale = useLocale();
  const [open, setOpen] = useState(false);
  return (
    <div className="mx-auto max-w-3xl px-10 py-6">
      <h1 className="text-2xl font-bold text-slate-900">{t("settings.title")}</h1>
      <p className="mt-1 text-sm text-slate-600">{t("settings.intro")}</p>
      <section aria-labelledby="set-lang" className="mt-6 rounded-lg border border-slate-200 bg-white">
        <div className="flex items-center gap-4 px-5 py-4">
          <Globe size={20} aria-hidden className="shrink-0 text-slate-400" />
          <div className="min-w-0 flex-1">
            <h2 id="set-lang" className="font-semibold text-slate-900">{t("settings.language")}</h2>
            <p className="mt-0.5 text-sm text-slate-600">{t("settings.languageHelp")}</p>
          </div>
          <span className="text-sm font-semibold text-slate-800" lang={locale}>{LOCALE_NAMES[locale]}</span>
          <button
            type="button"
            onClick={() => setOpen(true)}
            className="rounded border border-slate-300 px-3 py-1.5 text-sm text-slate-700 hover:bg-slate-50"
          >
            {t("settings.change")}
          </button>
        </div>
      </section>
      {open && <LanguageDialog onClose={() => setOpen(false)} onApplied={() => setOpen(false)} />}
    </div>
  );
}
