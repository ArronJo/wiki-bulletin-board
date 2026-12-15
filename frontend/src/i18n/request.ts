import { cookies, headers } from "next/headers";
import { getRequestConfig } from "next-intl/server";
import { DEFAULT_LOCALE, fromAcceptLanguage, isLocale, LOCALE_COOKIE, MESSAGES } from "../../messages";

// 화면 언어 (다국어). 주소에 언어를 넣지 않는다 — 쿠키 wiki_locale → 브라우저 언어 → 한국어.
// 쿠키는 서버(PUT /api/auth/locale · 로그인)가 내려 준다. 서버 오류 메시지도 같은 쿠키를 본다 (backend/app/i18n.py)
export default getRequestConfig(async () => {
  const cookie = (await cookies()).get(LOCALE_COOKIE)?.value;
  const locale = isLocale(cookie) ? cookie : (fromAcceptLanguage((await headers()).get("accept-language")) ?? DEFAULT_LOCALE);
  return { locale, messages: MESSAGES[locale], timeZone: "Asia/Seoul" };
});
