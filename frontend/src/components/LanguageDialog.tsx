"use client";

import { useLocale, useTranslations } from "next-intl";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Check, Globe } from "lucide-react";
import { Modal } from "@/components/Modal";
import { api } from "@/lib/api";
import { LOCALE_NAMES, LOCALES, type Locale } from "../../messages";

/** 화면 언어를 서버에 알린다 — 쿠키를 받고, 로그인했으면 사용자 정보에도 남긴다 (PUT /api/auth/locale) */
export async function saveLocale(locale: Locale): Promise<void> {
  await api("/api/auth/locale", { method: "PUT", body: { locale }, redirectOnAuth: false });
}

// 화면 언어 고르기 팝업 (다국어). 언어가 늘어도 목록에 한 줄씩 더해지게 LOCALES 를 그대로 그린다.
// 고르고 '적용' 하면 화면을 서버에서 다시 그린다 — 서버 컴포넌트 · <html lang> · 오류 메시지가 함께 바뀐다.
// onClose 는 고르지 않고 닫을 때(X · Esc · 취소). first 면 첫 접속 안내 문구를 보인다
export function LanguageDialog({ onClose, onApplied, first = false }: { onClose: () => void; onApplied?: (l: Locale) => void; first?: boolean }) {
  const t = useTranslations("common");
  const current = useLocale();
  const router = useRouter();
  const [picked, setPicked] = useState<Locale>(current);
  const [busy, setBusy] = useState(false);

  async function apply() {
    setBusy(true);
    try {
      await saveLocale(picked);
      onApplied?.(picked);
      router.refresh();
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title={t("languageDialog.title")} onClose={onClose}>
      {first && <p className="mb-3 text-sm text-slate-600">{t("languageDialog.firstIntro")}</p>}
      <ul role="radiogroup" aria-label={t("language")} className="divide-y divide-slate-100 overflow-hidden rounded-md border border-slate-200">
        {LOCALES.map((l) => (
          <li key={l}>
            <button
              type="button"
              role="radio"
              aria-checked={picked === l}
              lang={l}
              onClick={() => setPicked(l)}
              className={`flex w-full items-center gap-3 px-4 py-3 text-left text-sm ${picked === l ? "bg-blue-50 font-semibold text-blue-900" : "text-slate-800 hover:bg-slate-50"}`}
            >
              <span className="flex-1">{LOCALE_NAMES[l]}</span>
              {l === current && <span className="text-xs font-normal text-slate-500">{t("languageDialog.current")}</span>}
              {picked === l && <Check size={16} aria-hidden className="text-blue-700" />}
            </button>
          </li>
        ))}
      </ul>
      <div className="mt-4 flex justify-end gap-2">
        <button type="button" onClick={onClose} className="rounded border border-slate-300 px-4 py-2 text-sm text-slate-700 hover:bg-slate-50">
          {t("cancel")}
        </button>
        <button type="button" disabled={busy} onClick={apply} className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
          {t("languageDialog.apply")}
        </button>
      </div>
    </Modal>
  );
}

/** 지금 언어 이름 + 지구본 — 누르면 언어 고르기 팝업 (로그인 화면 오른쪽 위 · 최초 설정 팝업) */
export function LanguageButton({ className = "" }: { className?: string }) {
  const t = useTranslations("common");
  const locale = useLocale();
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-label={t("languageDialog.open", { name: LOCALE_NAMES[locale] })}
        className={`inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-700 shadow-sm hover:bg-slate-50 ${className}`}
      >
        <Globe size={15} aria-hidden className="text-slate-500" />
        {LOCALE_NAMES[locale]}
      </button>
      {open && <LanguageDialog onClose={() => setOpen(false)} onApplied={() => setOpen(false)} />}
    </>
  );
}
