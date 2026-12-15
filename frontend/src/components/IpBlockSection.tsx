"use client";

import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { useLocale, useTranslations } from "next-intl";
import { api, ApiError } from "@/lib/api";
import { formatKst } from "@/lib/types";
import { StatusLine, Switch } from "@/components/SettingSwitch";

type Locale = ReturnType<typeof useLocale>; // "ko" | "en"

// 시스템 설정 — IP 차단 (FR-165). 판정 규칙의 원본은 서버(backend/app/ip_block.py). 여기서는 서버의 판정을 보여 주기만 한다.
// - IP 차단(바깥 켜기 · 끄기): 켜면 차단 목록의 주소 · 장소를 언제나 막는다
// - 해외 IP 차단(안의 켜기 · 끄기): 켜면 해외 · 위치를 모르는 주소도 막는다
// - 예외 허용 목록: 위 두 차단(차단 목록 · 해외 IP 차단) 모두의 예외
// - 두 목록에 넣는 길은 같다: 직접 입력 · IP 위치 데이터(나라 · 지역 · 도시) · 접속 기록(감사 로그의 주소)

type Entry = { id: number; kind: "network" | "place"; network: string | null; country: string | null; region: string; city: string; note: string; source: "manual" | "location" | "access"; created_at: string; created_by: string | null };
type Me = { ip: string | null; allowed: boolean; reason: string; country: string | null; label: string };
type Info = { on: boolean; geo: boolean; allowed_countries: string[]; allow: Entry[]; deny: Entry[]; me: Me; me_if_on: Me; data: { source: { file: string } | null; ranges: number } };
type Seen = { ip: string; events: number; logins: number; failures: number; blocked: number; last_at: string; location: string; scope: string; denied: boolean; allowed: boolean };
type Region = { country: string; region: string; cities: number };
type City = { country: string; region: string; city: string };

// 서버가 주는 판정 까닭 — 문구는 messages/*/settings.json ipBlock.reason
const REASONS = ["off", "local", "deny", "deny_place", "open", "private", "allowlist", "allowlist_place", "country", "blocked_country", "unknown"] as const;
type Reason = (typeof REASONS)[number];
const isReason = (r: string): r is Reason => (REASONS as readonly string[]).includes(r);

// 나라 이름은 브라우저에 들어 있는 이름표로 — 화면 언어로 보이고, 검색은 한글 · 영어 이름 둘 다로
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
/** 나라 검색 — 한글 이름 · 영어 이름 · 두 글자 코드 어디에 들어 있어도 맞는다 (대소문자 · 띄어쓰기 무시) */
function countryMatches(code: string, query: string): boolean {
  const q = query.replace(/\s+/g, "").toLowerCase();
  if (!q) return true;
  return [code, countryName(code, "ko"), countryName(code, "en")].some((t) => t.replace(/\s+/g, "").toLowerCase().includes(q));
}
function placeText(d: { country: string | null; region: string; city: string }, lang: Locale): string {
  return [d.country ? `${countryName(d.country, lang)} (${d.country})` : "", d.region, d.city].filter(Boolean).join(" · ");
}

type Props = {
  on: boolean;
  geo: boolean;
  at: string | null | undefined;
  geoAt: string | null | undefined;
  defaults?: { on?: "on" | "off"; geo?: "on" | "off" };
  busy: boolean;
  canEdit: boolean;
  onToggle: () => Promise<void> | void;
  onToggleGeo: () => Promise<void> | void;
};

