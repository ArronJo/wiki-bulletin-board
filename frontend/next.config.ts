import type { NextConfig } from "next";
import { withSerwist } from "@serwist/turbopack";
import createNextIntlPlugin from "next-intl/plugin";

// FastAPI 주소. 127.0.0.1 에서만 열린다 (docs/design/03. 아키텍처.md §2-2).
// rewrites 는 빌드 때 값이 고정되므로, 바꾸려면 다시 빌드한다.
const BACKEND_URL = process.env.WIKI_BACKEND_URL ?? "http://127.0.0.1:8300";

const nextConfig: NextConfig = {
  // 운영 서버에 node_modules 없이 배포 (docs/design/07. 패키지.md §3)
  output: "standalone",
  // 브라우저는 Next.js 주소 하나만 안다. /api/* 는 FastAPI 로 그대로 넘긴다 (§2-1)
  // 옮긴 화면의 옛 주소 — 임시 리다이렉트(307). 영구(301 · 308)는 브라우저에 박혀 되돌릴 수 없어 쓰지 않는다
  // 끝에 / 가 붙은 주소를 Next.js 가 308(영구)로 돌려보내지 않게 한다 (2026-12-08 요청자 지시 — 일반 사용자에게 영구 리다이렉트를 주지 않는다).
  // 끝 / 떼기는 nginx 가 307(임시)로 한다 (scripts/lib/nginx.conf.template). nginx 를 거치지 않은 요청은 그대로 404
  skipTrailingSlashRedirect: true,
  async redirects() {
    return [{ source: "/account/ip-location", destination: "/admin/ip-location", permanent: false }];
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${BACKEND_URL}/api/:path*` }];
  },
  // 화면 데이터는 브라우저가 /api 로 받아 온다 (03 §2-4). 서버 컴포넌트 캐시 · 부분 프리페치는 쓰지 않는다
  reactCompiler: true,
  // 개발 모드(board-ctl.sh start dev)에서 nginx(https://127.0.0.1:3300) 너머로 dev 자원 · HMR 을 받게 허용. 빌드본에는 영향 없음
  allowedDevOrigins: ["127.0.0.1", "localhost"],
  // 개발 모드에서만 파일 변경을 폴링으로 본다. WSL 의 /mnt/c 는 Windows 쪽에서 고친 파일의 변경 알림이 오지 않아
  // 그대로면 새 파일 · 고친 파일을 못 알아챈다 (2026-11-21 실측). Turbopack 이 이 값을 읽는다 (next/dist/server/dev/hot-reloader-turbopack.js)
  ...(process.env.WIKI_DEV === "1" ? { watchOptions: { pollIntervalMs: 500 } } : {}),
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

// 다국어 (next-intl) — 요청마다 언어 · 문구를 정하는 곳: src/i18n/request.ts
const withNextIntl = createNextIntlPlugin("./src/i18n/request.ts");

// PWA 서비스 워커 (Serwist, app/sw.ts) — 빌드 설정만 더한다
export default withNextIntl(withSerwist(nextConfig));
