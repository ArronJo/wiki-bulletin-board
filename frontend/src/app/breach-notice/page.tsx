"use client";

import { ShieldAlert } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { ApiError } from "@/lib/api";
import { BreachNoticeBody, loadPublishedNotices, type BreachNoticeData } from "@/components/BreachNotice";
import { LanguageButton } from "@/components/LanguageDialog";
import { ErrorText } from "@/components/ui";

// 게시 중인 개인정보 유출 안내 (2026-12-07 요청자 지시 — 안내 화면과 조회 화면을 나눈다).
// 로그인 없이 보인다 (src/proxy.ts) — 계정이 없거나 로그인하지 못하는 사람도 정보주체다. 개별 통지 · 로그인 화면 카드에서 온다.
// 유출이 확인된 안내(offersLookup)에는 유출 항목 아래에 조회 화면(/breach-check?notice=번호)으로 가는 단추가 있다 — 같은 탭.
// 목록은 서버가 주소당 요청 수를 세므로 loadPublishedNotices 로 읽는다 (1분 동안 탭 안에서 함께 쓴다)
export default function BreachNoticePage() {
  const t = useTranslations("shell.breachNotice.page");
  const [notices, setNotices] = useState<BreachNoticeData[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    document.title = t("metaTitle");
  }, [t]);

  useEffect(() => {
    loadPublishedNotices()
      .then(setNotices)
      .catch((e) => setError(e instanceof ApiError ? e.message : t("loadFailed")));
  }, [t]);

  return (
    <main className="relative flex min-h-screen flex-col items-center gap-4 bg-slate-50 px-4 py-12">
      <div className="absolute right-4 top-4">
        <LanguageButton />
      </div>
      <div className="w-full max-w-2xl rounded-lg border border-slate-200 bg-white p-8 shadow-sm">
        <h1 className="flex items-center gap-2 text-xl font-bold text-slate-900">
          <ShieldAlert size={22} strokeWidth={2.25} aria-hidden className="shrink-0 text-red-700" />
          {t("title")}
        </h1>
        <ErrorText>{error}</ErrorText>
        {notices === null && !error && <p className="mt-4 text-sm text-slate-400">{t("loading")}</p>}
        {notices?.length === 0 && <p className="mt-4 text-sm text-slate-600">{t("none")}</p>}
        {notices && notices.length > 0 && (
          <div className="mt-2 divide-y divide-slate-200">
            {notices.map((n) => (
              <div key={n.id} className="py-6 last:pb-0">
                <BreachNoticeBody notice={n} lookupLink="sameTab" />
              </div>
            ))}
          </div>
        )}
      </div>
      <a href="/login" className="text-sm text-blue-700 hover:underline">
        {t("toLogin")}
      </a>
    </main>
  );
}
