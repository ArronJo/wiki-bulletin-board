"use client";

import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";

// 로그인 화면의 HTTPS 보안 수준 안내 — 서버 설정(WIKI_TLS)과 이번 접속에서 실제로 쓴 키 교환 수준, RSA 인증서로 붙었으면 경고 (2026-12-17 요청자 지시).
// nginx 가 /api/tls 로 답한다 (scripts/lib/nginx.conf.template). http 방식(configured 0) · 답이 없으면 아무것도 보이지 않는다

type Tls = { configured: number; group: string; level: string; sigalg: string };

export function TlsLevel() {
  const t = useTranslations("auth.tls");
  const [tls, setTls] = useState<Tls | null>(null);

  useEffect(() => {
    let alive = true;
    fetch("/api/tls", { cache: "no-store", credentials: "same-origin" })
      .then((r) => (r.ok ? (r.json() as Promise<Tls>) : null))
      .then((v) => alive && v && v.configured > 0 && v.level !== "" && setTls(v))
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, []);

  if (!tls) return null;
  const level = Number(tls.level);
  const values = { configured: tls.configured, level, group: tls.group };
  const lower = level < tls.configured;
  const rsa = tls.sigalg.startsWith("rsa"); // 서버 인증서가 RSA 로 서명했다 (both 모드에서 ML-DSA 를 못 쓰는 브라우저)
  return (
    <section aria-label={t("title")} className="w-full max-w-sm rounded-lg border border-slate-200 bg-white px-5 py-3 text-sm shadow-sm">
      <h2 className="mb-1 font-semibold text-slate-800">{t("title")}</h2>
      <p className={lower ? "text-amber-800" : "text-slate-700"}>
        {level === 0 ? t("classical", values) : lower ? t("lower", values) : t("same", values)}
      </p>
      {rsa && <p role="alert" className="mt-2 text-amber-800">{t("rsa")}</p>}
    </section>
  );
}
