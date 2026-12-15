"use client";

import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { api } from "@/lib/api";
import { formatKst } from "@/lib/types";
import { Modal } from "@/components/Modal";

// 관리자가 내 임시 비밀번호를 발급한 뒤 내 계정으로 내 개인 스페이스가 열린 기록 (보안 점검 2차 F17).
// 임시 비밀번호를 받은 관리자가 나인 척 로그인해 열었을 수 있어 본인에게 알린다 (서버 auth_api.reset_views).
// '확인' 은 이 브라우저에만 남긴다 — 서버에 남기면 같은 계정으로 로그인한 다른 사람이 알림을 지울 수 있다
type Views = { reset_at: string | null; views: { at: string; ip: string | null; count: number }[] };

export function ResetViewsNotice({ userId }: { userId: number }) {
  const t = useTranslations("shell.resetViews");
  const [data, setData] = useState<Views | null>(null);
  const key = `wiki-reset-views-seen:${userId}`;
  useEffect(() => {
    let alive = true;
    api<Views>("/api/auth/reset-views", { redirectOnAuth: false })
      .then((v) => {
        const last = v.views.at(-1)?.at;
        if (alive && last && (localStorage.getItem(key) ?? "") < last) setData(v);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [key]);
  if (!data || !data.reset_at) return null;
  const close = () => {
    const last = data.views.at(-1)?.at;
    if (last) localStorage.setItem(key, last);
    setData(null);
  };
  return (
    <Modal title={t("title")} onClose={close}>
      <p className="text-sm text-slate-700">{t("body", { time: formatKst(data.reset_at) })}</p>
      <ul className="mt-3 max-h-60 space-y-1 overflow-auto rounded border border-slate-200 p-3 text-sm text-slate-700" style={{ overscrollBehavior: "contain" }}>
        {data.views.map((v) => (
          <li key={`${v.at}-${v.ip}`}>{t("item", { time: formatKst(v.at), ip: v.ip ?? "-", count: v.count })}</li>
        ))}
      </ul>
      <p className="mt-3 text-xs text-slate-500">{t("hint")}</p>
      <div className="mt-6 flex justify-end">
        <button type="button" onClick={close} className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800">
          {t("ok")}
        </button>
      </div>
    </Modal>
  );
}
