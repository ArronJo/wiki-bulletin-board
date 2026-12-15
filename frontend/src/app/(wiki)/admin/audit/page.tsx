"use client";

import { useCallback, useEffect, useState } from "react";
import { useMessages, useTranslations } from "next-intl";
import { api, ApiError } from "@/lib/api";
import { formatKst } from "@/lib/types";
import { useShell } from "@/components/WikiShell";
import { ErrorText } from "@/components/ui";

// 감사 로그 — 관리자 전용, 읽기만 (FR-98 · 99, docs/design/06 §4-13). 판정은 서버가 한다.

type Row = {
  id: number;
  at: string;
  actor_login_id: string | null;
  action: string;
  /** 서버가 판정한 결과 (audit.py FAILURE_ACTIONS) */
  outcome: "success" | "failure";
  target_type: string | null;
  target_id: string | null;
  client_ip: string | null;
  user_agent: string | null;
  browser: string | null;
  browser_version: string | null;
  os: string | null;
  os_version: string | null;
  detail: Record<string, unknown> | null;
};
type ListResult = { items: Row[]; next_before_id: number | null; actions: string[] };
type Verify = { ok: boolean; broken_at: number | null; rows: number; anchor?: "ok" | "missing" | "mismatch" };
type Filters = { action: string; actor: string; outcome: string; from: string; to: string };

// 화면에 보일 이름 (messages/*/admin.json audit.actions). 모르는 것은 영문 그대로 보인다
type ActionLabels = Record<string, Record<string, string>>;
function actionLabel(labels: ActionLabels, action: string): string {
  const [group, name] = action.split(".", 2);
  const g = Object.hasOwn(labels, group) ? labels[group] : undefined;
  return g && name !== undefined && Object.hasOwn(g, name) ? g[name] : action;
}

// 이름과 버전을 따로 보인다. UA 가 없거나(요청 밖 기록 · 이 칸이 생기기 전 기록) 해석하지 못하면 —
function NameVersion({ name, version, ua }: { name: string | null; version: string | null; ua: string | null }) {
  if (!name) return <span className="text-slate-400" title={ua ?? undefined}>—</span>;
  return (
    <span title={ua ?? undefined}>
      <span className="text-slate-800">{name}</span>
      {version && <span className="block font-mono text-xs text-slate-500">{version}</span>}
    </span>
  );
}

const EMPTY: Filters = { action: "", actor: "", outcome: "", from: "", to: "" };

// 날짜 칸은 한국 날짜 — 그날 00:00(KST)부터 다음 날 00:00 전까지
function params(f: Filters, beforeId?: number): string {
  const p = new URLSearchParams();
  if (f.action) p.set("action", f.action);
  if (f.actor.trim()) p.set("actor", f.actor.trim());
  if (f.outcome) p.set("outcome", f.outcome);
  if (f.from) p.set("since", `${f.from}T00:00:00+09:00`);
  if (f.to) {
    const d = new Date(`${f.to}T00:00:00+09:00`);
    d.setUTCDate(d.getUTCDate() + 1);
    p.set("until", d.toISOString());
  }
  if (beforeId) p.set("before_id", String(beforeId));
  return p.toString();
}

