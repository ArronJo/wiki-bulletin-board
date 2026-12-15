"use client";

import { useEffect, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { api } from "@/lib/api";
import { formatKst } from "@/lib/types";
import { deviceName, place, type Device, type Locale, type Location } from "@/lib/loginInfo";

// 계정 메뉴의 직전 · 전전 로그인 (2026-12-03 요청자 지시) — 시각 · IP · 위치 · 브라우저 · OS.
// 서버가 감사 로그(auth.login)에서 지금 로그인보다 앞선 두 번을 준다 (GET /api/me/devices/recent-logins). 메뉴를 열 때마다 받는다
type Login = Device & { at: string; ip: string | null; location: Location };

export function RecentLogins() {
  const t = useTranslations("shell.recentLogins");
  const lang = useLocale() as Locale;
  const [logins, setLogins] = useState<Login[] | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let alive = true;
    api<{ logins: Login[] }>("/api/me/devices/recent-logins", { fresh: true }).then(
      (r) => alive && setLogins(r.logins),
      () => alive && setFailed(true),
    );
    return () => {
      alive = false;
    };
  }, []);

  return (
    <section aria-label={t("title")} className="px-4 py-2 text-xs">
      {failed ? (
        <p className="text-slate-500">{t("loadFailed")}</p>
      ) : logins === null ? (
        <p className="text-slate-400">{t("loading")}</p>
      ) : logins.length === 0 ? (
        <p className="text-slate-500">{t("none")}</p>
      ) : (
        <dl className="space-y-1.5">
          {logins.map((l, i) => (
            <div key={`${l.at}-${i}`}>
              <dt className="font-semibold text-slate-700">{i === 0 ? t("previous") : t("beforePrevious")}</dt>
              <dd className="tabular-nums text-slate-800">{formatKst(l.at)}</dd>
              <dd className="text-slate-600">
                {l.ip ?? t("unknown")}
                {l.location.label && ` · ${place(l.location, lang)}`}
              </dd>
              <dd className="text-slate-600">{deviceName(l, t("unknown"))}</dd>
            </div>
          ))}
        </dl>
      )}
      <p className="mt-2 rounded bg-amber-50 px-2 py-1.5 leading-relaxed text-amber-900">{t("notice")}</p>
    </section>
  );
}
