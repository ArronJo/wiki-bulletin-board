/// <reference lib="esnext" />
/// <reference lib="webworker" />
// 서비스 워커 (PWA, docs/design/03 §2-6). Serwist 가 빌드 때 이 파일을 묶어 /serwist/sw.js 로 낸다 (app/serwist/[path]/route.ts).
//
// 하는 일은 화면 파일(빌드된 JS · CSS · 폰트 · 아이콘)을 미리 받아 두는 것뿐이다.
// - /api 응답(페이지 내용 · 로그인 · 감사 로그)은 저장하지 않는다 — runtimeCaching 을 비워 둔다.
//   저장하면 로그아웃 · 권한 회수 뒤에도 이 PC 에 내용이 남는다.
// - 오프라인 화면은 두지 않는다. 위키는 서버가 있어야 동작한다.
import type { PrecacheEntry, SerwistGlobalConfig } from "serwist";
import { Serwist } from "serwist";

declare global {
  interface WorkerGlobalScope extends SerwistGlobalConfig {
    __SW_MANIFEST: (PrecacheEntry | string)[] | undefined;
  }
}

declare const self: ServiceWorkerGlobalScope;

const serwist = new Serwist({
  precacheEntries: self.__SW_MANIFEST,
  skipWaiting: true,
  clientsClaim: true,
  disableDevLogs: true,
  runtimeCaching: [],
});

serwist.addEventListeners();
