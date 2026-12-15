"use client";

import { WikiLink } from "@/components/WikiLink";
import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { api, ApiError } from "@/lib/api";
import { searchPattern } from "@/lib/searchMatch";

// 검색 결과 (FR-91~93, docs/design/06 §4-7)
type Result = { id: number; title: string; project: { id: number; name: string } | null; path: string[]; snippet: string };

function Highlight({ text, q }: { text: string; q: string }) {
  // 띄어쓰기 · 문장부호 · 가운뎃점을 건너뛰어 찾은 결과도 칠한다 (FR-92-1) — '수립운용' 이 '수립ㆍ운용' 에 칠해진다
  const pattern = searchPattern(q);
  if (!pattern) return <>{text}</>;
  const parts: React.ReactNode[] = [];
  let i = 0;
  let k = 0;
  for (const m of text.matchAll(pattern)) {
    parts.push(text.slice(i, m.index));
    parts.push(<mark key={k++} className="rounded bg-yellow-100 px-0.5">{m[0]}</mark>);
    i = m.index + m[0].length;
  }
  parts.push(text.slice(i));
  return <>{parts}</>;
}

function SearchResults() {
  const t = useTranslations("shell");
  const q = (useSearchParams().get("q") ?? "").trim();
  const [data, setData] = useState<{ q: string; results?: Result[]; error?: string } | null>(null);
  const cur = data?.q === q ? data : null;

  useEffect(() => {
    if (!q) return;
    api<{ results: Result[] }>(`/api/search?q=${encodeURIComponent(q)}`)
      .then((r) => setData({ q, results: r.results }))
      .catch((e) => setData({ q, error: e instanceof ApiError ? e.message : t("search.failed") }));
  }, [q, t]);

  return (
    <div className="mx-auto max-w-4xl px-10 py-6">
      <h1 className="text-2xl font-bold text-slate-900">{t("search.title", { q })}</h1>
      {!q && <p className="mt-6 text-slate-500">{t("search.enterQuery")}</p>}
      {cur?.error && <p role="alert" className="mt-4 rounded bg-red-50 px-3 py-2 text-sm text-red-800">{cur.error}</p>}
      {q && !cur && <p className="mt-6 text-slate-400">{t("search.searching")}</p>}
      {cur?.results?.length === 0 && <p className="mt-6 text-slate-500">{t("search.noResults")}</p>}
      <ul className="mt-6 space-y-5">
        {cur?.results?.map((r) => (
          <li key={r.id}>
            <p className="text-xs text-slate-500">{[r.project?.name ?? "", ...r.path].filter(Boolean).join(" › ")}</p>
            {/* 검색어를 함께 넘긴다 — 페이지가 그 낱말이 있는 곳으로 스크롤하고 칠한다 (FR-163) */}
            <WikiLink href={`/pages/${r.id}?q=${encodeURIComponent(q)}`} className="text-lg font-semibold text-blue-700 hover:underline">
              <Highlight text={r.title} q={q} />
            </WikiLink>
            {r.snippet && (
              <p className="mt-1 text-sm text-slate-700">
                <Highlight text={r.snippet} q={q} />
              </p>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function SearchPage() {
  return (
    <Suspense>
      <SearchResults />
    </Suspense>
  );
}