export function IpBlockSection({ on, geo, at, geoAt, defaults, busy, canEdit, onToggle, onToggleGeo }: Props) {
  const [info, setInfo] = useState<Info | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [working, setWorking] = useState(false);
  const t = useTranslations("settings.ipBlock");
  const ts = useTranslations("settings.system");

  useEffect(() => {
    api<Info>("/api/admin/ip-block", { fresh: true })
      .then(setInfo)
      .catch((e) => setErr(e instanceof ApiError ? e.message : t("loadFailed")));
  }, [on, geo, t]);

  async function change(fn: () => Promise<Info>): Promise<boolean> {
    setWorking(true);
    setErr(null);
    try {
      setInfo(await fn());
      return true;
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : t("changeFailed"));
      return false;
    } finally {
      setWorking(false);
    }
  }
  const listProps = (which: Which) => ({
    which,
    entries: info?.[which] ?? null,
    canEdit,
    working,
    noData: info?.data.ranges === 0,
    onAdd: (body: Record<string, string>) => change(() => api<Info>(`/api/admin/ip-block/${which}`, { method: "POST", body })),
    onRemove: (id: number) => change(() => api<Info>(`/api/admin/ip-block/${which}/${id}`, { method: "DELETE" })),
  });

  const me = info ? (on ? info.me : info.me_if_on) : null;
  return (
    <section className="rounded-lg border border-slate-200">
      <div className="flex items-start gap-4 p-5">
        <div className="min-w-0 flex-1">
          <h2 id="ipb-title" className="font-semibold text-slate-900">{t("title")}</h2>
          <p className="mt-1 text-sm text-slate-600">{t("desc")}</p>
          <ul className="mt-2 list-disc space-y-0.5 pl-5 text-xs text-slate-500">
            <li>{t("note1")}</li>
            <li>{t("note2")}</li>
            <li>{t.rich("note3", { code: (c) => <code>{c}</code> })}</li>
            <li>{canEdit ? ts("primaryOnly") : ts("primaryOnlyViewOnly")}</li>
          </ul>
        </div>
        <Switch on={on} labelledBy="ipb-title" disabled={busy || !canEdit} onChange={onToggle} />
      </div>
      {me && (
        <p className="mx-5 mb-3 rounded bg-slate-50 px-3 py-2 text-sm text-slate-700">
          {on ? t("meNow") : t("meIfOn")}: <span className="font-mono">{me.ip ?? t("unknownIp")}</span> · {me.label || "—"} →{" "}
          <b className={me.allowed ? "text-green-800" : "text-red-700"}>{isReason(me.reason) ? t(`reason.${me.reason}`) : me.reason}</b>
        </p>
      )}
      {err && <p role="alert" className="mx-5 mb-3 rounded bg-red-50 px-3 py-2 text-sm text-red-800">{err}</p>}

      {/* 차단 목록 */}
      <div className="border-t border-slate-200 px-5 py-4">
        <h3 className="text-sm font-semibold text-slate-900">{t("denyTitle")} {info ? `(${info.deny.length})` : ""}</h3>
        <p className="mt-1 text-xs text-slate-500">{t("denyDesc")}</p>
        <EntryList {...listProps("deny")} />
      </div>

      {/* 해외 IP 차단 — 차단 목록과 함께 '차단 영역' */}
      <div className="border-t border-slate-200 px-5 py-4">
        <div className="flex items-start gap-4">
          <div className="min-w-0 flex-1">
            <h3 id="geo-title" className="text-sm font-semibold text-slate-900">{t("geoTitle")}</h3>
            <p className="mt-1 text-sm text-slate-600">
              {t("geoDesc", { countries: info?.allowed_countries.join(" · ") ?? "KR" })}
              {!on && t("geoOffNote")}
            </p>
            {info?.data.ranges === 0 && (
              <p role="alert" className="mt-2 rounded border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900">
                {t("geoNoData")}
              </p>
            )}
          </div>
          <Switch on={geo} labelledBy="geo-title" disabled={busy || !canEdit} onChange={onToggleGeo} />
        </div>
        <StatusLine label={t("geoTitle")} on={geo} at={geoAt} def={defaults?.geo} />
      </div>

      {/* 예외 허용 목록 — 위 두 차단(차단 목록 · 해외 IP 차단)에 걸려도 들인다 */}
      <div className="border-t border-slate-200 bg-green-50/40 px-5 py-4">
        <h3 className="text-sm font-semibold text-slate-900">{t("allowTitle")} {info ? `(${info.allow.length})` : ""}</h3>
        <p className="mt-1 text-xs text-slate-500">{t("allowDesc")}</p>
        <EntryList {...listProps("allow")} myIp={me && me.reason !== "local" && me.reason !== "private" ? me.ip : null} />
      </div>
      <StatusLine label={t("title")} on={on} at={at} def={defaults?.on} />
    </section>
  );
}

type Which = "deny" | "allow";
// 문구는 messages/*/settings.json ipBlock.list.<which>
const BADGE = { deny: "bg-red-50 text-red-800", allow: "bg-green-50 text-green-800" } as const;

