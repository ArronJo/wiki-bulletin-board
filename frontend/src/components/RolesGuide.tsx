"use client";

import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { api } from "@/lib/api";

// 도움말 — 역할과 권한 (관리자 전용, 2026-12-03 요청자 지시). 내용은 서버(backend/app/roles_guide_api.py)가
// owner 이상에게만 준다 — member 의 브라우저에는 오지 않는다. 이 화면은 받은 그대로 그린다
type Guide = {
  roles: { role: string; name: string; desc: string }[];
  matrix: { task: string; member: string; owner: string; primary_owner: string }[];
  notes: string[];
};

function Cell({ v }: { v: string }) {
  if (v === "O") return <span className="font-semibold text-green-700">O</span>;
  if (v === "X") return <span className="text-slate-400">X</span>;
  return <span className="text-slate-700">{v}</span>;
}

export function RolesGuide() {
  const t = useTranslations("shell.help.roles");
  const [g, setG] = useState<Guide | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    api<Guide>("/api/admin/roles-guide").then(setG).catch(() => setFailed(true));
  }, []);
  return (
    <section aria-labelledby="roles-title">
      <h2 id="roles-title" className="mt-15 flex items-center gap-2 text-xl font-bold text-slate-900">
        {t("title")}
        <span className="rounded bg-amber-100 px-1.5 py-0.5 text-xs font-medium text-amber-900">{t("adminOnly")}</span>
      </h2>
      {failed && <p className="mt-2 text-sm text-red-700">{t("loadFailed")}</p>}
      {g && (
        <>
          <table className="mt-3 w-full text-sm">
            <thead>
              <tr className="border-b border-slate-200 text-left text-xs text-slate-500">
                <th scope="col" className="py-1.5 pr-4 font-medium">{t("colRole")}</th>
                <th scope="col" className="py-1.5 font-medium">{t("colDesc")}</th>
              </tr>
            </thead>
            <tbody>
              {g.roles.map((r) => (
                <tr key={r.role} className="border-b border-slate-100 align-top">
                  <td className="whitespace-nowrap py-2 pr-4">
                    <span className="font-medium text-slate-900">{r.name}</span> <code className="text-xs text-slate-500">{r.role}</code>
                  </td>
                  <td className="py-2 text-slate-700">{r.desc}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="mt-5 overflow-x-auto">
            <table className="w-full min-w-[640px] text-sm">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-left text-xs text-slate-600">
                  <th scope="col" className="px-2 py-2 font-semibold">{t("colTask")}</th>
                  <th scope="col" className="px-2 py-2 font-semibold">member</th>
                  <th scope="col" className="px-2 py-2 font-semibold">owner</th>
                  <th scope="col" className="px-2 py-2 font-semibold">primary-owner</th>
                </tr>
              </thead>
              <tbody>
                {g.matrix.map((m) => (
                  <tr key={m.task} className="border-b border-slate-100 align-top">
                    <th scope="row" className="px-2 py-2 text-left font-medium text-slate-800">{m.task}</th>
                    <td className="px-2 py-2"><Cell v={m.member} /></td>
                    <td className="px-2 py-2"><Cell v={m.owner} /></td>
                    <td className="px-2 py-2"><Cell v={m.primary_owner} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <ul className="mt-3 list-disc space-y-0.5 pl-5 text-xs text-slate-500">
            {g.notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
