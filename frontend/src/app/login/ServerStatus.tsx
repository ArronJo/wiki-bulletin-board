"use client";

import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";

// 로그인 화면의 서버 상태 — 항목마다 정상 · 이상만 보인다. 버전은 로그인 뒤 도움말에서 (FR-133, D-52)

type Health = { status: "ok" | "degraded"; services: Record<string, "ok" | "error"> };
type State = { health: Health | null; failed: boolean; at: Date | null };

const ITEMS = ["api", "db", "collab"] as const;
const EVERY_MS = 30_000;

function load(): Promise<State> {
  return fetch("/api/health", { cache: "no-store", credentials: "same-origin" })
    .then((r) => (r.ok ? (r.json() as Promise<Health>) : Promise.reject()))
    .then((health) => ({ health, failed: false, at: new Date() }))
    .catch(() => ({ health: null, failed: true, at: new Date() }));
}

export function ServerStatus() {
  const t = useTranslations("auth");
  const [s, setS] = useState<State>({ health: null, failed: false, at: null });

  useEffect(() => {
    let alive = true;
    const tick = () => load().then((v) => alive && setS(v));
    tick();
    const t = setInterval(tick, EVERY_MS);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, []);

  const value = (key: string): "ok" | "error" | "unknown" => {
    if (s.failed) return key === "api" ? "error" : "unknown"; // API 가 답하지 않으면 뒤쪽은 알 수 없다
    return s.health?.services[key] ?? "unknown";
  };
  const allOk = !s.failed && s.health?.status === "ok";

  return (
    <section aria-label={t("server.title")} className="w-full max-w-sm rounded-lg border border-slate-200 bg-white px-5 py-3 text-sm shadow-sm">
      <div className="mb-2 flex items-baseline justify-between">
        <h2 className="font-semibold text-slate-800">{t("server.title")}</h2>
        <span className={`text-xs font-semibold ${s.at === null ? "text-slate-500" : allOk ? "text-emerald-700" : "text-red-700"}`}>
          {s.at === null ? t("server.checking") : allOk ? t("server.allOk") : t("server.needsCheck")}
        </span>
      </div>
      <ul className="space-y-1.5">
        {ITEMS.map((key) => {
          const v = s.at === null ? "unknown" : value(key);
          return (
            <li key={key} className="flex items-center gap-2">
              <span aria-hidden className={`h-2.5 w-2.5 rounded-full ${v === "ok" ? "bg-emerald-500" : v === "error" ? "bg-red-500" : "bg-slate-300"}`} />
              <span className="flex-1 text-slate-700">{t(`server.item.${key}`)}</span>
              <span className={`text-xs font-medium ${v === "ok" ? "text-emerald-700" : v === "error" ? "text-red-700" : "text-slate-500"}`}>
                {v === "ok" ? t("server.ok") : v === "error" ? t("server.error") : t("server.unknown")}
              </span>
            </li>
          );
        })}
      </ul>
      {s.at && (
        <p className="mt-2 text-right text-[11px] text-slate-500">
          {t("server.checkedAt", { time: s.at.toLocaleTimeString("en-GB", { timeZone: "Asia/Seoul", hour12: false }) })}
        </p>
      )}
    </section>
  );
}
