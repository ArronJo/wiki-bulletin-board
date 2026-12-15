"use client";

import { Suspense, useEffect, useState, type FormEvent } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { api, ApiError, safeNext, type Me } from "@/lib/api";
import { ErrorText, Field, PrimaryButton, TextInput } from "@/components/ui";
import { PasswordRuleHint } from "@/components/PasswordRuleHint";
import { postWithPassword } from "@/lib/passwordEnvelope";

// 비밀번호 변경 (docs/design/06. 화면 정의.md §4-2). 강제 변경 상태면 다른 화면으로 못 나간다.
function PasswordForm() {
  const router = useRouter();
  const t = useTranslations("auth");
  const tc = useTranslations("common");
  const next = safeNext(useSearchParams().get("next"));
  const [me, setMe] = useState<Me | null>(null);
  const [current, setCurrent] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<Me>("/api/auth/me").then(setMe).catch(() => {});
  }, []);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (password !== confirm) {
      setError(t("password.mismatch"));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await postWithPassword("/api/auth/password", "change", { current_password: current, new_password: password });
      router.replace(next === "/password" ? "/" : next);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("password.failed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-50 px-4">
      <form onSubmit={submit} className="w-full max-w-sm space-y-4 rounded-lg border border-slate-200 bg-white p-8 shadow-sm">
        <h1 className="text-xl font-bold text-slate-900">{t("password.title")}</h1>
        {me?.must_change_password && (
          <p className="rounded bg-amber-50 px-3 py-2 text-sm text-amber-900">{t(me.password_breached ? "password.breachedLoggedIn" : "password.tempNotice")}</p>
        )}
        <ErrorText>{error}</ErrorText>
        <Field label={t("password.current")}>
          <TextInput type="password" value={current} onChange={(e) => setCurrent(e.target.value)} autoComplete="current-password" required autoFocus />
        </Field>
        <Field label={t("password.new")}>
          <TextInput type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" required />
          <PasswordRuleHint password={password} />
        </Field>
        <Field label={t("password.confirmNew")}>
          <TextInput type="password" value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="new-password" required />
        </Field>
        <PrimaryButton disabled={busy}>{t("password.submit")}</PrimaryButton>
        {me && !me.must_change_password && (
          <a href={next} className="block text-center text-sm text-slate-600 hover:underline">{tc("cancel")}</a>
        )}
      </form>
    </main>
  );
}

export default function PasswordPage() {
  return (
    <Suspense>
      <PasswordForm />
    </Suspense>
  );
}
