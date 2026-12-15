"use client";

import { useLocale, useTranslations } from "next-intl";

// 시스템 설정의 켜기 · 끄기 스위치와 '지금: 켜짐' 줄 — 설정 화면 · IP 차단 칸이 같이 쓴다

export function Switch({ on, labelledBy, disabled, onChange }: { on: boolean; labelledBy: string; disabled: boolean; onChange: () => void }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-labelledby={labelledBy}
      disabled={disabled}
      onClick={onChange}
      className={`relative mt-1 inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors disabled:opacity-50 ${on ? "bg-blue-700" : "bg-slate-300"}`}
    >
      <span className={`inline-block h-5 w-5 rounded-full bg-white shadow transition-transform ${on ? "translate-x-5" : "translate-x-0.5"}`} />
    </button>
  );
}

/** '지금: 켜짐 · 기본값: off' + 오른쪽 끝에 바꾼 시각. 기본값은 서버가 준다 (system_api.SETTINGS)
 * value — 켜기 · 끄기가 아닌 값(보관 일수 등)일 때 보일 글자와 기본값인지 */
export function StatusLine({ label, on, at, def, value }: { label: string; on: boolean; at: string | null | undefined; def?: string; value?: { text: string; isDefault: boolean } }) {
  const t = useTranslations("settings.status");
  const dateLocale = useLocale() === "en" ? "en-US" : "ko-KR";
  const same = value ? value.isDefault : (def === "on") === on;
  const when = (time: string) => (value ? t("changedAt", { time }) : t(on ? "turnedOnAt" : "turnedOffAt", { time }));
  return (
    <p className="flex flex-wrap items-center gap-x-1 border-t border-slate-200 bg-slate-50 px-5 py-2 text-sm text-slate-700">
      {label}: <b className={on ? "text-blue-800" : "text-slate-900"}>{value ? value.text : on ? t("on") : t("off")}</b>
      {def && (
        <span className={`ml-2 rounded px-1.5 py-0.5 text-xs ${same ? "bg-slate-200 text-slate-600" : "bg-amber-100 text-amber-900"}`}>
          {t("default", { value: def })}
        </span>
      )}
      <span className="ml-auto text-xs text-slate-500">
        {at ? when(new Date(at).toLocaleString(dateLocale)) : t("neverChanged")}
      </span>
    </p>
  );
}
