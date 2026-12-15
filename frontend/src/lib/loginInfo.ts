// 로그인한 기기 · 위치를 사람이 읽는 글자로 (디바이스 관리 · 계정 메뉴의 직전 로그인이 함께 쓴다)

export type Locale = "ko" | "en";
export type Location = { scope: "local" | "private" | "public" | "unknown"; country: string | null; region: string | null; city: string | null; label: string };
export type Device = { browser: string | null; browser_version: string | null; os: string | null; os_version: string | null };

export function deviceName(d: Device, unknown: string): string {
  const browser = [d.browser, d.browser_version?.split(".")[0]].filter(Boolean).join(" ");
  const os = [d.os, d.os_version].filter(Boolean).join(" ");
  return [browser, os].filter(Boolean).join(" · ") || unknown;
}

// 나라 이름은 브라우저에 들어 있는 이름표로 화면 언어로 (Intl.DisplayNames — 외부 데이터 없음). 주/도 · 도시는 출처의 영문 그대로
const COUNTRY = typeof Intl.DisplayNames === "function"
  ? { ko: new Intl.DisplayNames(["ko"], { type: "region" }), en: new Intl.DisplayNames(["en"], { type: "region" }) }
  : null;

export function place(l: Location, lang: Locale): string {
  if (!l.country) return l.label;
  let country = l.country;
  try {
    country = COUNTRY?.[lang].of(l.country) ?? l.country;
  } catch {
    // 모르는 코드면 코드 그대로
  }
  return [country, l.region, l.city].filter(Boolean).join(" · ");
}
