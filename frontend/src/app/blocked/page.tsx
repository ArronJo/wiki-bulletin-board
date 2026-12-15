import { Globe } from "lucide-react";
import { getTranslations } from "next-intl/server";

// IP 차단 안내 (FR-165) — 서버가 403 IP_BLOCKED 를 주면 화면이 여기로 온다 (lib/api.ts).
// API 를 부르지 않는다 — 부르면 다시 막혀 이 화면으로 돌아오기만 한다.
export async function generateMetadata() {
  const t = await getTranslations("auth");
  return { title: t("blocked.metaTitle") };
}

export default async function Blocked() {
  const t = await getTranslations("auth");
  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-50 px-4">
      <div className="w-full max-w-md rounded-lg border border-slate-200 bg-white p-8 text-center shadow-sm">
        <Globe size={40} strokeWidth={1.75} aria-hidden className="mx-auto text-slate-400" />
        <h1 className="mt-4 text-xl font-bold text-slate-900">{t("blocked.title")}</h1>
        <p className="mt-3 text-sm leading-relaxed text-slate-600">
          {t("blocked.body")}
        </p>
        <ul className="mt-4 space-y-1 text-left text-sm text-slate-600">
          <li>· {t("blocked.tipVpn")}</li>
          <li>· {t("blocked.tipAdmin")}</li>
        </ul>
        <a href="/login" className="mt-6 inline-block rounded border border-slate-300 px-4 py-2 text-sm text-slate-700 hover:bg-slate-50">
          {t("blocked.retry")}
        </a>
      </div>
    </main>
  );
}
