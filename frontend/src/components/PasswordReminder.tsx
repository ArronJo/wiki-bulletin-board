"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { api } from "@/lib/api";
import { Modal } from "@/components/Modal";

// 비밀번호 변경 주기 안내 (2026-12-02 요청자 지시 — 회사 내부 지침 3개월). 바꾼 지 정해진 날수가 지났는지는 서버가
// /api/auth/me 의 password_change_due 로 알려 준다. 막지 않고 안내만 한다.
// '다음에 변경하기' 는 이번 로그인(세션) 동안만 — 서버에 남기므로 다른 탭 · 새로고침에도 다시 뜨지 않고, 다음 로그인에 다시 뜬다
export function PasswordReminder({ days, remindDays, onChange }: { days: number; remindDays: number; onChange: () => void }) {
  const t = useTranslations("shell.passwordReminder");
  const [open, setOpen] = useState(true);
  if (!open) return null;
  const later = () => {
    setOpen(false);
    api("/api/auth/password-reminder/later", { method: "POST" }).catch(() => {});
  };
  return (
    <Modal title={t("title")} onClose={later}>
      <p className="text-sm text-slate-700">{t("body", { days, remind: remindDays })}</p>
      <div className="mt-6 flex justify-end gap-2">
        <button type="button" onClick={later} className="rounded px-4 py-2 text-sm text-slate-700 hover:bg-slate-100">
          {t("later")}
        </button>
        <button type="button" onClick={() => (setOpen(false), onChange())} className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800">
          {t("change")}
        </button>
      </div>
    </Modal>
  );
}
