import { ml_kem768 } from "@noble/post-quantum/ml-kem.js";
import { api, ApiError, clientMessages } from "@/lib/api";

// 비밀번호 전송 봉투 — TLS 와 별도로 비밀번호를 한 번 더 암호화해 보낸다 (FR-134, D-53).
// 서버 짝: backend/app/password_transport.py. 암호 구현은 이 두 파일에만 둔다 (KCMVP 모듈로 바꿀 때 경계).
//   ML-KEM-768 캡슐화(@noble/post-quantum) → HKDF-SHA256 → AES-256-GCM (WebCrypto)
// 알고리즘 교체 (2026-12-09): 판(v) 마다 구현을 SUITES 에 둔다. 서버(password_transport.SUITES)와 같은 판 번호 · 같은 구현으로 맞춘다.
// 서버가 내준 키의 판을 보고 그 판의 구현으로 봉투를 만든다 — 모르는 판이면 만들지 않는다 (화면을 새로 고치면 새 코드를 받는다)

type Purpose = "login" | "setup" | "change" | "reauth";
type PasswordKey = { v: number; alg: string; key_id: string; public_key: string; challenge: string; expires_in: number };
export type PasswordEnvelope = { v: number; key_id: string; challenge: string; kem_ct: string; iv: string; ct: string };

const enc = new TextEncoder();

function b64d(s: string): Uint8Array<ArrayBuffer> {
  return Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
}

function b64e(b: Uint8Array): string {
  let s = "";
  for (const x of b) s += String.fromCharCode(x);
  return btoa(s);
}

type Sealed = { kem_ct: string; iv: string; ct: string };

/** 1판 — ML-KEM-768 → HKDF-SHA256 → AES-256-GCM. 서버 짝: password_transport._MlKem768Suite */
async function sealV1(k: PasswordKey, purpose: Purpose, fields: Record<string, string>): Promise<Sealed> {
  const LABEL = "wiki-pwenv-v1";
  const { cipherText, sharedSecret } = ml_kem768.encapsulate(b64d(k.public_key));
  const ikm = await crypto.subtle.importKey("raw", new Uint8Array(sharedSecret), "HKDF", false, ["deriveKey"]);
  const key = await crypto.subtle.deriveKey(
    { name: "HKDF", hash: "SHA-256", salt: b64d(k.challenge), info: enc.encode(`${LABEL}|${purpose}`) },
    ikm,
    { name: "AES-GCM", length: 256 },
    false,
    ["encrypt"],
  );
  sharedSecret.fill(0);
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ct = await crypto.subtle.encrypt(
    { name: "AES-GCM", iv, additionalData: enc.encode(`${LABEL}|${k.key_id}|${purpose}`) },
    key,
    enc.encode(JSON.stringify(fields)),
  );
  return { kem_ct: b64e(cipherText), iv: b64e(iv), ct: b64e(new Uint8Array(ct)) };
}

// 판 번호 → 구현. 새 알고리즘은 판을 더한다 (서버와 같은 번호). 다 옮긴 옛 판은 지운다
const SUITES: Record<number, (k: PasswordKey, purpose: Purpose, fields: Record<string, string>) => Promise<Sealed>> = { 1: sealV1 };

async function seal(purpose: Purpose, fields: Record<string, string>): Promise<PasswordEnvelope> {
  // api() 를 거치지 않는다 — 같은 요청 거르기가 앞 응답(이미 쓴 challenge)을 다시 내주면 안 된다
  // 만들 줄 아는 판을 알려 준다 — 서버가 둘 다 아는 가장 높은 판의 키를 준다 (알고리즘 교체 중에도 이 화면으로 로그인되게)
  const res = await fetch(`/api/auth/password-key?v=${Object.keys(SUITES).join(",")}`, { credentials: "same-origin", cache: "no-store" });
  if (!res.ok) throw new ApiError(res.status, `HTTP_${res.status}`, clientMessages().common.networkError);
  const k = (await res.json()) as PasswordKey;
  const suite = SUITES[k.v];
  if (!suite) throw new Error("지원하지 않는 비밀번호 봉투 버전"); // i18n-ok — 화면에 그대로 보이지 않는다 (부른 쪽이 자기 문구로 바꾼다)
  return { v: k.v, key_id: k.key_id, challenge: k.challenge, ...(await suite(k, purpose, fields)) };
}

// 같은 요청 한 번만 (NFR-14) — 봉투는 매번 달라 api() 의 거르기가 듣지 않는다. 그래서 봉투를 만들기 전 값으로 거른다
const SAME_REQUEST_MS = 100;
const inFlight = new Map<string, Promise<unknown>>();

/**
 * 비밀번호를 봉투에 넣어 보낸다. 서버가 키를 바꿨으면(재기동 · 만료) 새 키로 한 번 더 보낸다.
 * fields 는 봉투에 넣을 비밀번호들, rest 는 함께 보낼 평문 필드(아이디 등).
 */
export async function postWithPassword<T>(
  path: string,
  purpose: Purpose,
  fields: Record<string, string>,
  rest: Record<string, unknown> = {},
  opts: { redirectOnAuth?: boolean } = {},
): Promise<T> {
  const key = JSON.stringify([path, purpose, fields, rest]);
  const hit = inFlight.get(key);
  if (hit) return hit as Promise<T>;
  const p = send<T>(path, purpose, fields, rest, opts);
  inFlight.set(key, p);
  p.catch(() => {}).finally(() => setTimeout(() => inFlight.delete(key), SAME_REQUEST_MS));
  return p;
}

async function send<T>(path: string, purpose: Purpose, fields: Record<string, string>, rest: Record<string, unknown>,
  opts: { redirectOnAuth?: boolean }): Promise<T> {
  for (let attempt = 0; ; attempt++) {
    const password_envelope = await seal(purpose, fields);
    try {
      return await api<T>(path, { method: "POST", body: { ...rest, password_envelope }, ...opts });
    } catch (e) {
      if (attempt === 0 && e instanceof ApiError && e.code === "PASSWORD_KEY_EXPIRED") continue;
      throw e;
    }
  }
}
