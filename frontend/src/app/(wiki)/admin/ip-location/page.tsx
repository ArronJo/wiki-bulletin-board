"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Search, Upload } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { formatKst } from "@/lib/types";
import { Modal } from "@/components/Modal";

// IP 위치 데이터 (FR-159-2 · 159-3) — 지금 DB 에 들어 있는 판 · 검색(IP 주소 · 나라 · 지역 · 도시, 좁혀 들어가기).
// 관리자는 '업로드' 로 DB-IP City Lite CSV(.csv · .csv.gz)를 넣는다 — 초기화 후 새로 넣기 · 합치기.
// 파일 받기는 scripts/fetch-db-ip.sh (인터넷이 되는 PC)

type Location = { scope: "local" | "private" | "public" | "unknown"; country: string | null; region: string | null; city: string | null; label: string };
type Source = { provider: string; file: string; sha256: string; ranges: number; places: number; loaded_at: string; attribution: { text: string; href: string } };
type Overview = {
  source: Source | null;
  countries: { country: string; places: number }[];
  can_upload: boolean;
  running_job: string | null;
  upload_max_bytes: number;
};
type Job = { id: string; state: "running" | "done" | "failed"; phase: string | null; done: number; message: string | null; result: { mode: string; ranges: number } | null };
type Scope = { q: string; country?: string; region?: string };
type SearchResult = {
  ip: { ip: string; location: Location } | null;
  regions: { country: string; region: string; cities: number }[];
  cities: { country: string; region: string; city: string }[];
  more: { regions?: boolean; cities?: boolean };
  limit: number;
};
type Mode = "replace" | "merge";

const POLL_MS = 1000; // 넣는 작업 진행률을 묻는 간격 — 화면 표시용

type Locale = ReturnType<typeof useLocale>; // "ko" | "en"
const numLocale = (lang: Locale) => (lang === "en" ? "en-US" : "ko-KR");

function mb(bytes: number, lang: Locale): string {
  return `${Math.round(bytes / 1024 / 1024).toLocaleString(numLocale(lang))}MB`;
}

