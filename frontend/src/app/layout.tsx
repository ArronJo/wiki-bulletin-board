import type { Metadata, Viewport } from "next";
import { SerwistProvider } from "@serwist/turbopack/react";
import localFont from "next/font/local";
import { headers } from "next/headers";
import { NextIntlClientProvider } from "next-intl";
import { getLocale, getTranslations } from "next-intl/server";
import { connection } from "next/server";
import "./globals.css";

// Pretendard — 폰트 파일을 빌드에 넣는다. 외부 폰트 서버를 부르지 않는다 (NFR-01 · NFR-07)
const pretendard = localFont({
  src: "../../node_modules/pretendard/dist/web/variable/woff2/PretendardVariable.woff2",
  variable: "--font-pretendard",
  weight: "45 920",
  display: "swap",
});

const API = process.env.WIKI_BACKEND_URL ?? `http://127.0.0.1:${process.env.WIKI_API_PORT ?? 8300}`;
type Branding = { name: string | null; has_logo: boolean; has_favicon: boolean; logo_type: string | null; favicon_type: string | null };

// 기본 아이콘 — public/favicon.ico · public/icon.svg (app/ 에 두면 파일 규칙이 아래 회사 아이콘을 덮는다)
const DEFAULT_ICONS: NonNullable<Metadata["icons"]> = {
  icon: [{ url: "/favicon.ico", sizes: "48x48", type: "image/x-icon" }, { url: "/icon.svg", type: "image/svg+xml" }],
};

/** 회사 설정 (FR-164, conf/branding.env). 서버에 못 물으면 null — 기본 화면 그대로 */
async function branding(): Promise<Branding | null> {
  try {
    const res = await fetch(`${API}/api/branding`, { cache: "no-store", signal: AbortSignal.timeout(1500) });
    return res.ok ? await res.json() : null;
  } catch {
    return null;
  }
}

/** 회사 파비콘 — WIKI_BRAND_FAVICON(.ico 등) 과 로고(svg · png). 둘 다 없으면 기본 아이콘 */
function icons(b: Branding | null): NonNullable<Metadata["icons"]> {
  const icon: { url: string; type: string }[] = [];
  if (b?.has_favicon && b.favicon_type) icon.push({ url: "/api/branding/favicon", type: b.favicon_type });
  if (b?.has_logo && (b.logo_type === "image/svg+xml" || b.logo_type === "image/png")) icon.push({ url: "/api/branding/logo", type: b.logo_type });
  return icon.length ? { icon } : DEFAULT_ICONS;
}

export async function generateMetadata(): Promise<Metadata> {
  const b = await branding();
  const t = await getTranslations("common");
  const title = b?.name ? t("appTitleWithBrand", { brand: b.name }) : t("appTitle"); // 브라우저 탭 · 북마크 이름 — 회사 이름이 있으면 '<회사 이름> 위키'
  return {
    title,
    description: t("appDescription"),
    applicationName: title,
    appleWebApp: { capable: true, title, statusBarStyle: "default" },
    icons: icons(b),
  };
}

export const viewport: Viewport = { themeColor: "#ffffff" };

export default async function RootLayout({ children }: LayoutProps<"/">) {
  // CSP nonce 는 요청마다 달라야 해서 화면을 미리 만들어 두지 않는다 (proxy.ts, D-65)
  await connection();
  const externalImage = (await headers()).get("x-wiki-external-image") === "on" ? "on" : "off";
  const locale = await getLocale(); // 쿠키 wiki_locale → 브라우저 언어 → 한국어 (src/i18n/request.ts)
  return (
    <html lang={locale} data-external-image={externalImage} className={`${pretendard.variable} h-full antialiased`}>
      <body className="min-h-full flex flex-col">
        {/* PWA 서비스 워커 등록 (app/sw.ts). 브라우저가 안전한 연결(https · localhost)로 볼 때만 등록된다 */}
        {/* 개발 모드(board-ctl.sh dev)에서는 끈다 — sw.js 를 요청 때마다 묶느라 첫 응답이 57초 걸려 등록이 실패했고
            (2026-11-21 실측), 켜져 있으면 캐시가 고친 화면 대신 옛 화면을 보여 줄 수 있다 */}
        <SerwistProvider swUrl="/serwist/sw.js" disable={process.env.NODE_ENV === "development"}>
          {/* 화면 문구 — 클라이언트 컴포넌트가 useTranslations 로 읽는다. 언어 · 문구는 src/i18n/request.ts 에서 물려받는다 */}
          <NextIntlClientProvider>{children}</NextIntlClientProvider>
        </SerwistProvider>
      </body>
    </html>
  );
}
