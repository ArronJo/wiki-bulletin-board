"use client";

import { Suspense, useEffect, useState, useSyncExternalStore, type FormEvent } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { api, ApiError, type Me } from "@/lib/api";
import { ErrorText, Field, PasswordField, PrimaryButton, TextInput } from "@/components/ui";
import { postWithPassword } from "@/lib/passwordEnvelope";
import { SetupDialog } from "./SetupDialog";
import { ChangePasswordDialog } from "./ChangePasswordDialog";
import { ServerStatus } from "./ServerStatus";
import { TlsLevel } from "./TlsLevel";
import { SignupDialog } from "./SignupDialog";
import { BRAND_LOGO_URL, useBranding } from "@/lib/branding";
import { LanguageButton, LanguageDialog, saveLocale } from "@/components/LanguageDialog";
import { BreachNoticeBanner } from "@/components/BreachNotice";
import { LOCALE_COOKIE } from "../../../messages";

type SetupStatus = { needs_setup: boolean; token_expires_at: string | null };


function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const t = useTranslations("auth");
  const tc = useTranslations("common");
  const locale = useLocale();
  // 로그인하면 언제나 프로젝트 선택 화면으로 간다 — 로그인 전에 보던 주소(?next=)로 돌아가지 않는다 (FR-115, 2026-11-18 요청자 지시)
  const next = "/";
  const [status, setStatus] = useState<SetupStatus | null>(null);
  const [loginId, setLoginId] = useState("");
  const [password, setPassword] = useState("");
  // 로그아웃된 까닭 안내는 주소(?expired=)에서 그때그때 만든다 — 언어를 바꾸면 새 언어로. 다른 오류가 생기면 그것을 보인다
  const [error, setError] = useState<string | null>(null);
  const [expiredShown, setExpiredShown] = useState(true);
  const expired = params.get("expired");
  const expiredText = !expiredShown || !expired ? null
    : expired === "replaced" ? t("login.expiredReplaced")
    : expired === "max" ? t("login.expiredMax")
    : t("login.expiredIdle");
  const [busy, setBusy] = useState(false);
  // 임시 비밀번호 강제 변경 팝업. current 는 방금 로그인에 쓴 비밀번호 (모르면 null — 팝업이 묻는다)
  const [mustChange, setMustChange] = useState<{ current: string | null; breached: boolean } | null>(null);
  const [setupHidden, setSetupHidden] = useState(false); // 최초 설정 팝업을 닫았을 때 — 버튼으로 다시 연다
  const brand = useBranding(); // 회사 이름 · 로고 (FR-164)
  const [logoBroken, setLogoBroken] = useState(false);
  // 회원가입 요청 (FR-87) — 시스템 설정이 켜져 있을 때만 버튼을 보인다 (서버도 꺼져 있으면 거절한다)
  const [signupOn, setSignupOn] = useState(false);
  const [signupOpen, setSignupOpen] = useState(false);
  // 처음 들어온 브라우저(언어 쿠키 없음) — 언어부터 고르게 한다. 고르지 않고 닫아도 지금 언어로 정해 다시 묻지 않는다
  // 쿠키는 브라우저에서만 읽는다 — 서버 렌더 때는 '있음' 으로 보고(팝업 없음), 화면이 붙은 뒤 다시 본다
  const noLangCookie = useSyncExternalStore(
    () => () => {},
    () => !document.cookie.split("; ").some((c) => c.startsWith(`${LOCALE_COOKIE}=`)),
    () => false,
  );
  const [langAsked, setLangAsked] = useState(false);
  const askLang = noLangCookie && !langAsked;
  const setAskLang = (v: boolean) => setLangAsked(!v);
  useEffect(() => {
    api<{ enabled: boolean }>("/api/signup/status", { redirectOnAuth: false })
      .then((r) => setSignupOn(r.enabled))
      .catch(() => {});
  }, []);

  useEffect(() => {
    api<SetupStatus>("/api/setup/status", { redirectOnAuth: false })
      .then(setStatus)
      .catch(() => setError(tc("networkError")));
  }, [tc]);

  // 다른 화면에서 "비밀번호를 먼저 바꿔야 한다" 로 넘어온 경우 (?change=1) — 로그인은 되어 있으니 팝업만 띄운다
  const changeParam = params.get("change");
  useEffect(() => {
    if (!changeParam) return;
    api<Me>("/api/auth/me", { redirectOnAuth: false })
      .then((me) => {
        if (me.must_change_password) setMustChange({ current: null, breached: !!me.password_breached });
        else router.replace(next);
      })
      .catch(() => {});
  }, [changeParam, next, router]);

  function afterLogin(me: Me, usedPassword: string | null = null) {
    // 이 사용자가 고른 언어가 지금 화면과 다르면 서버가 쿠키를 바꿔 내려 줬다 — 화면을 서버에서 다시 그린다
    const relocale = !!me.locale && me.locale !== locale;
    if (me.must_change_password) {
      setMustChange({ current: usedPassword, breached: !!me.password_breached });
      if (relocale) router.refresh();
    } else if (relocale) window.location.replace(next);
    else router.replace(next);
  }

  async function logout() {
    await api("/api/auth/logout", { method: "POST", redirectOnAuth: false }).catch(() => {});
    setMustChange(null);
    setPassword("");
    router.replace("/login");
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setExpiredShown(false);
    try {
      const me = await postWithPassword<Me>("/api/auth/login", "login", { login_id: loginId, password }, {}, { redirectOnAuth: false });
      afterLogin(me, password);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("login.failed"));
      setPassword("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="relative flex min-h-screen flex-col items-center justify-center gap-3 bg-slate-50 px-4">
      {/* 언어 바꾸기 — 오른쪽 위 */}
      <div className="absolute right-4 top-4">
        <LanguageButton />
      </div>
      {/* 게시 중인 개인정보 유출 안내 — 로그인하지 못하는 사람도 여기서 본다 */}
      <BreachNoticeBanner variant="login" />
      <form onSubmit={submit} className="w-full max-w-sm space-y-4 rounded-lg border border-slate-200 bg-white p-8 shadow-sm">
        {(brand?.name || (brand?.has_logo && !logoBroken)) && (
          <div className="flex items-center justify-center gap-3 border-b border-slate-100 pb-5">
            {brand.has_logo && !logoBroken && (
              // 서버가 주는 작은 그림 하나 — next/image 의 최적화가 필요 없다
              // eslint-disable-next-line @next/next/no-img-element
              <img src={BRAND_LOGO_URL} alt={brand.name ? t("login.logoAlt", { brand: brand.name }) : t("login.logoAltDefault")} onError={() => setLogoBroken(true)} className="h-10 w-auto max-w-[160px] shrink-0 object-contain" />
            )}
            {brand.name && <p className="brand-name text-2xl tracking-tight text-slate-900">{brand.name}</p>}
          </div>
        )}
        <h1 className="text-xl font-bold text-slate-900">{t("login.title")}</h1>
        <ErrorText>{error ?? expiredText}</ErrorText>
        <Field label={t("loginId")}>
          <TextInput value={loginId} onChange={(e) => setLoginId(e.target.value)} autoComplete="username" required autoFocus />
        </Field>
        <PasswordField label={t("passwordField")} value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required />
        <PrimaryButton disabled={busy || !status || status.needs_setup}>{t("login.submit")}</PrimaryButton>
        {status?.needs_setup && setupHidden && (
          <button type="button" onClick={() => setSetupHidden(false)} className="block w-full text-center text-sm text-blue-700 hover:underline">
            {t("login.openSetup")}
          </button>
        )}
        {signupOn && !status?.needs_setup && (
          <p className="border-t border-slate-100 pt-4 text-center text-sm text-slate-600">
            {t("login.noAccount")}{" "}
            <button type="button" onClick={() => setSignupOpen(true)} className="font-semibold text-blue-700 hover:underline">
              {t("signup.title")}
            </button>
          </p>
        )}
      </form>
      <ServerStatus />
      <TlsLevel />
      {askLang && (
        <LanguageDialog
          first
          onApplied={() => setAskLang(false)}
          onClose={() => {
            setAskLang(false);
            saveLocale(locale).catch(() => {});
          }}
        />
      )}
      {status?.needs_setup && !setupHidden && !askLang && (
        <SetupDialog initialExpiresAt={status.token_expires_at} onDone={(me) => afterLogin(me)} onClose={() => setSetupHidden(true)} />
      )}
      {signupOpen && <SignupDialog onClose={() => setSignupOpen(false)} />}
      {mustChange && (
        <ChangePasswordDialog knownCurrent={mustChange.current} breached={mustChange.breached} onDone={() => router.replace(next)} onLogout={logout} />
      )}
    </main>
  );
}

export default function LoginPage() {
  return (
    <Suspense>
      <LoginForm />
    </Suspense>
  );
}
