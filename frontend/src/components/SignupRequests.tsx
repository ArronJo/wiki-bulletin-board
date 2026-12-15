"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useTranslations } from "next-intl";
import { api, ApiError } from "@/lib/api";
import { formatKst } from "@/lib/types";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { Modal } from "@/components/Modal";
import { ErrorText } from "@/components/ui";

const REJECT_REASON_MAX = 500; // 서버 값(policy.SIGNUP_REJECT_REASON_MAX)의 안내용 사본. 판정은 서버가 한다

// 회원가입 요청 목록 (FR-87) — 사용자 관리 맨 위. 최고 관리자(primary-owner)에게만 보인다 (서버도 막는다).
// 승인하면 member 계정 + 임시 비밀번호(한 번만 보인다). 이메일 · 사유는 처리하면 서버에서 지운다.

type Req = {
  id: number;
  login_id: string;
  display_name: string;
  department: string;
  email: string | null;
  reason: string | null;
  requested_at: string;
  login_id_taken: boolean;
  same_login_id_requests: number;
};
export type Approved = { id: number; login_id: string; display_name: string; email: string | null; temp_password: string; temp_password_expires_at: string };

type Props = {
  /** 승인 — 임시 비밀번호 팝업을 띄우고 사용자 목록을 다시 읽는다 */
  onApproved: (a: Approved) => void;
  onNotice: (msg: string) => void;
};

