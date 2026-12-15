"use client";

import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { api, type PasswordPolicy } from "@/lib/api";

// 비밀번호 규칙 안내 (안내용 — 판정은 서버, FR-63). 규칙 값은 서버에서 받아 온다.
const KINDS = ["LOWER", "UPPER", "DIGIT", "SPECIAL"] as const;

const TEST: Record<string, (pw: string) => boolean> = {
  LOWER: (pw) => /[a-z]/.test(pw),
  UPPER: (pw) => /[A-Z]/.test(pw),
  DIGIT: (pw) => /[0-9]/.test(pw),
  SPECIAL: (pw) => /[!-/:-@[-`{-~]/.test(pw),
};

export function PasswordRuleHint({ password }: { password: string }) {
  const t = useTranslations("auth");
  const [policy, setPolicy] = useState<PasswordPolicy | null>(null);
  useEffect(() => {
    api<PasswordPolicy>("/api/auth/password-policy", { redirectOnAuth: false }).then(setPolicy).catch(() => {});
  }, []);
  if (!policy) return null;

  const len = [...password].length;
  const items = [
    { ok: len >= policy.min_length && len <= policy.max_length, text: t("rule.length", { min: policy.min_length, max: policy.max_length }) },
    ...policy.requires.map((k) => ({ ok: TEST[k]?.(password) ?? false, text: (KINDS as readonly string[]).includes(k) ? t(`rule.kind.${k as (typeof KINDS)[number]}`) : k })),
    { ok: password.length > 0 && !/\s/.test(password), text: t("rule.noSpace") },
  ];
  return (
    <ul className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-xs" aria-label={t("rule.label")}>
      {items.map((i) => (
        <li key={i.text} className={i.ok ? "text-emerald-700" : "text-slate-500"}>
          {i.ok ? "✓" : "·"} {i.text}
        </li>
      ))}
    </ul>
  );
}