/** 차단 목록 · 예외 허용 목록 — 모양이 같다. 넣는 길 셋(직접 입력 · IP 위치 데이터 · 접속 기록)을 탭으로 */
function EntryList({ which, entries, canEdit, working, noData, myIp = null, onAdd, onRemove }: {
  which: Which;
  myIp?: string | null;
  entries: Entry[] | null;
  canEdit: boolean;
  working: boolean;
  noData: boolean;
  onAdd: (body: Record<string, string>) => Promise<boolean>;
  onRemove: (id: number) => Promise<boolean>;
}) {
  const [tab, setTab] = useState<"manual" | "location" | "access">("manual");
  const t = useTranslations("settings.ipBlock");
  const lang = useLocale();
  const tabBtn = (t: typeof tab, label: string) => (
    <button
      type="button"
      role="tab"
      aria-selected={tab === t}
      onClick={() => setTab(t)}
      className={`-mb-px rounded-t-md border px-4 py-2 text-sm ${tab === t ? "border-slate-300 border-b-white border-t-2 border-t-blue-600 bg-white font-semibold text-blue-700" : "border-slate-200 border-b-slate-300 bg-slate-100 text-slate-600 hover:bg-slate-200 hover:text-slate-900"}`}
    >
      {label}
    </button>
  );

  return (
    <>
      {entries && entries.length > 0 && (
        <ul className="mt-3 divide-y divide-slate-100 rounded border border-slate-200 bg-white">
          {entries.map((d) => (
            <li key={d.id} className="flex items-center gap-3 px-3 py-2 text-sm">
              <span className={`rounded px-1.5 py-0.5 text-xs font-semibold ${BADGE[which]}`}>{d.kind === "network" ? t("kindNetwork") : t("kindPlace")}</span>
              <span className={d.kind === "network" ? "font-mono text-slate-900" : "text-slate-900"}>{d.kind === "network" ? d.network : placeText(d, lang)}</span>
              <span className="min-w-0 flex-1 truncate text-slate-600">{d.note}</span>
              <span className="text-xs text-slate-400">{t(`source.${d.source}`)} · {d.created_by ?? ""}</span>
              {canEdit && (
                <button type="button" disabled={working} onClick={() => onRemove(d.id)} className="rounded px-2 py-1 text-red-700 hover:bg-red-50 disabled:opacity-50">
                  {t("remove")}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {canEdit && (
        <div className="mt-3">
          <div role="tablist" aria-label={t(`list.${which}.aria`)} className="flex gap-1 border-b border-slate-300">
            {tabBtn("manual", t("tabManual"))}
            {tabBtn("location", t("tabLocation"))}
            {tabBtn("access", t("tabAccess"))}
          </div>
          <div role="tabpanel" className="rounded-b-md border border-t-0 border-slate-300 bg-white p-3">
            {tab === "manual" && <ManualAdd working={working} myIp={myIp} submitLabel={t(`list.${which}.add`)} onAdd={(network, note) => onAdd({ network, note, source: "manual" })} />}
            {tab === "location" && <PlaceAdd working={working} noData={noData} submitLabel={t(`list.${which}.add`)} onAdd={(p, note) => onAdd({ ...p, note, source: "location" })} />}
            {tab === "access" && <SeenAdd which={which} working={working} onAdd={(ip, note) => onAdd({ network: ip, note, source: "access" })} />}
          </div>
        </div>
      )}
    </>
  );
}

function ManualAdd({ working, onAdd, myIp = null, submitLabel }: { working: boolean; onAdd: (network: string, note: string) => Promise<boolean>; myIp?: string | null; submitLabel: string }) {
  const [network, setNetwork] = useState("");
  const [note, setNote] = useState("");
  const t = useTranslations("settings.ipBlock");
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (await onAdd(network, note)) {
      setNetwork("");
      setNote("");
    }
  }
  return (
    <form onSubmit={submit} className="flex flex-wrap gap-2">
      <input value={network} onChange={(e) => setNetwork(e.target.value)} placeholder={t("networkPlaceholder")} aria-label={t("networkLabel")} required className="w-64 rounded border border-slate-300 bg-white px-3 py-1.5 font-mono text-sm" />
      <input value={note} onChange={(e) => setNote(e.target.value)} placeholder={t("note")} aria-label={t("note")} maxLength={100} className="min-w-0 flex-1 rounded border border-slate-300 bg-white px-3 py-1.5 text-sm" />
      {myIp && (
        <button type="button" onClick={() => setNetwork(myIp)} className="rounded border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-700 hover:bg-slate-50">
          {t("insertMyIp")}
        </button>
      )}
      <button type="submit" disabled={working} className="rounded bg-blue-700 px-4 py-1.5 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
        {submitLabel}
      </button>
    </form>
  );
}

/** IP 위치 데이터에서 나라 → (지역) → (도시) 를 골라 장소로 막는다. 목록은 관리 ▾ 'IP 위치 데이터' 와 같은 API */
function PlaceAdd({ working, noData, onAdd, submitLabel }: { working: boolean; noData: boolean; submitLabel: string; onAdd: (p: { country: string; region: string; city: string }, note: string) => Promise<boolean> }) {
  const [countries, setCountries] = useState<{ country: string; places: number }[] | null>(null);
  const [country, setCountry] = useState("");
  const [query, setQuery] = useState("");
  const [regions, setRegions] = useState<Region[]>([]);
  const [region, setRegion] = useState("");
  const [cities, setCities] = useState<City[]>([]);
  const [city, setCity] = useState("");
  const [note, setNote] = useState("");
  const t = useTranslations("settings.ipBlock");
  const lang = useLocale();

  useEffect(() => {
    api<{ countries: { country: string; places: number }[] }>("/api/ip-location").then((d) => setCountries(d.countries)).catch(() => setCountries([]));
  }, []);
  useEffect(() => {
    if (!country) return;
    api<{ regions: Region[] }>(`/api/ip-location/search?country=${encodeURIComponent(country)}`).then((d) => setRegions(d.regions)).catch(() => setRegions([]));
  }, [country]);
  useEffect(() => {
    if (!country || !region) return;
    api<{ cities: City[] }>(`/api/ip-location/search?country=${encodeURIComponent(country)}&region=${encodeURIComponent(region)}`).then((d) => setCities(d.cities)).catch(() => setCities([]));
  }, [country, region]);

  if (noData) return <p className="text-sm text-amber-800">{t("placeNoData")}</p>;
  const sel = "rounded border border-slate-300 bg-white px-2 py-1.5 text-sm";
  const sorted = [...(countries ?? [])].sort((a, b) => countryName(a.country, lang).localeCompare(countryName(b.country, lang), lang));
  // 고른 나라는 검색어와 맞지 않아도 목록에 남긴다 — 사라지면 select 가 엉뚱한 값을 보여 준다
  const shown = sorted.filter((c) => c.country === country || countryMatches(c.country, query));
  function pickCountry(code: string) {
    setCountry(code);
    setRegion("");
    setCity("");
    setRegions([]);
    setCities([]);
  }
  function onQuery(text: string) {
    setQuery(text);
    const hits = sorted.filter((c) => countryMatches(c.country, text));
    if (text.trim() && hits.length === 1 && hits[0].country !== country) pickCountry(hits[0].country);
  }
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (await onAdd({ country, region, city }, note)) {
      setRegion("");
      setCity("");
      setNote("");
    }
  }
  return (
    <form onSubmit={submit} className="flex flex-wrap items-center gap-2">
      <input
        type="search"
        value={query}
        onChange={(e) => onQuery(e.target.value)}
        placeholder={t("countrySearchPlaceholder")}
        aria-label={t("countrySearchLabel")}
        className="w-52 rounded border border-slate-300 bg-white px-3 py-1.5 text-sm"
      />
      <select value={country} onChange={(e) => pickCountry(e.target.value)} aria-label={t("country")} required className={sel}>
        <option value="">
          {query.trim() ? t("searchResults", { count: sorted.filter((c) => countryMatches(c.country, query)).length }) : `${t("pickCountry")}${countries ? ` (${countries.length})` : " …"}`}
        </option>
        {shown.map((c) => (
          <option key={c.country} value={c.country}>
            {countryName(c.country, lang)} ({c.country})
          </option>
        ))}
      </select>
      <select
        value={region}
        onChange={(e) => {
          setRegion(e.target.value);
          setCity("");
          setCities([]);
        }}
        aria-label={t("region")}
        disabled={!country}
        className={sel}
      >
        <option value="">{t("allRegions")}</option>
        {regions.map((r) => (
          <option key={r.region} value={r.region}>
            {r.region}
          </option>
        ))}
      </select>
      <select value={city} onChange={(e) => setCity(e.target.value)} aria-label={t("city")} disabled={!region} className={sel}>
        <option value="">{t("allCities")}</option>
        {cities.map((c) => (
          <option key={c.city} value={c.city}>
            {c.city}
          </option>
        ))}
      </select>
      <input value={note} onChange={(e) => setNote(e.target.value)} placeholder={t("note")} aria-label={t("note")} maxLength={100} className="min-w-0 flex-1 rounded border border-slate-300 bg-white px-3 py-1.5 text-sm" />
      <button type="submit" disabled={working || !country} className="rounded bg-blue-700 px-4 py-1.5 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
        {submitLabel}
      </button>
    </form>
  );
}

/** 접속 기록(최근 감사 로그의 접속 주소)에서 골라 주소로 막는다. 로그인 실패가 많은 순 */
function SeenAdd({ which, working, onAdd }: { which: Which; working: boolean; onAdd: (ip: string, note: string) => Promise<boolean> }) {
  const [data, setData] = useState<{ days: number; rows: Seen[] } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const t = useTranslations("settings.ipBlock");
  const tc = useTranslations("common");
  useEffect(() => {
    api<{ days: number; rows: Seen[] }>("/api/admin/ip-block/seen", { fresh: true })
      .then(setData)
      .catch((e) => setErr(e instanceof ApiError ? e.message : t("loadFailed")));
  }, [tick, t]);
  if (err) return <p className="text-sm text-red-700">{err}</p>;
  if (!data) return <p className="text-sm text-slate-400">{tc("loading")}</p>;
  if (!data.rows.length) return <p className="text-sm text-slate-500">{t("seenEmpty", { days: data.days })}</p>;
  const th = (c: ReactNode, right = false) => <th className={`px-3 py-2 font-medium ${right ? "text-right" : ""}`}>{c}</th>;
  return (
    <div>
      <p className="mb-2 text-xs text-slate-500">{t("seenIntro", { days: data.days })}</p>
      <div className="max-h-72 overflow-auto overscroll-contain rounded border border-slate-200 bg-white">
        <table className="w-full text-sm">
          <thead className="sticky top-0 bg-slate-50 text-left text-xs text-slate-600">
            <tr>
              {th(t("colAddress"))}
              {th(t("colLocation"))}
              {th(t("colLogins"), true)}
              {th(t("colFailures"), true)}
              {th(t("colBlocked"), true)}
              {th(t("colLast"))}
              {th("")}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {data.rows.map((r) => (
              <tr key={r.ip} className={r.failures > 0 ? "bg-red-50/40" : ""}>
                <td className="px-3 py-1.5 font-mono">{r.ip}</td>
                <td className="px-3 py-1.5 text-slate-600">{r.location}</td>
                <td className="px-3 py-1.5 text-right tabular-nums">{r.logins}</td>
                <td className={`px-3 py-1.5 text-right tabular-nums ${r.failures ? "font-semibold text-red-700" : ""}`}>{r.failures}</td>
                <td className="px-3 py-1.5 text-right tabular-nums">{r.blocked}</td>
                <td className="whitespace-nowrap px-3 py-1.5 text-slate-500">{formatKst(r.last_at)}</td>
                <td className="px-3 py-1.5 text-right">
                  {(which === "deny" ? r.denied : r.allowed) ? (
                    <span className="text-xs text-slate-400">{t(`list.${which}.listed`)}</span>
                  ) : r.scope === "local" ? (
                    <span className="text-xs text-slate-400">{t("thisPc")}</span>
                  ) : (
                    <button
                      type="button"
                      disabled={working}
                      onClick={async () => {
                        if (await onAdd(r.ip, which === "deny" ? `접속 기록에서 — 실패 ${r.failures}회` : "접속 기록에서")) setTick((n) => n + 1); // i18n-ok — 서버에 저장되는 설명(데이터) 값
                      }}
                      className={`rounded px-2 py-1 disabled:opacity-50 ${which === "deny" ? "text-red-700 hover:bg-red-50" : "text-green-800 hover:bg-green-50"}`}
                    >
                      {t(`list.${which}.pick`)}
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
