import { createSerwistRoute } from "@serwist/turbopack";

// 서비스 워커 파일(/serwist/sw.js)을 빌드 때 만든다 (Serwist Turbopack 방식). 내용은 app/sw.ts.
// 응답에 Service-Worker-Allowed: / 가 붙어 사이트 전체를 범위로 잡는다.
export const { dynamic, dynamicParams, revalidate, generateStaticParams, GET } = createSerwistRoute({
  swSrc: "src/app/sw.ts",
  // 오픈소스 목록 · SBOM(JSON, 도움말에서 가끔 여는 큰 파일)은 미리 받지 않는다
  globIgnores: ["public/oss/**"],
  useNativeEsbuild: true,
});
