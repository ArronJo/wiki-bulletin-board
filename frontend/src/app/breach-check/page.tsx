"use client";

import { ShieldAlert } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useState, type FormEvent } from "react";
import { api, ApiError } from "@/lib/api";
import { BREACH_NOTICE_PATH, BreachItemChips, loadPublishedNotices, type BreachNoticeData } from "@/components/BreachNotice";
import { LanguageButton } from "@/components/LanguageDialog";
import { ErrorText, Field, PrimaryButton, TextInput } from "@/components/ui";

// 개인별 유출 항목 조회 (2026-12-07 요청자 지시, backend/app/breach_notice_api.py 머리말의 세 번째 표).
// 개별 통지를 받은 사람이 이 주소로 바로 들어오거나, 안내 화면(/breach-notice)의 단추로 온다 (?notice=번호 면 그 안내를 골라 둔다).
// 로그인 없이 보인다 (src/proxy.ts). 위키 계정이 없는 사람도 대상자일 수 있다. 안내 본문은 안내 화면에만 둔다 (2026-12-07 요청자 지시).
// - 식별값 + 조회 코드가 모두 맞아야 자기 유출 항목이 보인다. 틀린 까닭은 서버가 가르지 않는다
// - 서버가 요청 수를 센다: 같은 주소가 1분 안에 여러 번 조회하면 그 주소의 조회를 막는다 (429 — 서버 문구를 그대로 보인다).
//   그래서 이 화면은 조회를 스스로 부르지 않는다 (버튼을 누를 때만). 입력값은 주소 · 저장소에 남기지 않는다
type Found = { found: true; notice_id: number; kind: "breach" | "possible"; title: string; items: string };
type Result = Found | { found: false };

export default function BreachCheck() {
  const t = useTranslations("shell.breachNotice.check");
  const [notices, setNotices] = useState<BreachNoticeData[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [noticeId, setNoticeId] = useState<number | null>(null);
  const [key, setKey] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<Result | null>(null);

  useEffect(() => {
    document.title = t("metaTitle");
  }, [t]);

  useEffect(() => {
    loadPublishedNotices()
      .then((list) => {
        setNotices(list);
        const want = Number(new URLSearchParams(window.location.search).get("notice"));
        const pick = list.find((n) => n.has_lookup && n.id === want) ?? list.find((n) => n.has_lookup);
        setNoticeId(pick?.id ?? null);
      })
      .catch((e) => setLoadError(e instanceof ApiError ? e.message : t("loadFailed")));
  }, [t]);

  const lookups = notices?.filter((n) => n.has_lookup) ?? [];

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy || noticeId === null) return;
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      setResult(await api<Result>(`/api/breach-notices/${noticeId}/lookup`, { method: "POST", body: { key, code }, redirectOnAuth: false, fresh: true }));
      setCode(""); // 조회 코드를 화면에 남기지 않는다
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("failed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="relative flex min-h-screen flex-col items-center gap-4 bg-slate-50 px-4 py-12">
      <div className="absolute right-4 top-4">
        <LanguageButton />
      </div>
      <div className="w-full max-w-xl rounded-lg border border-slate-200 bg-white p-8 shadow-sm">
        <h1 className="flex items-center gap-2 text-xl font-bold text-slate-900">
          <ShieldAlert size={22} strokeWidth={2.25} aria-hidden className="shrink-0 text-red-700" />
          {t("title")}
        </h1>
        <ErrorText>{loadError}</ErrorText>
        {notices?.length === 0 && <p className="mt-4 text-sm text-slate-600">{t("none")}</p>}
        {notices && notices.length > 0 && lookups.length === 0 && <p className="mt-4 text-sm text-slate-600">{t("noLookup")}</p>}
        {lookups.length > 0 && (
          <form onSubmit={submit} className="mt-3 space-y-4">
            <p className="text-sm leading-relaxed text-slate-600">{t("intro")}</p>
            {lookups.length > 1 && (
              <Field label={t("notice")}>
                <select
                  value={noticeId ?? ""}
                  onChange={(e) => (setNoticeId(Number(e.target.value)), setResult(null))}
                  className="w-full rounded border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20"
                >
                  {lookups.map((n) => (
                    <option key={n.id} value={n.id}>
                      {n.title}
                    </option>
                  ))}
                </select>
              </Field>
            )}
            <div>
              <Field label={t("key")}>
                <TextInput value={key} onChange={(e) => setKey(e.target.value)} maxLength={200} autoComplete="off" spellCheck={false} required autoFocus />
              </Field>
              <p className="mt-1 text-xs text-slate-500">{t("keyHint")}</p>
            </div>
            <Field label={t("code")}>
              <TextInput value={code} onChange={(e) => setCode(e.target.value)} maxLength={40} placeholder={t("codePlaceholder")} autoComplete="off" autoCapitalize="characters" spellCheck={false} className="font-mono tracking-wider" required />
            </Field>
            <p className="rounded bg-amber-50 px-3 py-2 text-xs leading-relaxed text-amber-900">{t("limit")}</p>
            <ErrorText>{error}</ErrorText>
            {result?.found === false && (
              <p role="status" className="rounded bg-slate-100 px-3 py-2 text-sm text-slate-800">
                {t("notFound")}
              </p>
            )}
            {result?.found && (
              <div role="status" className="rounded border border-red-200 bg-red-50 px-4 py-3">
                <p className="text-sm font-bold text-red-900">{t("foundTitle")}</p>
                <div className="mt-3 text-sm leading-relaxed text-slate-900">
                  <BreachItemChips text={result.items} size="lg" />
                </div>
                <p className="mt-2 text-xs text-slate-600">{t("foundNote")}</p>
              </div>
            )}
            <PrimaryButton disabled={busy || !key.trim() || !code.trim()}>{busy ? t("busy") : t("submit")}</PrimaryButton>
          </form>
        )}
      </div>
      <div className="flex gap-6 text-sm">
        <a href={BREACH_NOTICE_PATH} className="text-blue-700 hover:underline">
          {t("backToNotice")}
        </a>
        <a href="/login" className="text-blue-700 hover:underline">
          {t("toLogin")}
        </a>
      </div>
    </main>
  );
}
