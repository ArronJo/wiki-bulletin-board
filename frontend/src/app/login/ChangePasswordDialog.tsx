"use client";

import { useState, type FormEvent } from "react";
import { useTranslations } from "next-intl";
import { Modal } from "@/components/Modal";
import { ApiError } from "@/lib/api";
import { ErrorText, Field, PrimaryButton, TextInput } from "@/components/ui";
import { PasswordRuleHint } from "@/components/PasswordRuleHint";
import { postWithPassword } from "@/lib/passwordEnvelope";

// 임시 비밀번호로 로그인했을 때 띄우는 강제 변경 팝업 (FR-64, docs/design/06 §4-2).
// 로그인한 비밀번호가 유출 자료에 있을 때(breached, 시스템 설정 password_breach_login)도 같은 팝업 — 안내 문구만 다르다.
// 방금 로그인에 쓴 비밀번호를 받으면 현재 비밀번호 칸을 묻지 않는다. 다른 화면에서 넘어와 모르면 묻는다.
// 판정은 서버가 한다 — 바꾸기 전에는 다른 API 가 403 PASSWORD_CHANGE_REQUIRED 로 막는다.
export function ChangePasswordDialog({
  knownCurrent,
  breached = false,
  onDone,
  onLogout,
}: {
  knownCurrent: string | null;
  breached?: boolean;
  onDone: () => void;
  onLogout: () => void;
}) {
  const t = useTranslations("auth");
  const [current, setCurrent] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (password !== confirm) {
      setError(t("password.mismatch"));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await postWithPassword("/api/auth/password", "change", { current_password: knownCurrent ?? current, new_password: password }, {}, { redirectOnAuth: false });
      onDone();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("password.failed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    // 닫기(X · Esc) = 바꾸지 않고 로그아웃 — 바꾸기 전에는 다른 화면을 쓸 수 없다
    <Modal title={t("password.title")} onClose={onLogout}>
      <form onSubmit={submit} className="space-y-4">
        <div>
          <p className="text-sm text-slate-600">{t(breached ? "password.breachedLoggedIn" : "password.tempLoggedIn")}</p>
        </div>
        <ErrorText>{error}</ErrorText>
        {knownCurrent === null && (
          <Field label={t(breached ? "password.currentBreached" : "password.currentTemp")}>
            <TextInput type="password" value={current} onChange={(e) => setCurrent(e.target.value)} autoComplete="current-password" required autoFocus />
          </Field>
        )}
        <Field label={t("password.new")}>
          <TextInput
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="new-password"
            required
            autoFocus={knownCurrent !== null}
          />
          <PasswordRuleHint password={password} />
        </Field>
        <Field label={t("password.confirmNew")}>
          <TextInput type="password" value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="new-password" required />
        </Field>
        <PrimaryButton disabled={busy}>{t("password.submit")}</PrimaryButton>
        <button type="button" onClick={onLogout} className="block w-full text-center text-sm text-slate-600 hover:underline">
          {t("password.logoutInstead")}
        </button>
      </form>
    </Modal>
  );
}
