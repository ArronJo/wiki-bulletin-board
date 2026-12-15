// FastAPI 호출 (docs/design/05. API 명세.md). 같은 주소의 /api/* 로만 부른다.

import { DEFAULT_LOCALE, isLocale, MESSAGES, type Messages } from "../../messages";

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public body: Record<string, unknown> = {},
  ) {
    super(message);
  }
}

// fresh — 바꾼 직후 다시 읽을 때. 앞서 보낸 같은 조회(바꾸기 전 값)를 함께 쓰지 않고 새로 보낸다
type Options = { method?: string; body?: unknown; redirectOnAuth?: boolean; fresh?: boolean };

// 성공한 요청은 서버의 미사용 시간을 다시 채운다 — 상단바 남은 시간(SessionTimer)이 이것을 듣는다
// 세션을 연장하지 않는 요청이라 뺀다 — 남은 시간 조회 · 화면 언어 고르기 · 게시 중인 유출 안내(인증 없이 받는 주소)
const NO_TOUCH = new Set(["/api/auth/session", "/api/auth/locale", "/api/breach-notices"]);
const activity = new Set<(at: number) => void>();

export function onApiActivity(fn: (at: number) => void): () => void {
  activity.add(fn);
  return () => {
    activity.delete(fn);
  };
}

/** api() 를 거치지 않고 직접 fetch 한 요청(이미지 업로드)이 성공했을 때 부른다 */
export function noteApiActivity(): void {
  const t = Date.now();
  activity.forEach((fn) => fn(t));
}

// 같은 요청 한 번만 (NFR-14) — 같은 방법 · 주소 · 본문의 요청이 처리 중이거나 끝난 지 이 시간이 안 됐으면
// 새로 보내지 않고 앞 요청의 결과를 함께 쓴다. 버튼을 연달아 눌러도 서버에는 한 번만 간다.
// 서버도 같은 창으로 거른다 (backend/app/policy.py REQUEST_GUARD_WINDOW_MS) — 여기 값은 화면 쪽 사본이다
const SAME_REQUEST_MS = 100;
const inFlight = new Map<string, { promise: Promise<unknown>; doneAt: number | null }>();

export function api<T>(path: string, opts: Options = {}): Promise<T> {
  const { method = "GET", body } = opts;
  const key = `${method} ${path} ${body === undefined ? "" : JSON.stringify(body)}`;
  const hit = inFlight.get(key);
  if (!opts.fresh && hit && (hit.doneAt === null || Date.now() - hit.doneAt < SAME_REQUEST_MS)) return hit.promise as Promise<T>;
  const entry: { promise: Promise<unknown>; doneAt: number | null } = { promise: send<T>(path, opts), doneAt: null };
  inFlight.set(key, entry);
  entry.promise
    .catch(() => {}) // 실패도 같은 결과를 함께 쓴다. 여기서는 기록만 한다 (부른 쪽이 오류를 받는다)
    .finally(() => {
      entry.doneAt = Date.now();
      setTimeout(() => {
        if (inFlight.get(key) === entry) inFlight.delete(key);
      }, SAME_REQUEST_MS);
    });
  return entry.promise as Promise<T>;
}

async function send<T>(path: string, opts: Options): Promise<T> {
  const { method = "GET", body, redirectOnAuth = true } = opts;
  const res = await fetch(path, {
    method,
    credentials: "same-origin",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = (await res.json().catch(() => ({}))) as Record<string, unknown>;
  if (res.ok) {
    if (!NO_TOUCH.has(path)) noteApiActivity();
    return data as T;
  }

  const code = String(data.code ?? `HTTP_${res.status}`);
  const message = String(data.message ?? clientMessages().common.requestFailed);
  // IP 차단 (FR-165) — 로그인 화면이 부르는 것(redirectOnAuth: false)까지 모두 안내 화면으로. 그 화면은 API 를 부르지 않는다
  if (code === "IP_BLOCKED" && typeof window !== "undefined" && !window.location.pathname.startsWith("/blocked")) {
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- 아래 주석과 같은 까닭
    window.location.assign("/blocked");
  }
  // 로그인이 풀리면 화면 상태를 모두 버리도록 전체 새로고침으로 보낸다 (React 밖이라 router 를 쓸 수 없다)
  if (redirectOnAuth && typeof window !== "undefined") {
    const here = window.location.pathname + window.location.search;
    if (res.status === 401) {
      const q = new URLSearchParams({ next: here });
      if (code === "SESSION_EXPIRED") q.set("expired", "idle");
      if (code === "SESSION_MAX_AGE") q.set("expired", "max");
      if (code === "SESSION_REPLACED") q.set("expired", "replaced"); // 다른 기기에서 로그인 (FR-158)
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- 위 주석
      window.location.assign(`/login?${q}`);
    } else if (code === "PASSWORD_CHANGE_REQUIRED") {
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- 위 주석
      window.location.assign(`/login?change=1&next=${encodeURIComponent(here)}`);
    }
  }
  throw new ApiError(res.status, code, message, data);
}

export type Me = {
  id: number;
  login_id: string;
  display_name: string;
  role: "primary-owner" | "owner" | "member";
  must_change_password: boolean;
  password_breached?: boolean; // 바꿔야 하는 까닭이 '로그인 때 유출로 확인됨' 이다 (임시 비밀번호가 아니다)
  locale: "ko" | "en" | null; // 고른 화면 언어. null 이면 고른 적 없음 (브라우저 언어)
  /** 비밀번호를 바꾼 지 정해진 날수가 지났고, 이번 로그인에서 '다음에 변경하기' 를 누르지 않았다 (서버 판정) */
  password_change_due: boolean;
  password_age_days?: number;
  password_change_remind_days?: number;
};

export type PasswordPolicy = {
  min_length: number;
  max_length: number;
  requires: string[];
  forbids: string[];
};

/**
 * 로그인 뒤 돌아갈 주소. 같은 사이트 경로만 허용한다 (다른 사이트로 보내는 공격 방지).
 * 글자 비교로 거르지 않고 브라우저와 같은 URL 해석기로 풀어 본다 — 탭 · 줄바꿈 · 역슬래시를 끼우면
 * 글자 검사는 통과하면서 브라우저는 `//evil.example` 로 읽는다.
 */
export function safeNext(next: string | null): string {
  if (!next || !next.startsWith("/")) return "/";
  const base = "http://wiki.invalid";
  try {
    const u = new URL(next, base);
    if (u.origin !== base) return "/";
    const out = u.pathname + u.search + u.hash;
    // `/.//evil.example` 은 해석하면 경로가 `//evil.example` 이 된다 — 그 글자를 브라우저는 다른 사이트(//호스트)로 읽는다
    // (2026-12-08 보안 점검 F4). 돌려줄 글자를 한 번 더 같은 해석기로 풀어 같은 사이트인지 보고, `//` · `/\` 시작도 막는다
    if (out.startsWith("//") || out.startsWith("/\\") || new URL(out, base).origin !== base) return "/";
    return out;
  } catch {
    return "/";
  }
}

/** React 밖(이 파일 같은 곳)에서 쓰는 지금 화면 언어의 문구 — <html lang> 은 layout 이 서버에서 정한 언어다 */
export function clientMessages(): Messages {
  const lang = typeof document === "undefined" ? null : document.documentElement.lang;
  return MESSAGES[isLocale(lang) ? lang : DEFAULT_LOCALE];
}
