import type { Locale, Messages } from "../../messages";

// 열쇠 이름을 tsc 가 확인한다 — 없는 열쇠를 쓰면 빌드가 실패한다
declare module "next-intl" {
  interface AppConfig {
    Locale: Locale;
    Messages: Messages;
  }
}
