import { NextResponse, type NextRequest } from "next/server";

// 모든 화면에 CSP(콘텐츠 보안 정책)를 붙이고, 세션 쿠키가 없으면 로그인 화면으로 보낸다 (D-65).
// 로그인 판정은 안내일 뿐, 진짜 판정은 FastAPI (docs/design/03. 아키텍처.md §3-6).
// 리다이렉트는 307 (임시). 영구 리다이렉트(301 · 308)는 브라우저에 박혀 되돌릴 수 없다.

/**
 * 차단을 기본으로 하고 쓰는 기능만 연다. 문제가 생기면 해당 줄 하나만 푼다.
 * - script: 요청마다 새로 만든 nonce 가 붙은 스크립트와 그 스크립트가 불러온 것만 실행한다
 * - style: 편집기 · 내보내기 인쇄 틀이 인라인 스타일을 써서 unsafe-inline 을 둔다
 * - img: 외부 이미지(FR-150)가 켜져 있을 때만 https 를 연다 (시스템 설정, FR-150-1)
 * - frame: 구글 지도(FR-146)만. maps.google.com 이 www.google.com 으로 넘긴다
 */
function cspHeader(nonce: string, externalImages: boolean): string {
  const dev = process.env.NODE_ENV === "development"; // React 개발 모드는 eval 을 쓴다
  return [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${dev ? " 'unsafe-eval'" : ""}`,
    "style-src 'self' 'unsafe-inline'",
    `img-src 'self' data: blob:${externalImages ? " https:" : ""}`,
    "font-src 'self'",
    `connect-src 'self'${dev ? " ws: wss:" : ""}`,
    "frame-src https://maps.google.com https://www.google.com",
    "worker-src 'self'",
    "manifest-src 'self'",
    "media-src 'none'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
}

const API = process.env.WIKI_BACKEND_URL ?? `http://127.0.0.1:${process.env.WIKI_API_PORT ?? 8300}`;

/**
 * 사용자의 쿠키로 서버(FastAPI)를 부를 때 붙일 헤더. 접속 주소(nginx 가 덮어쓴 x-forwarded-for)와 nginx 표(x-wiki-proxy)를
 * 반드시 함께 넘긴다 — 빠지면 FastAPI 가 이 요청을 127.0.0.1(이 PC)로 보아 IP 차단을 건너뛰고, 막힌 사람의 세션을 늘려 준다
 * (보안 점검 2차 F7). 사용자의 쿠키로 서버를 부르는 곳은 모두 이 함수를 쓴다.
 */
function backendHeaders(request: NextRequest, cookie: string): Record<string, string> {
  const headers: Record<string, string> = { cookie };
  const xff = request.headers.get("x-forwarded-for"); // nginx 가 덮어쓴 접속 주소 — FastAPI 의 IP 차단이 이 값을 본다
  if (xff) headers["x-forwarded-for"] = xff;
  const mark = request.headers.get("x-wiki-proxy"); // nginx 가 붙인 표 — 있어야 FastAPI 가 위 주소를 믿는다 (F38)
  if (mark) headers["x-wiki-proxy"] = mark;
  return headers;
}

/** 외부 이미지 설정을 서버에 묻는다. 알 수 없으면 막는다. 미리 가져오기는 묻지 않는다 (로그인 유지 시간을 늘리지 않게) */
async function externalImagesOn(request: NextRequest): Promise<boolean> {
  const cookie = request.headers.get("cookie");
  if (!cookie || request.nextUrl.pathname.startsWith("/login") || request.headers.has("next-router-prefetch")) return false;
  try {
    const res = await fetch(`${API}/api/features`, { headers: backendHeaders(request, cookie), cache: "no-store", signal: AbortSignal.timeout(1500) });
    return res.ok && (await res.json()).external_image === true;
  } catch {
    return false;
  }
}

/** 로그인이 살아 있는지 서버에 묻는다 (세션을 연장하지 않는 /api/auth/session). 알 수 없으면 '아니다' */
async function sessionAlive(request: NextRequest): Promise<boolean> {
  const cookie = request.headers.get("cookie");
  if (!cookie) return false;
  try {
    const res = await fetch(`${API}/api/auth/session`, { headers: backendHeaders(request, cookie), cache: "no-store", signal: AbortSignal.timeout(1500) });
    return res.ok;
  } catch {
    return false;
  }
}

/**
 * 판정에 쓸 경로 — 퍼센트 인코딩을 푼 것. Next 는 public 폴더 파일을 찾을 때 경로를 풀어서 찾으므로, 풀기 전 값으로만 보면
 * /%6fss/sbom.json 이 '/oss/ 아님' 으로 지나가 로그인 없이 받혔다 (보안 점검 2차 F10). 풀 수 없는 경로는 null
 */
function decodedPath(pathname: string): string | null {
  try {
    return decodeURIComponent(pathname);
  } catch {
    return null;
  }
}

export async function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;
  const plain = decodedPath(pathname);
  if (plain === null) return new NextResponse(null, { status: 400 });
  // /oss/* — 오픈소스 목록 · SBOM · CBOM (도움말 화면). 아래의 쿠키 '있음' 검사만으로는 아무 값이나 넣은 쿠키로 받을 수 있어
  // 세션이 실제로 살아 있는지 서버에 확인한다 (2026-12-07 보안 점검 F28). 인코딩을 푼 경로로 본다 (2차 F10)
  if ((pathname.startsWith("/oss/") || plain.startsWith("/oss/")) && !(await sessionAlive(request))) {
    return new NextResponse(null, { status: 404 });
  }
  // /blocked — IP 차단 안내 (FR-165). 로그인 없이 보여야 한다 (막힌 사람은 로그인할 수 없다)
  // /breach-notice · /breach-check — 개인정보 유출 안내 · 개인별 유출 항목 조회. 통지를 받은 사람이 바로 들어온다 (위키 계정이 없을 수 있다)
  const breachPage = pathname === "/breach-notice" || pathname === "/breach-check";
  if (!pathname.startsWith("/login") && !pathname.startsWith("/blocked") && !breachPage && !request.cookies.has("wiki_session")) {
    const url = request.nextUrl.clone();
    url.pathname = "/login";
    url.search = new URLSearchParams({ next: pathname + request.nextUrl.search }).toString();
    return NextResponse.redirect(url, 307);
  }
  const nonce = Buffer.from(crypto.randomUUID()).toString("base64");
  const externalImages = await externalImagesOn(request);
  const csp = cspHeader(nonce, externalImages);
  // Next.js 가 요청 헤더의 CSP 에서 nonce 를 읽어 자기 스크립트에 붙인다
  const headers = new Headers(request.headers);
  headers.set("x-nonce", nonce);
  headers.set("x-wiki-external-image", externalImages ? "on" : "off"); // 화면의 자리표시용. 브라우저가 보낸 값은 덮어쓴다
  headers.set("Content-Security-Policy", csp);
  const response = NextResponse.next({ request: { headers } });
  response.headers.set("Content-Security-Policy", csp);
  return response;
}

export const config = {
  // /api · Next.js 정적 파일 · 아이콘(favicon.ico · icon.svg · apple-icon.png)은 제외 — 로그인 화면에서도 아이콘이 보이게
  // PWA 파일(서비스 워커 /serwist/* · /manifest.webmanifest · /pwa-*.png)도 제외 — 로그인 전에도 받아야 설치된다
  matcher: ["/((?!api|_next/static|_next/image|favicon\\.ico|icon\\.svg|apple-icon\\.png|serwist/|manifest\\.webmanifest|pwa-).*)"],
};
