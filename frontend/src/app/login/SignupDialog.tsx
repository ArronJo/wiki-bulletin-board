"use client";

import { useState, type FormEvent } from "react";
import { useTranslations } from "next-intl";
import { Modal } from "@/components/Modal";
import { ApiError } from "@/lib/api";
import { postWithPassword } from "@/lib/passwordEnvelope";
import { ErrorText, Field, PrimaryButton, TextInput } from "@/components/ui";

// 회원가입 요청 팝업 (FR-87) — 로그인 화면에서 연다. 최고 관리자가 승인하면 사내 이메일로 연락해 본인 확인 뒤 임시 비밀번호를 전한다.
// 비밀번호는 여기서 받지 않는다. 길이 상한은 화면 표시용 — 판정은 서버(policy.py SIGNUP_*)가 한다
const REASON_MAX = 500;

export function SignupDialog({ onClose }: { onClose: () => void }) {
  const t = useTranslations("auth");
  const tc = useTranslations("common");
  const [loginId, setLoginId] = useState("");
  const [name, setName] = useState("");
  const [department, setDepartment] = useState("");
  const [email, setEmail] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      // 개인정보를 평문으로 보내지 않는다 — 비밀번호와 같은 봉투(ML-KEM-1024)에 넣는다 (2026-12-16)
      await postWithPassword("/api/signup", "signup", { login_id: loginId, display_name: name, department, email, reason }, {},
        { redirectOnAuth: false });
      setDone(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("signup.failed"));
    } finally {
      setBusy(false);
    }
  }

  if (done) {
    return (
      <Modal title={t("signup.title")} onClose={onClose}>
        <div className="space-y-4">
          <p role="status" className="rounded bg-blue-50 px-3 py-3 text-sm text-blue-900">
            {t.rich("signup.received", { email, b: (c) => <b>{c}</b> })}
          </p>
          <ul className="list-disc space-y-1 pl-5 text-sm text-slate-600">
            <li>{t("signup.tempWithin24h")}</li>
            <li>{t("signup.changeAtFirstLogin")}</li>
          </ul>
          <button type="button" onClick={onClose} className="w-full rounded border border-slate-300 py-2 text-sm text-slate-700 hover:bg-slate-50">
            {tc("close")}
          </button>
        </div>
      </Modal>
    );
  }

  return (
    <Modal title={t("signup.title")} onClose={onClose}>
      <form onSubmit={submit} className="space-y-4">
        <p className="text-sm text-slate-600">
          {t("signup.intro")}
        </p>
        <ErrorText>{error}</ErrorText>
        <Field label={t("loginId")}>
          <TextInput value={loginId} onChange={(e) => setLoginId(e.target.value)} autoComplete="username" maxLength={32} required autoFocus />
          <p className="mt-1 text-xs text-slate-500">{t("signup.loginIdRule")}</p>
        </Field>
        <Field label={t("name")}>
          <TextInput value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" maxLength={50} required />
        </Field>
        <Field label={t("signup.department")}>
          <TextInput value={department} onChange={(e) => setDepartment(e.target.value)} maxLength={50} placeholder={t("signup.departmentPlaceholder")} required />
        </Field>
        <Field label={t("signup.email")}>
          <TextInput type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" maxLength={254} required />
        </Field>
        <Field label={t("signup.reason")}>
          <textarea
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            maxLength={REASON_MAX}
            rows={3}
            required // 요청 사유는 필수 (2026-12-04 요청자 지시) — 판정은 서버가 한다 (signup_api INVALID_REASON)
            placeholder={t("signup.reasonPlaceholder")}
            className="w-full rounded border border-slate-300 px-3 py-2 text-sm focus:border-blue-600 focus:outline-none"
          />
          <p className="mt-1 text-right text-xs text-slate-400">
            {reason.length} / {REASON_MAX}
          </p>
        </Field>
        <p className="text-xs text-slate-500">{t("signup.erasedNotice")}</p>
        <PrimaryButton disabled={busy}>{t("signup.submit")}</PrimaryButton>
      </form>
    </Modal>
  );
}
