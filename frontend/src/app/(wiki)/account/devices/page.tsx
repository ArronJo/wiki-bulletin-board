"use client";

import { useEffect, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Laptop, MapPin } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { formatKst } from "@/lib/types";
import { deviceName, place, type Device, type Location } from "@/lib/loginInfo";


// 디바이스 관리 (FR-159) — 내가 로그인한 기기 · 접속 주소 · 위치. 한 사람 한 세션(FR-158)이라 지금 로그인된 기기는 하나다.
// 기기 관리(끊기 · 이름 붙이기 등)는 아직 정하지 않았다 — 보기만 한다

type Source = { provider: string; file: string; loaded_at: string; attribution: { text: string; href: string } };
type Current = Device & { logged_in_at: string; last_seen_at: string; expires_at: string; ip: string | null; location: Location };
type Row = Device & { at: string; kind: "login" | "replaced"; ip: string | null; location: Location; current: boolean; replaced_sessions: number | null };
type Devices = { single_session: boolean; current: Current | null; history: Row[]; history_limit: number; location_source: Source | null };



export default function DevicesPage() {
  const [data, setData] = useState<Devices | null>(null);
  const [error, setError] = useState<string | null>(null);
  const t = useTranslations("settings.devices");
  const tc = useTranslations("common");
  const lang = useLocale();

  useEffect(() => {
    api<Devices>("/api/me/devices")
      .then(setData)
      .catch((e) => setError(e instanceof ApiError ? e.message : t("loadFailed")));
  }, [t]);

  const cur = data?.current;
  return (
    <div className="mx-auto max-w-5xl px-10 py-6">
      <h1 className="text-2xl font-bold text-slate-900">{t("title")}</h1>
      <p className="mt-1 text-sm text-slate-600">
        {t("intro")}
      </p>
      {error && <p role="alert" className="mt-3 rounded bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      {data === null && !error && <p className="mt-6 text-slate-400">{tc("loading")}</p>}

      {cur && (
        <section aria-labelledby="dev-current" className="mt-6 rounded-lg border border-blue-200 bg-blue-50/50 p-5">
          <h2 id="dev-current" className="text-sm font-semibold text-blue-900">{t("current")}</h2>
          <div className="mt-3 flex items-start gap-3">
            <Laptop size={28} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0 text-blue-700" />
            <dl className="grid flex-1 grid-cols-[7rem_1fr] gap-x-4 gap-y-1.5 text-sm">
              <dt className="text-slate-500">{t("device")}</dt>
              <dd className="font-medium text-slate-900">{deviceName(cur, t("unknownDevice"))}</dd>
              <dt className="text-slate-500">{t("ip")}</dt>
              <dd className="font-mono text-slate-800">{cur.ip ?? "—"}</dd>
              <dt className="text-slate-500">{t("location")}</dt>
              <dd className="text-slate-800">{place(cur.location, lang)}</dd>
              <dt className="text-slate-500">{t("loggedIn")}</dt>
              <dd className="text-slate-800">{formatKst(cur.logged_in_at)}</dd>
              <dt className="text-slate-500">{t("lastSeen")}</dt>
              <dd className="text-slate-800">{formatKst(cur.last_seen_at)}</dd>
            </dl>
          </div>
        </section>
      )}

      {data && (
        <section aria-labelledby="dev-history" className="mt-8">
          <h2 id="dev-history" className="text-base font-semibold text-slate-900">{t("history")}</h2>
          <p className="mt-1 text-xs text-slate-500">{t("historyNote", { limit: data.history_limit })}</p>
          {data.history.length === 0 ? (
            <p className="mt-3 text-sm text-slate-500">{t("empty")}</p>
          ) : (
            <div className="mt-3 overflow-x-auto rounded-lg border border-slate-200">
              <table className="w-full min-w-[640px] text-left text-sm">
                <thead className="bg-slate-50 text-xs text-slate-600">
                  <tr>
                    <th scope="col" className="px-4 py-2 font-semibold">{t("colTime")}</th>
                    <th scope="col" className="px-4 py-2 font-semibold">{t("colEvent")}</th>
                    <th scope="col" className="px-4 py-2 font-semibold">{t("device")}</th>
                    <th scope="col" className="px-4 py-2 font-semibold">{t("ip")}</th>
                    <th scope="col" className="px-4 py-2 font-semibold">{t("location")}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {data.history.map((h, i) => (
                    <tr key={`${h.at}-${h.kind}-${i}`} className={h.current ? "bg-blue-50/40" : undefined}>
                      <td className="whitespace-nowrap px-4 py-2 text-slate-700">{formatKst(h.at)}</td>
                      <td className="px-4 py-2">
                        {h.kind === "login" ? (
                          <span className="text-slate-800">
                            {t("login")}
                            {h.current && <span className="ml-2 rounded bg-blue-100 px-1.5 py-0.5 text-xs font-semibold text-blue-800">{t("thisDevice")}</span>}
                          </span>
                        ) : (
                          <span className="text-amber-800">{h.replaced_sessions != null ? t("replaced", { count: h.replaced_sessions }) : t("replacedUnknown")}</span>
                        )}
                      </td>
                      <td className="px-4 py-2 text-slate-800">{deviceName(h, t("unknownDevice"))}</td>
                      <td className="whitespace-nowrap px-4 py-2 font-mono text-slate-700">{h.ip ?? "—"}</td>
                      <td className="px-4 py-2 text-slate-700">
                        <span className="inline-flex items-center gap-1">
                          <MapPin size={13} strokeWidth={2} aria-hidden className="text-slate-400" />
                          {place(h.location, lang)}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="mt-3 text-xs text-slate-500">
            {t("unknownHint")}
          </p>
          <p className="mt-1 text-xs text-slate-500">
            {data.location_source ? (
              <>
                {t("locationNote")}{" "}
                {/* CC BY 4.0 표기 조건 — 출처 링크 (backend/app/ip_geo.py ATTRIBUTION) */}
                <a href={data.location_source.attribution.href} target="_blank" rel="noopener noreferrer" className="text-blue-700 underline">
                  {data.location_source.attribution.text}
                </a>{" "}
                · {data.location_source.file}
              </>
            ) : (
              t("noLocationData")
            )}
          </p>
        </section>
      )}
    </div>
  );
}