export function SignupRequests({ onApproved, onNotice }: Props) {
  const t = useTranslations("admin");
  const [reqs, setReqs] = useState<Req[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pick, setPick] = useState<{ kind: "approve" | "reject"; req: Req } | null>(null);
  const [busy, setBusy] = useState(false);
  const [rejectReason, setRejectReason] = useState(""); // 거절 사유 — 필수 (2026-12-04 요청자 지시)

  const load = useCallback(async () => {
    try {
      setReqs((await api<{ requests: Req[] }>("/api/admin/signup-requests", { fresh: true })).requests);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("signup.loadFailed"));
    }
  }, [t]);
  useEffect(() => {
    api<{ requests: Req[] }>("/api/admin/signup-requests")
      .then((r) => setReqs(r.requests))
      .catch((e) => setError(e instanceof ApiError ? e.message : t("signup.loadFailed")));
  }, [t]);

  async function run() {
    if (!pick) return;
    setBusy(true);
    setError(null);
    const r = pick.req;
    try {
      if (pick.kind === "approve") {
        onApproved(await api<Approved>(`/api/admin/signup-requests/${r.id}/approve`, { method: "POST" }));
      } else {
        await api(`/api/admin/signup-requests/${r.id}/reject`, { method: "POST", body: { reason: rejectReason.trim() } });
        onNotice(t("signup.rejected", { name: r.display_name, loginId: r.login_id }));
        setRejectReason("");
      }
      window.dispatchEvent(new Event("wiki:signup-requests")); // 상단 '관리' 메뉴의 숫자를 다시 센다
      setPick(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("processFailed"));
      if (pick.kind === "approve") setPick(null); // 거절은 팝업 안에 오류를 보여 주고 사유를 고칠 수 있게 연 채로 둔다
    } finally {
      setBusy(false);
      await load();
    }
  }

  if (!reqs) return error ? <p role="alert" className="mt-6 rounded bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p> : null;
  return (
    <section aria-labelledby="signup-title" className="mt-6 rounded-lg border border-blue-200 bg-blue-50/40">
      <div className="flex items-center gap-2 border-b border-blue-100 px-4 py-3">
        <h2 id="signup-title" className="font-semibold text-slate-900">
          {t("signup.title")}
        </h2>
        <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${reqs.length ? "bg-blue-700 text-white" : "bg-slate-200 text-slate-600"}`}>{t("signup.count", { count: reqs.length })}</span>
        <span className="text-xs text-slate-500">{t("signup.hint")}</span>
      </div>
      {error && <p role="alert" className="mx-4 mt-3 rounded bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      {reqs.length === 0 ? (
        <p className="px-4 py-4 text-sm text-slate-500">{t("signup.empty")}</p>
      ) : (
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-slate-500">
              <th className="px-4 py-2 font-medium">{t("signup.col.requestedAt")}</th>
              <th className="py-2 pr-4 font-medium">{t("signup.col.loginId")}</th>
              <th className="py-2 pr-4 font-medium">{t("signup.col.name")}</th>
              <th className="py-2 pr-4 font-medium">{t("signup.col.department")}</th>
              <th className="py-2 pr-4 font-medium">{t("signup.col.email")}</th>
              <th className="py-2 pr-4 font-medium">{t("signup.col.reason")}</th>
              <th className="py-2 pr-4" />
            </tr>
          </thead>
          <tbody>
            {reqs.map((r) => (
              <tr key={r.id} className="border-t border-blue-100 align-top">
                <td className="whitespace-nowrap px-4 py-2 text-slate-600">{formatKst(r.requested_at)}</td>
                <td className="whitespace-nowrap py-2 pr-4 font-mono">
                  {r.login_id}
                  {r.login_id_taken && (
                    <span className="ml-2 rounded-full border border-red-300 bg-red-100 px-2 py-0.5 font-sans text-xs font-semibold text-red-800" title={t("signup.takenTitle")}>
                      {t("signup.taken")}
                    </span>
                  )}
                  {r.same_login_id_requests > 1 && (
                    <span className="ml-2 rounded-full border border-amber-300 bg-amber-100 px-2 py-0.5 font-sans text-xs font-semibold text-amber-800" title={t("signup.dupTitle")}>
                      {t("signup.dup", { count: r.same_login_id_requests })}
                    </span>
                  )}
                </td>
                <td className="whitespace-nowrap py-2 pr-4">{r.display_name}</td>
                <td className="py-2 pr-4">{r.department}</td>
                <td className="py-2 pr-4 break-all">{r.email}</td>
                <td className="max-w-xs py-2 pr-4 whitespace-pre-wrap text-slate-600">{r.reason || <span className="text-slate-400">—</span>}</td>
                <td className="whitespace-nowrap py-2 pr-4 text-right">
                  <button
                    type="button"
                    onClick={() => setPick({ kind: "approve", req: r })}
                    disabled={r.login_id_taken}
                    className="rounded bg-blue-700 px-3 py-1 text-white hover:bg-blue-800 disabled:opacity-40"
                  >
                    {t("signup.approve")}
                  </button>
                  <button type="button" onClick={() => setPick({ kind: "reject", req: r })} className="ml-1 rounded px-3 py-1 text-red-700 hover:bg-red-50">
                    {t("signup.reject")}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {pick?.kind === "approve" && (
        <ConfirmDialog title={t("signup.approveTitle")} confirmLabel={t("signup.approve")} busy={busy} onCancel={() => setPick(null)} onConfirm={run}>
          {t.rich("signup.approveBody", {
            name: pick.req.display_name,
            loginId: pick.req.login_id,
            department: pick.req.department,
            email: pick.req.email ?? "",
            b: (c) => <b>{c}</b>,
          })}
        </ConfirmDialog>
      )}
      {pick?.kind === "reject" && (
        <Modal title={t("signup.rejectTitle")} onClose={() => { setPick(null); setRejectReason(""); }}>
          <form
            onSubmit={(e: FormEvent) => {
              e.preventDefault();
              if (rejectReason.trim() && !busy) run();
            }}
            className="space-y-3"
          >
            <p className="text-sm text-slate-700">{t.rich("signup.rejectBody", { name: pick.req.display_name, loginId: pick.req.login_id, b: (c) => <b>{c}</b> })}</p>
            <ErrorText>{error}</ErrorText>
            <label className="block text-sm font-medium text-slate-800">
              {t("signup.rejectReason")}
              <textarea
                value={rejectReason}
                onChange={(e) => setRejectReason(e.target.value)}
                maxLength={REJECT_REASON_MAX}
                rows={3}
                required
                autoFocus
                placeholder={t("signup.rejectReasonPlaceholder")}
                className="mt-1 w-full rounded border border-slate-300 px-3 py-2 text-sm font-normal focus:border-blue-600 focus:outline-none"
              />
              <span className="mt-1 block text-right text-xs font-normal text-slate-400">{rejectReason.length} / {REJECT_REASON_MAX}</span>
            </label>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => { setPick(null); setRejectReason(""); }} className="rounded px-4 py-2 text-sm text-slate-700 hover:bg-slate-100">{t("signup.cancel")}</button>
              <button type="submit" disabled={busy || !rejectReason.trim()} className="rounded bg-red-700 px-4 py-2 text-sm font-semibold text-white hover:bg-red-800 disabled:opacity-50">
                {t("signup.reject")}
              </button>
            </div>
          </form>
        </Modal>
      )}
    </section>
  );
}
