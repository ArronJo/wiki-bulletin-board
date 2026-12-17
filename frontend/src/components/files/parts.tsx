"use client";

import { useId, useState } from "react";
import { useTranslations } from "next-intl";
import { REASON_MIN, reasonLength } from "@/lib/files";

// 파일 관리 화면들이 같이 쓰는 조각 — 사유 입력칸 · 미리보기 그림

/** 사유가 글자 수 범위 안인가 (안내용 — 판정은 서버가 한다) */
export function reasonOk(raw: string, max: number): boolean {
  const n = reasonLength(raw);
  return n >= REASON_MIN && n <= max;
}

/** 사유 입력칸 + 글자 수 */
export function ReasonField({ label, value, onChange, max, autoFocus }: { label: string; value: string; onChange: (v: string) => void; max: number; autoFocus?: boolean }) {
  const t = useTranslations("pages.files");
  const id = useId();
  const n = reasonLength(value);
  const bad = value.trim() !== "" && (n < REASON_MIN || n > max);
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-medium text-slate-700">
        {label}
      </label>
      <textarea
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        rows={3}
        required
        autoFocus={autoFocus}
        placeholder={t("reasonPlaceholder", { min: REASON_MIN, max })}
        className="w-full resize-y rounded border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20"
      />
      <p className={`mt-0.5 text-right text-xs ${bad ? "text-red-700" : "text-slate-500"}`}>{t("reasonCount", { count: n, max })}</p>
    </div>
  );
}

/** 미리보기 그림. 못 불러오면(삭제된 파일 410 등) 자리표시 */
export function FileThumb({ src, alt, mime }: { src: string; alt: string; mime?: string }) {
  const t = useTranslations("pages.files");
  const [broken, setBroken] = useState(false);
  if (mime === "application/octet-stream") {
    // 첨부 파일 (2026-12-17) — 미리보기를 그리지 않는다. 확장자(4자까지)나 '파일' 표시만
    const ext = /\.([A-Za-z0-9]{1,4})$/.exec(alt)?.[1]?.toUpperCase();
    return <span className="flex h-10 w-14 items-center justify-center rounded border border-slate-200 bg-slate-50 text-[10px] font-semibold text-slate-500">{ext ?? t("fileBadge")}</span>;
  }
  if (broken) {
    return <span className="flex h-10 w-14 items-center justify-center rounded border border-dashed border-slate-300 bg-slate-50 text-[10px] leading-tight text-slate-400">{t("thumbMissing")}</span>;
  }
  // eslint-disable-next-line @next/next/no-img-element -- 위키 서버의 이미지 API 를 그대로 쓴다 (최적화 서버를 거치지 않는다)
  return <img src={src} alt={alt} loading="lazy" onError={() => setBroken(true)} className="h-10 w-14 rounded border border-slate-200 bg-white object-cover" />;
}
