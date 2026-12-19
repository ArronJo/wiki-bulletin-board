"use client";

import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";

// 로그인 화면의 HTTPS 보안 수준 안내 — 서버 설정(WIKI_TLS)과 이번 접속에서 실제로 쓴 키 교환 수준, RSA 인증서로 붙었으면 경고 (2026-12-17 요청자 지시).
// nginx 가 /api/tls 로 답한다 (scripts/lib/nginx.conf.template). http 방식(configured 0) · 답이 없으면 아무것도 보이지 않는다

// server_pq: false 면 기동 스크립트가 nginx 의 OpenSSL 이 ML-KEM 을 몰라 고전 키 교환으로 띄웠다 (board-ctl old_nginx).
// 그때는 브라우저가 아니라 서버 쪽 까닭이다. OpenSSL 1.1.1 nginx 는 group 도 비워 보낸다 (2026-12-19 실측)
type Tls = { configured: number; server_pq?: boolean; group: string; level: string; sigalg: string };

export function TlsLevel() {
  const t = useTranslations("auth.tls");
  const [tls, setTls] = useState<Tls | null>(null);

  useEffect(() => {
    let alive = true;
    fetch("/api/tls", { cache: "no-store", credentials: "same-origin" })
      .then((r) => (r.ok ? (r.json() as Promise<Tls>) : null))
      .then((v) => alive && v && v.configured > 0 && (v.level !== "" || v.server_pq === false) && setTls(v))
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, []);

  if (!tls) return null;
  const level = Number(tls.level);
  const values = { configured: tls.configured, level, group: tls.group };
  const serverClassic = tls.server_pq === false;
  const lower = serverClassic || level < tls.configured;
  const rsa = tls.sigalg.startsWith("rsa"); // 서버 인증서가 RSA 로 서명했다 (both 모드에서 ML-DSA 를 못 쓰는 브라우저)
  return (
    <section aria-label={t("title")} className="w-full max-w-sm rounded-lg border border-slate-200 bg-white px-5 py-3 text-sm shadow-sm">
      <h2 className="mb-1 font-semibold text-slate-800">{t("title")}</h2>
      <p className={lower ? "text-amber-800" : "text-slate-700"}>
        {serverClassic
          ? t("serverClassic", { configured: tls.configured, group: tls.group ? `(${tls.group})` : "" })
          : level === 0 ? t("classical", values) : lower ? t("lower", values) : t("same", values)}
      </p>
      {rsa && <p role="alert" className="mt-2 text-amber-800">{t("rsa")}</p>}
    </section>
  );
}
