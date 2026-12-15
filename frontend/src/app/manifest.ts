import type { MetadataRoute } from "next";
import { getLocale, getTranslations } from "next-intl/server";

// PWA 앱 정보 (/manifest.webmanifest). 브라우저의 '앱 설치' 가 읽는다.
// 아이콘은 public/ 의 PNG — public/icon.svg 와 같은 그림을 크기별로 그린 것 (scripts/lib/pwa-icons.py 로 다시 만든다)
// 이름 · 설명은 설치하는 사람의 화면 언어를 따른다 (다국어)
export default async function manifest(): Promise<MetadataRoute.Manifest> {
  const t = await getTranslations("common");
  return {
    name: t("appTitle"),
    short_name: t("appTitle"),
    description: t("appDescription"),
    lang: await getLocale(),
    start_url: "/",
    scope: "/",
    display: "standalone",
    background_color: "#ffffff",
    theme_color: "#ffffff",
    icons: [
      { src: "/pwa-192.png", sizes: "192x192", type: "image/png", purpose: "any" },
      { src: "/pwa-512.png", sizes: "512x512", type: "image/png", purpose: "any" },
      { src: "/pwa-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
