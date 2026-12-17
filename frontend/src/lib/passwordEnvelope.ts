import { gcm } from "@noble/ciphers/aes.js";
import { hkdf } from "@noble/hashes/hkdf.js";
import { sha384 } from "@noble/hashes/sha2.js";
import { ml_kem1024 } from "@noble/post-quantum/ml-kem.js";
import { api, ApiError, clientMessages } from "@/lib/api";

// 전송 봉투 — TLS 와 별도로 비밀번호와 로그인 · 최초 설정 · 회원가입에서 입력한 개인정보를 한 번 더 암호화해 보낸다 (FR-134, D-53).
// HTTPS 가 없어도(http) 이 값들이 평문으로 다니지 않는다 (2026-12-16 요청자 지시). 담는 필드: 서버 password_transport.FIELDS.
// 서버 짝: backend/app/password_transport.py. 암호 구현은 이 두 파일에만 둔다 (교체 경계).
//   ML-KEM-1024 캡슐화(@noble/post-quantum, NIST 보안 수준 5 — 2026-12-17 에 768 에서 올림) → HKDF-SHA384(@noble/hashes) → AES-256-GCM(@noble/ciphers)
// WebCrypto(crypto.subtle) 를 쓰지 않는다 — https · localhost 에서만 있어, 다른 PC 에서 http 로 열면 봉투를 만들지 못해
// 로그인이 되지 않았다. 난수는 crypto.getRandomValues (http 에서도 있다)
// 알고리즘 교체 (2026-12-09): 판(v) 마다 구현을 SUITES 에 둔다. 서버(password_transport.SUITES)와 같은 판 번호 · 같은 구현으로 맞춘다.
// 서버가 내준 키의 판을 보고 그 판의 구현으로 봉투를 만든다 — 모르는 판이면 만들지 않는다 (화면을 새로 고치면 새 코드를 받는다)

type Purpose = "login" | "setup" | "change" | "reauth" | "signup";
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

/** 3판 — ML-KEM-1024 → HKDF-SHA384 → AES-256-GCM (CNSA 2.0 알고리즘). 서버 짝: password_transport._MlKem1024Suite. 1 · 2판은 지웠다 */
async function sealV3(k: PasswordKey, purpose: Purpose, fields: Record<string, string>): Promise<Sealed> {
  const LABEL = "wiki-pwenv-v3";
  const { cipherText, sharedSecret } = ml_kem1024.encapsulate(b64d(k.public_key));
  const key = hkdf(sha384, sharedSecret, b64d(k.challenge), enc.encode(`${LABEL}|${purpose}`), 32);
  sharedSecret.fill(0);
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ct = gcm(key, iv, enc.encode(`${LABEL}|${k.key_id}|${purpose}`)).encrypt(enc.encode(JSON.stringify(fields)));
  key.fill(0);
  return { kem_ct: b64e(cipherText), iv: b64e(iv), ct: b64e(ct) };
}

// 판 번호 → 구현. 새 알고리즘은 판을 더한다 (서버와 같은 번호). 다 옮긴 옛 판은 지운다
const SUITES: Record<number, (k: PasswordKey, purpose: Purpose, fields: Record<string, string>) => Promise<Sealed>> = { 3: sealV3 };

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
 * 값을 봉투에 넣어 보낸다. 서버가 키를 바꿨으면(재기동 · 만료) 새 키로 한 번 더 보낸다.
 * fields 는 봉투에 넣을 값들(비밀번호 · 개인정보 — 서버 password_transport.FIELDS 와 같은 이름), rest 는 함께 보낼 평문 필드.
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
