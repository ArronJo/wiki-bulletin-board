"use client";

import { useState, type FormEvent } from "react";
import { useLocale, useTranslations } from "next-intl";
import { LanguageButton, saveLocale } from "@/components/LanguageDialog";
import { Modal } from "@/components/Modal";
import { api, ApiError, type Me } from "@/lib/api";
import { ErrorText, Field, PrimaryButton, TextInput } from "@/components/ui";
import { PasswordRuleHint } from "@/components/PasswordRuleHint";
import { postWithPassword } from "@/lib/passwordEnvelope";

// 최초 설정 팝업 (docs/design/06. 화면 정의.md §4-1, FR-71~77)
function toLocal(iso: string | null, locale: string): string {
  if (!iso) return "";
  return new Date(iso).toLocaleString(locale === "en" ? "en-US" : "ko-KR", { hour12: false });
}

export function SetupDialog({
  initialExpiresAt,
  onDone,
  onClose,
}: {
  initialExpiresAt: string | null;
  onDone: (me: Me) => void;
  onClose: () => void;
}) {
  const t = useTranslations("auth");
  const locale = useLocale();
  const [expiresAt, setExpiresAt] = useState(initialExpiresAt);
  const [token, setToken] = useState("");
  const [loginId, setLoginId] = useState("");
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  // 화면이 정한 오류는 열쇠로 둔다 — 팝업이 떠 있는 동안 언어를 바꿔도 새 언어로 보이게. 서버 오류는 받은 글자 그대로
  type Err = { text: string } | { key: "setup.noToken" | "setup.issueFailed" | "setup.mismatch" | "setup.failed" } | null;
  const [err, setErr] = useState<Err>(initialExpiresAt ? null : { key: "setup.noToken" });
  const error = err === null ? null : "text" in err ? err.text : t(err.key);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function issue() {
    setErr(null);
    try {
      const r = await api<{ token_expires_at: string }>("/api/setup/token", { method: "POST", redirectOnAuth: false });
      setExpiresAt(r.token_expires_at);
      setNotice(t("setup.enterToken"));
    } catch (e) {
      setErr(e instanceof ApiError ? { text: e.message } : { key: "setup.issueFailed" });
    }
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (password !== confirm) {
      setErr({ key: "setup.mismatch" });
      return;
    }
    setBusy(true);
    setErr(null);
    setNotice(null);
    try {
      const me = await postWithPassword<Me>("/api/setup", "setup", { password }, { token, login_id: loginId, display_name: name }, { redirectOnAuth: false });
      // 고른 언어를 방금 만든 최고 관리자 계정에도 남긴다 — 다른 기기에서 로그인해도 같은 언어
      await saveLocale(locale).catch(() => {});
      onDone({ ...me, locale });
    } catch (e) {
      setErr(e instanceof ApiError ? { text: e.message } : { key: "setup.failed" });
      if (e instanceof ApiError && e.code === "SETUP_TOKEN_EXPIRED") setExpiresAt(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title={t("setup.title")} onClose={onClose}>
      <form onSubmit={submit} className="space-y-4">
        <div className="flex items-center justify-between rounded-md bg-slate-50 px-3 py-2">
          <span className="text-sm text-slate-700">{t("setup.language")}</span>
          <LanguageButton />
        </div>
        <div>
          <p className="text-sm text-slate-600">
            {t("setup.intro")}
          </p>
          {expiresAt && <p className="mt-1 text-xs text-slate-500">{t("setup.expires", { at: toLocal(expiresAt, locale) })}</p>}
        </div>
        <ErrorText>{error}</ErrorText>
        {notice && <p className="rounded bg-blue-50 px-3 py-2 text-sm text-blue-800">{notice}</p>}

        <div className="flex items-end gap-2">
          <div className="flex-1">
            <Field label={t("setup.token")}>
              <TextInput value={token} onChange={(e) => setToken(e.target.value)} placeholder="XXXX-XXXX-XXXX" autoComplete="off" className="font-mono uppercase" required />
            </Field>
          </div>
          <button type="button" onClick={issue} className="h-[38px] shrink-0 rounded border border-slate-300 px-3 text-sm text-slate-700 hover:bg-slate-50">
            {t("setup.issue")}
          </button>
        </div>
        <Field label={t("loginId")}>
          <TextInput value={loginId} onChange={(e) => setLoginId(e.target.value)} autoComplete="username" required />
        </Field>
        <Field label={t("name")}>
          <TextInput value={name} onChange={(e) => setName(e.target.value)} required />
        </Field>
        <Field label={t("passwordField")}>
          <TextInput type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" required />
          <PasswordRuleHint password={password} />
        </Field>
        <Field label={t("passwordConfirm")}>
          <TextInput type="password" value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="new-password" required />
        </Field>
        <PrimaryButton disabled={busy}>{t("setup.submit")}</PrimaryButton>
      </form>
    </Modal>
  );
}
