"use client";

import { useEffect, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { api, ApiError } from "@/lib/api";
import { ColumnChart } from "@/components/ColumnChart";

// 대시보드 (2026-12-01 요청자 지시) — DAU · MAU 와 일자별 · 시간대별 활동 사용자 수. 관리자만 (서버가 판정).
// 숫자는 서버(dashboard_api.py)가 한국 시간으로 묶어 준다. 열어 둔 동안 REFRESH_MS 마다 다시 받아 그린다
type Dashboard = {
  today: string;
  dau: number;
  dau_yesterday: number | null;
  mau: number;
  mau_days: number;
  stickiness: number | null;
  users_total: number;
  daily: { date: string; users: number; mau: number }[];
  hourly: { date: string; hours: { hour: number; users: number }[] };
  since: string | null;
  disk: { free_bytes: number; total_bytes: number; warn: boolean; warn_below_bytes: number } | null;
};

const REFRESH_MS = 60_000;

function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-5 py-4">
      <p className="text-sm text-slate-600">{label}</p>
      <p className="mt-1 text-3xl font-bold tabular-nums text-slate-900">{value}</p>
      {note && <p className="mt-1 text-xs text-slate-500">{note}</p>}
    </div>
  );
}

export default function DashboardPage() {
  const t = useTranslations("admin.dashboard");
  const locale = useLocale();
  const [day, setDay] = useState<string | null>(null); // 시간대별로 볼 날 (null = 오늘)
  const [data, setData] = useState<Dashboard | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loadedAt, setLoadedAt] = useState<Date | null>(null);

  useEffect(() => {
    let alive = true;
    const tick = () =>
      api<Dashboard>(`/api/admin/dashboard${day ? `?day=${day}` : ""}`)
        .then((d) => {
          if (!alive) return;
          setData(d);
          setLoadedAt(new Date());
          setError(null);
        })
        .catch((e) => alive && setError(e instanceof ApiError ? e.message : t("loadFailed")));
    tick();
    const timer = setInterval(tick, REFRESH_MS);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [day, t]);

  const nf = (n: number) => n.toLocaleString(locale);
  const shortDate = (iso: string) => {
    const [, m, d] = iso.split("-");
    return `${Number(m)}/${Number(d)}`;
  };
  const delta = data && data.dau_yesterday !== null ? data.dau - data.dau_yesterday : null;

  return (
    <div className="mx-auto max-w-6xl px-10 py-6">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h1 className="text-2xl font-bold text-slate-900">{t("title")}</h1>
        {loadedAt && (
          <p className="text-xs text-slate-500">
            {t("updated", { time: loadedAt.toLocaleTimeString(locale === "en" ? "en-US" : "ko-KR", { hour12: false }) })}
          </p>
        )}
      </div>
      <p className="mt-1 text-sm text-slate-600">{t("intro", { days: data?.mau_days ?? 30 })}</p>
      {error && <p role="alert" className="mt-3 rounded bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      {/* 디스크가 모자라기 전에 알린다 — 감사 로그는 지울 수 없다 (보안 점검 F18) */}
      {data?.disk?.warn && (
        <p role="alert" className="mt-3 rounded border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-900">
          {t("diskLow", { free: (data.disk.free_bytes / 1024 ** 3).toFixed(1), limit: Math.round(data.disk.warn_below_bytes / 1024 ** 3) })}
        </p>
      )}

      {data && (
        <>
          <div className="mt-6 grid grid-cols-2 gap-3 md:grid-cols-4">
            <Tile
              label={t("dau")}
              value={nf(data.dau)}
              note={delta === null ? undefined : t("vsYesterday", { delta: (delta > 0 ? "+" : "") + nf(delta) })}
            />
            <Tile label={t("mau", { days: data.mau_days })} value={nf(data.mau)} />
            <Tile label={t("stickiness")} value={data.stickiness === null ? "—" : `${data.stickiness}%`} note={t("stickinessNote")} />
            <Tile label={t("usersTotal")} value={nf(data.users_total)} note={data.mau ? t("mauShare", { pct: Math.round((data.mau / data.users_total) * 100) }) : undefined} />
          </div>

          {/* 일자별 · 시간대별을 한 줄에 (좁은 화면에서는 위아래) */}
          <div className="mt-8 grid gap-6 lg:grid-cols-2">
          <section className="min-w-0 rounded-lg border border-slate-200 bg-white p-5">
            <h2 className="font-semibold text-slate-900">{t("dailyTitle")}</h2>
            <p className="mt-0.5 text-xs text-slate-500">{t("dailyNote")}</p>
            <ColumnChart
              data={data.daily.map((d) => ({ key: d.date, label: shortDate(d.date), value: d.users, tipTitle: d.date, tipValue: t("dailyTipValue", { users: nf(d.users), mau: nf(d.mau) }) }))}
              labelEvery={5}
              title={t("dailyTitle")}
              selectedKey={data.hourly.date}
              onSelect={(key) => setDay(key === data.today ? null : key)}
              unit={t("people")}
              tableHead={[t("colDate"), t("colUsers")]}
              tableToggle={t("showTable")}
              locale={locale}
            />
          </section>

          <section className="min-w-0 rounded-lg border border-slate-200 bg-white p-5">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h2 className="font-semibold text-slate-900">{t("hourlyTitle", { date: data.hourly.date })}</h2>
              <label className="flex items-center gap-2 text-sm text-slate-600">
                {t("pickDay")}
                <select
                  value={data.hourly.date}
                  onChange={(e) => setDay(e.target.value === data.today ? null : e.target.value)}
                  className="rounded border border-slate-300 bg-white px-2 py-1 text-sm"
                >
                  {[...data.daily].reverse().map((d) => (
                    <option key={d.date} value={d.date}>
                      {d.date === data.today ? t("todayOption", { date: d.date }) : d.date}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <p className="mt-0.5 text-xs text-slate-500">{t("hourlyNote")}</p>
            <ColumnChart
              data={data.hourly.hours.map((h) => ({ key: String(h.hour), label: String(h.hour), value: h.users, tipTitle: t("hourlyTipTitle", { date: data.hourly.date, hour: h.hour, next: h.hour + 1 }), tipValue: t("tipUsers", { users: nf(h.users) }) }))}
              labelEvery={3}
              title={t("hourlyTitle", { date: data.hourly.date })}
              unit={t("people")}
              tableHead={[t("colHour"), t("colUsers")]}
              tableToggle={t("showTable")}
              locale={locale}
            />
          </section>
          </div>
          {data.since && <p className="mt-4 text-xs text-slate-500">{t("since", { date: data.since })}</p>}
        </>
      )}
    </div>
  );
}
