// 화면 문구 — 언어별 · 영역별 JSON 을 하나로 묶는다 (다국어, src/i18n/request.ts).
// 영역(이름공간) 하나 = 파일 하나. 열쇠는 ko 와 en 이 같아야 한다 (scripts/i18n-check.mjs 가 확인)
import koCommon from "./ko/common.json";
import koAuth from "./ko/auth.json";
import koAdmin from "./ko/admin.json";
import koSettings from "./ko/settings.json";
import koEditor from "./ko/editor.json";
import koShell from "./ko/shell.json";
import koPages from "./ko/pages.json";
import enCommon from "./en/common.json";
import enAuth from "./en/auth.json";
import enAdmin from "./en/admin.json";
import enSettings from "./en/settings.json";
import enEditor from "./en/editor.json";
import enShell from "./en/shell.json";
import enPages from "./en/pages.json";

// 언어를 늘리려면: 여기 LOCALES · LOCALE_NAMES 에 한 줄, messages/<언어>/*.json, 위 import 와 아래 MESSAGES,
// 서버 backend/app/i18n.py LOCALES 와 schema 의 CHECK, 서버 번역 파일을 함께 늘린다
export const LOCALES = ["ko", "en"] as const;
export type Locale = (typeof LOCALES)[number];
export const DEFAULT_LOCALE: Locale = "ko";
export const LOCALE_COOKIE = "wiki_locale";
// 언어 고르기 목록에 보이는 이름 — 그 언어로 쓴 이름이라 화면 언어와 상관없이 그대로 보인다
export const LOCALE_NAMES: Record<Locale, string> = { ko: "한국어", en: "English" }; // 서버(backend/app/i18n.py)와 같은 이름

const ko = { common: koCommon, auth: koAuth, admin: koAdmin, settings: koSettings, editor: koEditor, shell: koShell, pages: koPages };
const en = { common: enCommon, auth: enAuth, admin: enAdmin, settings: enSettings, editor: enEditor, shell: enShell, pages: enPages };

export type Messages = typeof ko;
export const MESSAGES: Record<Locale, Messages> = { ko, en: en as Messages };

export function isLocale(v: unknown): v is Locale {
  return typeof v === "string" && (LOCALES as readonly string[]).includes(v);
}

/** 'en-US,en;q=0.9,ko;q=0.8' → 지원하는 언어 중 가중치가 가장 큰 것 (backend/app/i18n.py from_accept_language 와 같은 규칙) */
export function fromAcceptLanguage(header: string | null | undefined): Locale | null {
  let best: [number, Locale] | null = null;
  for (const part of (header ?? "").split(",")) {
    const [tag, rest = ""] = part.trim().split(";");
    const lang = tag.trim().toLowerCase().split("-")[0];
    if (!isLocale(lang)) continue;
    const q = rest.trim().startsWith("q=") ? Number(rest.trim().slice(2)) || 0 : 1;
    if (!best || q > best[0]) best = [q, lang];
  }
  return best ? best[1] : null;
}