export default function AuditPage() {
  const { me } = useShell();
  const t = useTranslations("admin");
  const tc = useTranslations("common");
  const labels: ActionLabels = useMessages().admin.audit.actions;
  const [filters, setFilters] = useState<Filters>(EMPTY);
  const [applied, setApplied] = useState<Filters>(EMPTY);
  const [rows, setRows] = useState<Row[]>([]);
  const [next, setNext] = useState<number | null>(null);
  const [actions, setActions] = useState<string[]>([]);
  const [verify, setVerify] = useState<Verify | null>(null);
  const [error, setError] = useState<string | null>(null);
  const isAdmin = me.role !== "member";
  const [busy, setBusy] = useState(isAdmin); // 처음 열 때 불러오는 중

  // 응답이 온 뒤에만 화면 상태를 바꾼다 (첫 불러오기는 effect 안에서 부른다)
  const fetchPage = useCallback(async (f: Filters, beforeId?: number) => {
    try {
      const r = await api<ListResult>(`/api/admin/audit?${params(f, beforeId)}`);
      setRows((prev) => (beforeId ? [...prev, ...r.items] : r.items));
      setNext(r.next_before_id);
      setActions(r.actions);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("loadFailed"));
    } finally {
      setBusy(false);
    }
  }, [t]);

  function load(f: Filters, beforeId?: number) {
    setBusy(true);
    fetchPage(f, beforeId);
  }

  function runVerify() {
    setVerify(null);
    api<Verify>("/api/admin/audit/verify").then(setVerify).catch(() => {});
  }

  useEffect(() => {
    if (!isAdmin) return;
    api<ListResult>(`/api/admin/audit?${params(EMPTY)}`)
      .then((r) => {
        setRows(r.items);
        setNext(r.next_before_id);
        setActions(r.actions);
      })
      .catch((e) => setError(e instanceof ApiError ? e.message : t("loadFailed")))
      .finally(() => setBusy(false));
    api<Verify>("/api/admin/audit/verify").then(setVerify).catch(() => {});
  }, [isAdmin, t]);

  if (!isAdmin) return <p className="p-8 text-slate-600">{t("audit.adminOnly")}</p>;

  return (
    <article className="mx-auto max-w-7xl px-8 py-6">
      <h1 className="text-3xl font-bold text-slate-900">{t("audit.title")}</h1>
      <p className="mt-2 text-sm text-slate-600">
        {t("audit.intro")}
      </p>

      <div className={`mt-4 flex items-center gap-3 rounded border px-4 py-2 text-sm ${verify === null ? "border-slate-200 bg-slate-50 text-slate-600" : verify.ok ? "border-emerald-200 bg-emerald-50 text-emerald-900" : "border-red-300 bg-red-100 text-red-900"}`}>
        <span className="flex-1">
          {verify === null
            ? t("audit.verifying")
            : verify.ok
              ? t("audit.verifyOk", { rows: verify.rows })
              : verify.broken_at === null
                ? t("audit.verifyTruncated") // 사슬은 이어지지만 닻이 가리키는 마지막 기록이 없다 — 끝부분이 잘렸다 (L3)
                : t("audit.verifyBroken", { id: String(verify.broken_at) })}
        </span>
        <button type="button" onClick={runVerify} className="rounded px-2 py-1 text-xs hover:bg-black/5">
          {t("audit.reverify")}
        </button>
      </div>

      <form
        className="mt-4 flex flex-wrap items-end gap-3 text-sm"
        onSubmit={(e) => {
          e.preventDefault();
          setApplied(filters);
          load(filters);
        }}
      >
        <label className="flex flex-col gap-1">
          <span className="text-xs text-slate-600">{t("audit.filter.action")}</span>
          <select value={filters.action} onChange={(e) => setFilters({ ...filters, action: e.target.value })} className="h-9 rounded border border-slate-300 bg-white px-2">
            <option value="">{t("audit.filter.all")}</option>
            {actions.map((a) => (
              <option key={a} value={a}>
                {actionLabel(labels, a)}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-xs text-slate-600">{t("audit.filter.outcome")}</span>
          <select value={filters.outcome} onChange={(e) => setFilters({ ...filters, outcome: e.target.value })} className="h-9 rounded border border-slate-300 bg-white px-2">
            <option value="">{t("audit.filter.all")}</option>
            <option value="success">{t("audit.outcome.success")}</option>
            <option value="failure">{t("audit.outcome.failure")}</option>
          </select>
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-xs text-slate-600">{t("audit.filter.actor")}</span>
          <input value={filters.actor} onChange={(e) => setFilters({ ...filters, actor: e.target.value })} className="h-9 w-36 rounded border border-slate-300 px-2" />
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-xs text-slate-600">{t("audit.filter.from")}</span>
          <input type="date" value={filters.from} onChange={(e) => setFilters({ ...filters, from: e.target.value })} className="h-9 rounded border border-slate-300 px-2" />
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-xs text-slate-600">{t("audit.filter.to")}</span>
          <input type="date" value={filters.to} onChange={(e) => setFilters({ ...filters, to: e.target.value })} className="h-9 rounded border border-slate-300 px-2" />
        </label>
        <button type="submit" disabled={busy} className="h-9 rounded bg-blue-700 px-4 font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
          {t("audit.filter.search")}
        </button>
        <button
          type="button"
          // 조건 칸만 비운다. 다시 조회하지 않는다 — 조회할 때마다 열람 기록이 감사 로그에 쌓인다 (2026-11-20 요청자 지시)
          onClick={() => setFilters(EMPTY)}
          className="h-9 rounded px-3 text-slate-700 hover:bg-slate-100"
        >
          {t("audit.filter.reset")}
        </button>
      </form>

      <div className="mt-3">
        <ErrorText>{error}</ErrorText>
      </div>
      <table className="mt-3 w-full text-sm">
        <thead>
          <tr className="border-b border-slate-200 text-left text-xs text-slate-500">
            <th className="w-16 py-2 pr-2 font-medium">{t("audit.col.id")}</th>
            <th className="w-36 py-2 pr-2 font-medium">{t("audit.col.at")}</th>
            <th className="w-28 py-2 pr-2 font-medium">{t("audit.col.actor")}</th>
            <th className="w-14 py-2 pr-2 font-medium">{t("audit.col.outcome")}</th>
            <th className="py-2 pr-2 font-medium">{t("audit.col.action")}</th>
            <th className="w-32 py-2 pr-2 font-medium">{t("audit.col.target")}</th>
            <th className="w-28 py-2 pr-2 font-medium">{t("audit.col.ip")}</th>
            <th className="w-32 py-2 pr-2 font-medium">{t("audit.col.browser")}</th>
            <th className="w-32 py-2 font-medium">{t("audit.col.os")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id} className={`border-b border-slate-100 align-top ${r.outcome === "failure" ? "bg-red-50" : ""}`}>
              <td className="py-2 pr-2 font-mono text-xs text-slate-500">{r.id}</td>
              <td className="py-2 pr-2 text-slate-700">{formatKst(r.at)}</td>
              <td className="py-2 pr-2 text-slate-800">{r.actor_login_id ?? <span className="text-slate-400">—</span>}</td>
              <td className="py-2 pr-2">
                {r.outcome === "failure" ? (
                  <span className="inline-block rounded-full bg-red-100 px-2 py-0.5 text-xs font-semibold text-red-800 ring-1 ring-red-200">{t("audit.outcome.failure")}</span>
                ) : (
                  <span className="inline-block rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-medium text-emerald-800 ring-1 ring-emerald-200">{t("audit.outcome.success")}</span>
                )}
              </td>
              <td className="py-2 pr-2">
                <span className={r.outcome === "failure" ? "font-semibold text-red-800" : "text-slate-800"}>{actionLabel(labels, r.action)}</span>
                <span className="ml-1 font-mono text-xs text-slate-400">{r.action}</span>
                {(r.detail || r.user_agent) && (
                  <details className="mt-1">
                    <summary className="cursor-pointer text-xs text-blue-700">{t("audit.detail")}</summary>
                    {r.detail && (
                      <pre className="mt-1 max-h-48 overflow-auto overscroll-contain whitespace-pre-wrap rounded bg-slate-50 p-2 text-xs text-slate-700">
                        {JSON.stringify(r.detail, null, 2)}
                      </pre>
                    )}
                    {r.user_agent && <p className="mt-1 break-all rounded bg-slate-50 p-2 font-mono text-xs text-slate-600">User-Agent: {r.user_agent}</p>}
                  </details>
                )}
              </td>
              <td className="py-2 pr-2 text-xs text-slate-600">{r.target_type ? `${r.target_type} ${r.target_id ?? ""}` : "—"}</td>
              <td className="py-2 pr-2 font-mono text-xs text-slate-600">{r.client_ip ?? "—"}</td>
              <td className="py-2 pr-2 text-xs">
                <NameVersion name={r.browser} version={r.browser_version} ua={r.user_agent} />
              </td>
              <td className="py-2 text-xs">
                <NameVersion name={r.os} version={r.os_version} ua={r.user_agent} />
              </td>
            </tr>
          ))}
          {!busy && rows.length === 0 && (
            <tr>
              <td colSpan={9} className="py-6 text-center text-slate-500">
                {t("audit.empty")}
              </td>
            </tr>
          )}
        </tbody>
      </table>
      {next && (
        <div className="mt-4 text-center">
          <button type="button" onClick={() => load(applied, next)} disabled={busy} className="rounded border border-slate-300 px-4 py-2 text-sm text-slate-700 hover:bg-slate-100 disabled:opacity-50">
            {busy ? tc("loading") : t("audit.more")}
          </button>
        </div>
      )}
    </article>
  );
}