// 업로드 팝업 — 공통 팝업 틀(Modal): 우측 상단 닫기 · Esc · 배경 클릭으로 안 닫힘 · 배경 스크롤 잠금 · 딤
function UploadDialog({ maxBytes, onStarted, onClose }: { maxBytes: number; onStarted: (job: string) => void; onClose: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [mode, setMode] = useState<Mode>("replace");
  const [sent, setSent] = useState<number | null>(null); // 올린 바이트 (올리는 중일 때만)
  const [error, setError] = useState<string | null>(null);
  const xhr = useRef<XMLHttpRequest | null>(null);
  const t = useTranslations("settings.ipLocation.dialog");
  const tp = useTranslations("settings.ipLocation");
  const tc = useTranslations("common");
  const lang = useLocale();

  useEffect(() => () => xhr.current?.abort(), []);

  function start() {
    if (!file) return;
    if (file.size > maxBytes) {
      setError(t("tooLarge", { max: mb(maxBytes, lang) }));
      return;
    }
    setError(null);
    setSent(0);
    // 올린 양을 보이려고 fetch 대신 XMLHttpRequest — 같은 출처 · 같은 쿠키로 간다
    const req = new XMLHttpRequest();
    xhr.current = req;
    req.open("POST", `/api/ip-location/upload?mode=${mode}&name=${encodeURIComponent(file.name)}`);
    req.setRequestHeader("Content-Type", "application/octet-stream");
    req.upload.onprogress = (e) => setSent(e.loaded);
    req.onload = () => {
      xhr.current = null;
      let data: { job_id?: string; message?: string } = {};
      try {
        data = JSON.parse(req.responseText);
      } catch {
        // 응답이 JSON 이 아니면 아래에서 일반 오류로
      }
      if (req.status === 200 && data.job_id) {
        onStarted(data.job_id);
        return;
      }
      setSent(null);
      setError(data.message ?? t("failedHttp", { status: req.status }));
    };
    req.onerror = () => {
      xhr.current = null;
      setSent(null);
      setError(t("failedNetwork"));
    };
    req.send(file);
  }

  const busy = sent !== null;
  return (
    <Modal title={t("title")} onClose={onClose}>
      <div className="space-y-4 text-sm">
        <div>
          <label htmlFor="ipl-file" className="block font-medium text-slate-800">{t("file")}</label>
          <input
            id="ipl-file"
            type="file"
            accept=".csv,.gz,text/csv,application/gzip"
            disabled={busy}
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="mt-1 block w-full text-sm"
          />
          <p className="mt-1 text-xs text-slate-500">
            {t.rich("fileHelp", { max: mb(maxBytes, lang), code: (c) => <code>{c}</code> })}
          </p>
        </div>
        <fieldset disabled={busy}>
          <legend className="font-medium text-slate-800">{t("mode")}</legend>
          <label className="mt-2 flex gap-2">
            <input type="radio" name="ipl-mode" checked={mode === "replace"} onChange={() => setMode("replace")} className="mt-1" />
            <span>
              <span className="font-medium text-slate-900">{t("replace")}</span>
              <span className="block text-xs text-slate-600">{t("replaceDesc")}</span>
            </span>
          </label>
          <label className="mt-2 flex gap-2">
            <input type="radio" name="ipl-mode" checked={mode === "merge"} onChange={() => setMode("merge")} className="mt-1" />
            <span>
              <span className="font-medium text-slate-900">{t("merge")}</span>
              <span className="block text-xs text-slate-600">{t("mergeDesc")}</span>
            </span>
          </label>
        </fieldset>
        {busy && file && (
          <div aria-live="polite">
            <div className="h-2 overflow-hidden rounded bg-slate-200">
              <div className="h-full bg-blue-600" style={{ width: `${Math.min(100, Math.round(((sent ?? 0) / file.size) * 100))}%` }} />
            </div>
            <p className="mt-1 text-xs text-slate-600">{t("progress", { sent: mb(sent ?? 0, lang), total: mb(file.size, lang) })}</p>
          </div>
        )}
        {error && <p role="alert" className="rounded bg-red-50 px-3 py-2 text-red-800">{error}</p>}
        <div className="flex justify-end gap-2 pt-2">
          <button type="button" onClick={onClose} className="rounded px-4 py-2 text-slate-700 hover:bg-slate-100">
            {busy ? t("abortClose") : tc("cancel")}
          </button>
          <button type="button" onClick={start} disabled={!file || busy} className="rounded bg-blue-600 px-4 py-2 font-medium text-white hover:bg-blue-700 disabled:opacity-50">
            {tp("upload")}
          </button>
        </div>
      </div>
    </Modal>
  );
}

// 나라 이름은 브라우저에 들어 있는 이름표로 화면 언어로 (Intl.DisplayNames — 외부 데이터 없음). 검색은 한글 · 영문 이름 둘 다로
const NAMES = typeof Intl.DisplayNames === "function"
  ? { ko: new Intl.DisplayNames(["ko"], { type: "region" }), en: new Intl.DisplayNames(["en"], { type: "region" }) }
  : null;
function countryName(code: string, lang: Locale): string {
  try {
    return NAMES?.[lang].of(code) ?? code;
  } catch {
    return code;
  }
}

function PlaceTable({ caption, head, children }: { caption: string; head: [string, string, string]; children: React.ReactNode }) {
  return (
    <div className="mt-4">
      <h3 className="text-sm font-semibold text-slate-800">{caption}</h3>
      <div className="mt-2 max-h-[24rem] overflow-y-auto overscroll-contain rounded-lg border border-slate-200">
        <table className="w-full text-left text-sm">
          <thead className="sticky top-0 bg-slate-50 text-xs text-slate-600">
            <tr>
              <th scope="col" className="px-4 py-2 font-semibold">{head[0]}</th>
              <th scope="col" className="px-4 py-2 font-semibold">{head[1]}</th>
              <th scope="col" className="px-4 py-2 text-right font-semibold">{head[2]}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">{children}</tbody>
        </table>
      </div>
    </div>
  );
}

export default function IpLocationPage() {
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState(""); // 검색 칸
  const [scope, setScope] = useState<Scope>({ q: "" }); // 지금 보이는 검색 결과의 조건 (찾기 · 좁혀 들어가기)
  const [result, setResult] = useState<SearchResult | null>(null);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const t = useTranslations("settings.ipLocation");
  const tc = useTranslations("common");
  const lang = useLocale();
  const nl = numLocale(lang);

  const reload = useCallback(() => {
    api<Overview>("/api/ip-location")
      .then((d) => {
        setData(d);
        if (d.running_job && d.can_upload) setJobId(d.running_job); // 다른 화면에서 시작한 작업도 이어서 보인다 (진행률 조회는 관리자만)
      })
      .catch((e) => setError(e instanceof ApiError ? e.message : t("loadFailed")));
  }, [t]);

  useEffect(() => {
    reload();
  }, [reload]);

  // 넣는 작업 진행률 — 끝나면 다시 읽는다
  useEffect(() => {
    if (!jobId) return;
    let stop = false;
    const tick = async () => {
      try {
        const j = await api<Job>(`/api/data-jobs/${jobId}`);
        if (stop) return;
        setJob(j);
        if (j.state === "running") {
          setTimeout(tick, POLL_MS);
        } else {
          setJobId(null);
          reload();
        }
      } catch {
        if (!stop) setJobId(null);
      }
    };
    tick();
    return () => {
      stop = true;
    };
  }, [jobId, reload]);

  // 서버 검색 — IP 주소 · 지역 · 도시, 또는 나라 → 지역 → 도시로 좁혀 들어가기. 늦게 온 옛 응답은 버린다
  const searchNo = useRef(0);
  function go(next: Scope) {
    const no = ++searchNo.current;
    setScope(next);
    setResult(null);
    setSearchError(null);
    if (!next.q && !next.country) return;
    const p = new URLSearchParams({ q: next.q, country: next.country ?? "", region: next.region ?? "" });
    api<SearchResult>(`/api/ip-location/search?${p}`)
      .then((r) => no === searchNo.current && setResult(r))
      .catch((e) => no === searchNo.current && setSearchError(e instanceof ApiError ? e.message : t("searchFailed")));
  }

  const allCountries = useMemo(
    () => (data?.countries ?? []).map((c) => ({ ...c, name: countryName(c.country, lang), ko: countryName(c.country, "ko"), en: countryName(c.country, "en") })),
    [data, lang],
  );
  // 나라 이름 찾기는 화면에서 — 서버에는 코드만 있고 한글 이름은 브라우저 이름표에 있다 (화면 언어와 상관없이 한글 · 영문 둘 다로)
  const countryHits = useMemo(() => {
    const q = scope.q.trim().toLowerCase();
    if (!q || scope.country || result?.ip) return [];
    return allCountries.filter((c) => c.ko.toLowerCase().includes(q) || c.en.toLowerCase().includes(q) || c.country.toLowerCase() === q);
  }, [allCountries, scope, result]);

  function submit(e: React.FormEvent) {
    e.preventDefault();
    go({ q: query.trim() });
  }
  const goCountry = (country: string) => go({ q: "", country });
  const goRegion = (country: string, region: string) => go({ q: "", country, region });
  const place = (c: string, r?: string, city?: string) => [countryName(c, lang), r, city].filter(Boolean).join(" · ");
  const linkBtn = "text-left text-blue-700 hover:underline";

  const src = data?.source;
  return (
    <div className="mx-auto max-w-5xl px-10 py-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">{t("title")}</h1>
          <p className="mt-1 text-sm text-slate-600">
            {t("intro")}{data && !data.can_upload && t("introAdminOnly")}
          </p>
        </div>
        {data?.can_upload && (
          <button
            type="button"
            onClick={() => setUploading(true)}
            disabled={jobId !== null}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-md bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
          >
            <Upload size={15} strokeWidth={2.25} aria-hidden />
            {t("upload")}
          </button>
        )}
      </div>
      {job && (
        <p
          role="status"
          className={`mt-4 rounded-lg border px-4 py-3 text-sm ${
            job.state === "failed" ? "border-red-200 bg-red-50 text-red-800" : job.state === "done" ? "border-green-200 bg-green-50 text-green-800" : "border-blue-200 bg-blue-50 text-blue-900"
          }`}
        >
          {job.state === "running" && <>{t("job.running", { phase: job.phase ?? t("job.preparing"), done: job.done ? job.done.toLocaleString(nl) : "" })}</>}
          {job.state === "done" && <>{t("job.done", { mode: job.result?.mode === "merge" ? t("dialog.merge") : t("dialog.replace"), ranges: job.result?.ranges.toLocaleString(nl) ?? "" })}</>}
          {job.state === "failed" && <>{t("job.failed", { message: job.message ?? "" })}</>}
        </p>
      )}
      {uploading && data && (
        <UploadDialog
          maxBytes={data.upload_max_bytes}
          onClose={() => setUploading(false)}
          onStarted={(id) => {
            setUploading(false);
            setJob(null);
            setJobId(id);
          }}
        />
      )}
      {error && <p role="alert" className="mt-3 rounded bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      {data === null && !error && <p className="mt-6 text-slate-400">{tc("loading")}</p>}
      {data && !src && (
        <p className="mt-6 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          {t.rich("noData", { code: (c) => <code>{c}</code> })}
        </p>
      )}

      {src && (
        <>
          <section aria-labelledby="ipl-source" className="mt-6 rounded-lg border border-slate-200 p-5">
            <h2 id="ipl-source" className="text-sm font-semibold text-slate-900">{t("sourceTitle")}</h2>
            <dl className="mt-3 grid grid-cols-[8rem_1fr] gap-x-4 gap-y-1.5 text-sm">
              <dt className="text-slate-500">{t("source")}</dt>
              <dd className="text-slate-800">
                {src.provider} ·{" "}
                {/* CC BY 4.0 표기 조건 — 출처 링크 */}
                <a href={src.attribution.href} target="_blank" rel="noopener noreferrer" className="text-blue-700 underline">
                  {src.attribution.text}
                </a>
              </dd>
              <dt className="text-slate-500">{t("file")}</dt>
              <dd className="font-mono text-slate-800">{src.file}</dd>
              <dt className="text-slate-500">{t("loadedAt")}</dt>
              <dd className="text-slate-800">{formatKst(src.loaded_at)}</dd>
              <dt className="text-slate-500">{t("rangesPlaces")}</dt>
              <dd className="text-slate-800">
                {t("rangesPlacesValue", { ranges: src.ranges.toLocaleString(nl), places: src.places.toLocaleString(nl), countries: data.countries.length })}
              </dd>
              <dt className="text-slate-500">{t("sha256")}</dt>
              <dd className="break-all font-mono text-xs text-slate-500" title={t("sha256Title")}>{src.sha256}</dd>
            </dl>
          </section>

          <section aria-labelledby="ipl-search" className="mt-6">
            <h2 id="ipl-search" className="text-base font-semibold text-slate-900">{t("searchTitle")}</h2>
            <form onSubmit={submit} className="mt-2 flex max-w-xl gap-2" role="search">
              <label htmlFor="ipl-q" className="sr-only">{t("searchLabel")}</label>
              <input
                id="ipl-q"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder={t("searchPlaceholder")}
                className="min-w-0 flex-1 rounded-md border border-slate-300 px-3 py-1.5 text-sm"
                autoComplete="off"
              />
              <button type="submit" className="inline-flex items-center gap-1.5 rounded-md bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700">
                <Search size={15} strokeWidth={2.25} aria-hidden />
                {t("find")}
              </button>
            </form>
            <p className="mt-1 text-xs text-slate-500">
              {t("searchHelp")}
            </p>

            {/* 지금 위치 — 전체 › 나라 › 지역 */}
            {(scope.q || scope.country) && (
              <nav aria-label={t("breadcrumb")} className="mt-4 flex flex-wrap items-center gap-1 text-sm">
                <button type="button" className={linkBtn} onClick={() => (setQuery(""), go({ q: "" }))}>
                  {t("allCountries")}
                </button>
                {scope.q && <span className="text-slate-500">{t("searchResultFor", { q: scope.q })}</span>}
                {scope.country && (
                  <>
                    <span className="text-slate-400">›</span>
                    {scope.region ? (
                      <button type="button" className={linkBtn} onClick={() => goCountry(scope.country!)}>
                        {countryName(scope.country, lang)}
                      </button>
                    ) : (
                      <span className="font-semibold text-slate-900">{countryName(scope.country, lang)}</span>
                    )}
                  </>
                )}
                {scope.region && (
                  <>
                    <span className="text-slate-400">›</span>
                    <span className="font-semibold text-slate-900">{scope.region}</span>
                  </>
                )}
              </nav>
            )}
            {searchError && <p role="alert" className="mt-2 text-sm text-red-700">{searchError}</p>}

            <div aria-live="polite">
              {/* IP 주소 */}
              {result?.ip && (
                <p className="mt-3 rounded-lg border border-blue-200 bg-blue-50/50 px-4 py-3 text-sm text-slate-800">
                  <span className="font-mono">{result.ip.ip}</span> →{" "}
                  <span className="font-semibold">
                    {result.ip.location.country
                      ? place(result.ip.location.country, result.ip.location.region ?? undefined, result.ip.location.city ?? undefined)
                      : result.ip.location.label}
                  </span>
                </p>
              )}

              {/* 검색 전 · 전체: 나라별 장소 수 */}
              {!scope.q && !scope.country && (
                <PlaceTable caption={t("placesByCountry")} head={[t("colCountry"), t("colCode"), t("colPlaces")]}>
                  {allCountries.map((c) => (
                    <tr key={c.country}>
                      <td className="px-4 py-1.5"><button type="button" className={linkBtn} onClick={() => goCountry(c.country)}>{c.name}</button></td>
                      <td className="px-4 py-1.5 font-mono text-slate-600">{c.country}</td>
                      <td className="px-4 py-1.5 text-right tabular-nums text-slate-800">{c.places.toLocaleString(nl)}</td>
                    </tr>
                  ))}
                </PlaceTable>
              )}

              {/* 글자 검색: 나라 */}
              {countryHits.length > 0 && (
                <PlaceTable caption={t("countriesCount", { count: countryHits.length })} head={[t("colCountry"), t("colCode"), t("colPlaces")]}>
                  {countryHits.map((c) => (
                    <tr key={c.country}>
                      <td className="px-4 py-1.5"><button type="button" className={linkBtn} onClick={() => goCountry(c.country)}>{c.name}</button></td>
                      <td className="px-4 py-1.5 font-mono text-slate-600">{c.country}</td>
                      <td className="px-4 py-1.5 text-right tabular-nums text-slate-800">{c.places.toLocaleString(nl)}</td>
                    </tr>
                  ))}
                </PlaceTable>
              )}

              {/* 지역 (주/도) — 글자 검색 · 나라 안 */}
              {result && !result.ip && result.regions.length > 0 && (
                <PlaceTable
                  caption={`${t("regionsCount", { count: result.regions.length })}${result.more.regions ? t("regionsMore", { limit: result.limit }) : ""}`}
                  head={[t("colRegion"), t("colCountry"), t("colCities")]}
                >
                  {result.regions.map((r) => (
                    <tr key={`${r.country}/${r.region}`}>
                      <td className="px-4 py-1.5"><button type="button" className={linkBtn} onClick={() => goRegion(r.country, r.region)}>{r.region}</button></td>
                      <td className="px-4 py-1.5 text-slate-700">{countryName(r.country, lang)}</td>
                      <td className="px-4 py-1.5 text-right tabular-nums text-slate-800">{r.cities.toLocaleString(nl)}</td>
                    </tr>
                  ))}
                </PlaceTable>
              )}

              {/* 도시 — 글자 검색 · 지역 안 */}
              {result && !result.ip && result.cities.length > 0 && (
                <PlaceTable
                  caption={`${t("citiesCount", { count: result.cities.length })}${result.more.cities ? t("citiesMore", { limit: result.limit }) : ""}`}
                  head={[t("colCity"), t("colRegion"), t("colCountry")]}
                >
                  {result.cities.map((c) => (
                    <tr key={`${c.country}/${c.region}/${c.city}`}>
                      <td className="px-4 py-1.5 text-slate-800">{c.city}</td>
                      <td className="px-4 py-1.5">
                        {c.region ? <button type="button" className={linkBtn} onClick={() => goRegion(c.country, c.region)}>{c.region}</button> : "—"}
                      </td>
                      <td className="px-4 py-1.5 text-slate-700">{countryName(c.country, lang)}</td>
                    </tr>
                  ))}
                </PlaceTable>
              )}

              {result && !result.ip && scope.q && countryHits.length === 0 && result.regions.length === 0 && result.cities.length === 0 && (
                <p className="mt-3 text-sm text-slate-500">{t("noMatch")}</p>
              )}
              {result && !result.ip && scope.country && result.regions.length === 0 && result.cities.length === 0 && (
                <p className="mt-3 text-sm text-slate-500">{scope.region ? t("noCities") : t("noRegions")}</p>
              )}
            </div>
          </section>
        </>
      )}
    </div>
  );
}
