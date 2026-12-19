"use client";

import { WikiLink } from "@/components/WikiLink";
import { Modal } from "@/components/Modal";
import { useCallback, useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import { useTranslations } from "next-intl";
import { api, ApiError } from "@/lib/api";
import { csvCell } from "@/lib/csv";
import { formatKst } from "@/lib/types";
import { useShell } from "@/components/WikiShell";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { ErrorText, PasswordField, TextInput } from "@/components/ui";
import { postWithPassword } from "@/lib/passwordEnvelope";
import { SignupRequests } from "@/components/SignupRequests";

// 관리 — 사용자 (FR-81~86, docs/design/06 §4-8)

type User = {
  id: number;
  login_id: string;
  display_name: string;
  role: "primary-owner" | "owner" | "member";
  /** dormant: 장기 미사용으로 자동 잠김 (FR-86-2) */
  status: "active" | "locked" | "dormant" | "temp_password" | "deleted";
  created_at: string;
  page_count: number;
  can_manage: boolean;
  temp_password_expires_at: string | null;
  /** 마지막 로그인 (없으면 null — 한 번도 로그인하지 않았다) */
  last_login_at: string | null;
  /** 장기 미사용 — 서버가 판정한다 (마지막 로그인, 없으면 만든 날에서 30일. FR-86-1) */
  inactive: boolean;
  /** 비밀번호 연속 오류 횟수 — 잠김 까닭 배지에 쓴다 */
  failed_login_count: number;
};

const DAY_MS = 24 * 60 * 60 * 1000;
/** 화면 표시용 'N일 전' — 판정(inactive)은 서버 값을 쓴다 */
function daysAgo(iso: string): number {
  return Math.max(0, Math.floor((Date.now() - Date.parse(iso)) / DAY_MS));
}

// 열쇠: messages/*/admin.json users.status. dormant 도 '잠김' — 옆에 빨간 배지 '장기 미사용 · 자동 잠금' 을 붙인다
const STATUS = {
  active: "active",
  locked: "locked",
  dormant: "dormant",
  temp_password: "tempPassword",
  deleted: "deleted",
} as const satisfies Record<User["status"], string>;

type Action = { kind: "reset" | "unlock" | "delete"; user: User } | null;

// 열 정렬 — 처음에는 상태 내림차순. 머리글을 누르면 오름차순 → 내림차순 → 정렬 없음(서버 순서). 화면 안에서만 정렬한다
type SortKey = "login_id" | "display_name" | "role" | "status" | "page_count" | "created_at" | "last_login_at";
type Sort = { key: SortKey; dir: "asc" | "desc" } | null;
// label: messages/*/admin.json users.col 의 열쇠
const COLUMNS = [
  { key: "login_id", label: "loginId" },
  { key: "display_name", label: "displayName" },
  { key: "role", label: "role" },
  { key: "status", label: "status" },
  { key: "page_count", label: "pageCount" },
  { key: "created_at", label: "createdAt" },
  { key: "last_login_at", label: "lastLoginAt" },
] as const satisfies readonly { key: SortKey; label: string }[];
const ROLE_RANK: Record<User["role"], number> = { "primary-owner": 0, owner: 1, member: 2 };

/** 상태 정렬 순서 — 정상 → 장기 미사용 → 임시 비밀번호 → 만료 → 잠김(비밀번호 오류) → 잠김(장기 미사용) → 삭제됨 */
function statusRank(u: User): number {
  if (u.status === "deleted") return 6;
  if (u.status === "dormant") return 5;
  if (u.status === "locked") return 4;
  if (tempExpired(u)) return 3;
  if (u.status === "temp_password") return 2;
  return u.inactive ? 1 : 0;
}

function compare(a: User, b: User, key: SortKey): number {
  switch (key) {
    case "login_id":
    case "display_name":
      return a[key].localeCompare(b[key], "ko");
    case "role":
      return ROLE_RANK[a.role] - ROLE_RANK[b.role];
    case "status":
      return statusRank(a) - statusRank(b);
    case "page_count":
      return a.page_count - b.page_count;
    case "created_at":
      return Date.parse(a.created_at) - Date.parse(b.created_at);
    case "last_login_at": // 기록 없음은 가장 오래된 것으로 본다
      return (a.last_login_at ? Date.parse(a.last_login_at) : -Infinity) - (b.last_login_at ? Date.parse(b.last_login_at) : -Infinity) || 0;
  }
}

// 서버가 한 번만 돌려주는 임시 비밀번호 (FR-64). 이 창을 닫으면 다시 볼 수 없다
type Issued = { name: string; loginId: string; password: string; expiresAt: string; kind: "create" | "reset" | "signup"; email?: string | null };
type IssuedResponse = { temp_password: string; temp_password_expires_at: string };

function tempExpired(u: User): boolean {
  return u.status === "temp_password" && (!u.temp_password_expires_at || Date.parse(u.temp_password_expires_at) <= Date.now());
}

export default function Users() {
  const { me, reloadTree } = useShell();
  const isAdmin = me.role !== "member"; // 관리자 = owner 이상 (WikiShell 과 같다)
  const t = useTranslations("admin");
  const tc = useTranslations("common");
  const [list, setList] = useState<User[] | null>(null);
  const [showDeleted, setShowDeleted] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [action, setAction] = useState<Action>(null);
  const [posts, setPosts] = useState<"keep" | "delete">("keep");
  const [busy, setBusy] = useState(false);
  const [issued, setIssued] = useState<Issued | null>(null);
  const [resetAll, setResetAll] = useState<"confirm" | BulkIssued | null>(null);
  const [sort, setSort] = useState<Sort>({ key: "status", dir: "desc" }); // 기본: 문제 있는 계정(잠김 · 장기 미사용)이 위로
  const rows = useMemo(() => {
    if (!list || !sort) return list;
    const sign = sort.dir === "asc" ? 1 : -1;
    // 같은 값이면 서버 순서를 지킨다 (Array.sort 는 안정 정렬)
    return [...list].sort((a, b) => sign * compare(a, b, sort.key));
  }, [list, sort]);
  const toggleSort = (key: SortKey) =>
    setSort((cur) => (cur?.key !== key ? { key, dir: "asc" } : cur.dir === "asc" ? { key, dir: "desc" } : null));

  const load = useCallback(async (withDeleted: boolean) => {
    try {
      setList(await api<User[]>(`/api/admin/users?include_deleted=${withDeleted}`));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("loadFailed"));
    }
  }, [t]);

  useEffect(() => {
    api<User[]>(`/api/admin/users?include_deleted=${showDeleted}`)
      .then(setList)
      .catch((e) => setError(e instanceof ApiError ? e.message : t("loadFailed")));
  }, [showDeleted, t]);

  async function run() {
    if (!action) return;
    setBusy(true);
    setError(null);
    const u = action.user;
    try {
      if (action.kind === "reset") {
        const r = await api<IssuedResponse>(`/api/admin/users/${u.id}/reset-password`, { method: "POST" });
        setIssued({ name: u.display_name, loginId: u.login_id, password: r.temp_password, expiresAt: r.temp_password_expires_at, kind: "reset" });
      } else if (action.kind === "unlock") {
        // 로그인 연속 실패로 잠긴 계정은 임시 비밀번호가 함께 온다 (보안 점검 F5) — 초기화와 같은 창으로 한 번 보여 준다
        const r = await api<{ ok: boolean } & Partial<IssuedResponse>>(`/api/admin/users/${u.id}/unlock`, { method: "POST" });
        if (r.temp_password && r.temp_password_expires_at) {
          setIssued({ name: u.display_name, loginId: u.login_id, password: r.temp_password, expiresAt: r.temp_password_expires_at, kind: "reset" });
        } else {
          setNotice(t("users.unlocked", { name: u.display_name }));
        }
      } else {
        await api(`/api/admin/users/${u.id}?posts=${posts}`, { method: "DELETE" });
        setNotice(t("users.deleted", { name: u.display_name }));
        await reloadTree();
      }
      await load(showDeleted);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("processFailed"));
    } finally {
      setBusy(false);
      setAction(null);
    }
  }

  return (
    <div className="mx-auto max-w-7xl px-10 py-6">
      <div className="flex items-center gap-3">
        <h1 className="flex-1 text-2xl font-bold text-slate-900">{t("users.title")}</h1>
        {/* 관리자가 아니면 '관리자만 쓸 수 있습니다' 만 — 주소를 직접 친 member 에게 쓸 수 없는 버튼을 보이지 않는다 (2026-12-19 확인) */}
        {isAdmin && (
          <label className="flex items-center gap-2 text-sm text-slate-700">
            <input type="checkbox" checked={showDeleted} onChange={(e) => setShowDeleted(e.target.checked)} />
            {t("users.showDeleted")}
          </label>
        )}
        {me.role === "primary-owner" && (
          <button type="button" onClick={() => setResetAll("confirm")} className="rounded border border-red-300 px-4 py-1.5 text-sm font-semibold text-red-700 hover:bg-red-50">
            {t("users.resetAll.button")}
          </button>
        )}
        {isAdmin && (
          <button type="button" onClick={() => setCreating(true)} className="rounded bg-blue-700 px-4 py-1.5 text-sm font-semibold text-white hover:bg-blue-800">
            {t("users.create")}
          </button>
        )}
      </div>
      {list && list.some((u) => u.inactive) && (
        <p className="mt-3 flex items-center gap-2 text-sm text-slate-600">
          <span className="rounded-full border border-amber-300 bg-amber-100 px-2 py-0.5 text-xs font-semibold text-amber-800">{t("users.inactiveBadge")}</span>
          {t("users.inactiveSummary", { count: list.filter((u) => u.inactive).length })}
        </p>
      )}
      {error && <p role="alert" className="mt-3 rounded bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      {notice && <p role="status" className="mt-3 rounded bg-blue-50 px-3 py-2 text-sm text-blue-900">{notice}</p>}
      {me.role === "primary-owner" && (
        <SignupRequests
          onApproved={(a) => {
            setIssued({ name: a.display_name, loginId: a.login_id, password: a.temp_password, expiresAt: a.temp_password_expires_at, kind: "signup", email: a.email });
            void load(showDeleted);
          }}
          onNotice={setNotice}
        />
      )}
      {!list && !error && <p className="mt-6 text-slate-400">{tc("loading")}</p>}
      {list && (
        <table className="mt-6 w-full text-sm">
          <thead>
            <tr className="border-b border-slate-200 text-left text-slate-500">
              {COLUMNS.map((c) => {
                const dir = sort?.key === c.key ? sort.dir : null;
                const Icon = dir === "asc" ? ArrowUp : dir === "desc" ? ArrowDown : ArrowUpDown;
                return (
                  <th
                    key={c.key}
                    aria-sort={dir === "asc" ? "ascending" : dir === "desc" ? "descending" : "none"}
                    className="py-2 pr-4 font-medium"
                  >
                    <button
                      type="button"
                      onClick={() => toggleSort(c.key)}
                      title={t("users.sortBy", { label: t(`users.col.${c.label}`) })}
                      className={`-mx-1 inline-flex items-center gap-1 whitespace-nowrap rounded px-1 py-0.5 hover:bg-slate-100 hover:text-slate-800 ${dir ? "text-slate-900" : ""}`}
                    >
                      {t(`users.col.${c.label}`)}
                      <Icon size={13} strokeWidth={2.25} aria-hidden className={dir ? "text-blue-700" : "text-slate-300"} />
                    </button>
                  </th>
                );
              })}
              <th className="py-2" />
            </tr>
          </thead>
          <tbody>
            {(rows ?? []).map((u) => (
              <tr
                key={u.id}
                className={`border-b border-slate-100 ${u.status === "deleted" ? "text-slate-400" : u.inactive ? "bg-amber-50 text-amber-950" : ""}`}
              >
                <td className="py-2 pr-4 font-mono whitespace-nowrap">{u.login_id}</td>
                <td className="py-2 pr-4">{u.display_name}</td>
                <td className="py-2 pr-4 whitespace-nowrap">{u.role}</td>
                <td className="py-2 pr-4 whitespace-nowrap">
                  {tempExpired(u) ? (
                    <span className="font-semibold text-red-700" title={t("users.tempExpiredTitle")}>{t("users.tempExpired")}</span>
                  ) : (
                    <span
                      className={u.status === "locked" || u.status === "dormant" ? "font-semibold text-red-700" : ""}
                      title={u.temp_password_expires_at ? t("users.until", { time: formatKst(u.temp_password_expires_at) }) : undefined}
                    >
                      {t(`users.status.${STATUS[u.status]}`)}
                    </span>
                  )}
                  {u.status === "dormant" ? (
                    <span
                      className="ml-2 whitespace-nowrap rounded-full border border-red-300 bg-red-100 px-2 py-0.5 text-xs font-semibold text-red-800"
                      title={t("users.dormantTitle")}
                    >
                      {t("users.dormantBadge")}
                    </span>
                  ) : u.status === "locked" && u.failed_login_count > 0 ? (
                    <span
                      className="ml-2 whitespace-nowrap rounded-full border border-red-300 bg-red-100 px-2 py-0.5 text-xs font-semibold text-red-800"
                      title={t("users.failedTitle")}
                    >
                      {t("users.failedBadge", { count: u.failed_login_count })}
                    </span>
                  ) : u.inactive && (
                    <span
                      className="ml-2 whitespace-nowrap rounded-full border border-amber-300 bg-amber-100 px-2 py-0.5 text-xs font-semibold text-amber-800"
                      title={t("users.inactiveTitle")}
                    >
                      {t("users.inactiveBadge")}
                    </span>
                  )}
                </td>
                <td className="py-2 pr-4 whitespace-nowrap">
                  <WikiLink href={`/admin/users/${u.id}/pages`} className="text-blue-700 hover:underline">
                    {t("users.pageCount", { count: u.page_count })}
                  </WikiLink>
                </td>
                <td className="py-2 pr-4 whitespace-nowrap">{formatKst(u.created_at)}</td>
                <td className="py-2 pr-4 whitespace-nowrap">
                  {u.last_login_at ? formatKst(u.last_login_at) : <span className={u.inactive ? "" : "text-slate-400"}>{t("users.noLogin")}</span>}
                  {u.inactive && (
                    <span className="block text-xs font-semibold text-amber-700">
                      {u.last_login_at ? t("users.daysAgo", { days: daysAgo(u.last_login_at) }) : t("users.daysSinceCreated", { days: daysAgo(u.created_at) })}
                    </span>
                  )}
                </td>
                <td className="py-2 text-right whitespace-nowrap">
                  {u.can_manage && (
                    <span className="flex justify-end gap-1">
                      {(u.status === "locked" || u.status === "dormant") && (
                        <button type="button" onClick={() => setAction({ kind: "unlock", user: u })} className="rounded px-2 py-1 hover:bg-slate-100">{t("users.unlock")}</button>
                      )}
                      <button type="button" onClick={() => setAction({ kind: "reset", user: u })} className="rounded px-2 py-1 hover:bg-slate-100">{t("users.resetPassword")}</button>
                      <button
                        type="button"
                        onClick={() => {
                          setPosts("keep");
                          setAction({ kind: "delete", user: u });
                        }}
                        className="rounded px-2 py-1 text-red-700 hover:bg-red-50"
                      >
                        {tc("delete")}
                      </button>
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {creating && (
        <CreateUserDialog
          canCreateOwner={me.role === "primary-owner"}
          onCancel={() => setCreating(false)}
          onCreated={async (got) => {
            setCreating(false);
            setIssued(got);
            await load(showDeleted);
          }}
        />
      )}

      {issued && <TempPasswordDialog issued={issued} onClose={() => setIssued(null)} />}
      {resetAll === "confirm" && (
        <ResetAllDialog
          count={(list ?? []).filter((u) => u.status !== "deleted" && u.id !== me.id).length}
          onCancel={() => setResetAll(null)}
          onDone={(r) => {
            setResetAll(r);
            void load(showDeleted);
          }}
        />
      )}
      {resetAll && resetAll !== "confirm" && <BulkPasswordDialog issued={resetAll} onClose={() => setResetAll(null)} />}

      {action?.kind === "reset" && (
        <ConfirmDialog title={t("users.resetConfirm.title")} confirmLabel={t("users.resetConfirm.label")} busy={busy} onCancel={() => setAction(null)} onConfirm={run}>
          {t("users.resetConfirm.body", { name: action.user.display_name })}
        </ConfirmDialog>
      )}
      {action?.kind === "unlock" && (
        <ConfirmDialog title={t("users.unlockConfirm.title")} confirmLabel={t("users.unlockConfirm.label")} busy={busy} onCancel={() => setAction(null)} onConfirm={run}>
          {action.user.status === "dormant"
            ? t("users.unlockConfirm.bodyDormant", { name: action.user.display_name })
            : t("users.unlockConfirm.bodyLocked", { name: action.user.display_name })}
        </ConfirmDialog>
      )}
      {action?.kind === "delete" && (
        <ConfirmDialog title={t("users.deleteConfirm.title", { name: action.user.display_name })} confirmLabel={tc("delete")} danger busy={busy} onCancel={() => setAction(null)} onConfirm={run}>
          {/* 남의 개인 스페이스 글 수는 관리자에게도 보이지 않는다 (FR-145) — 그래서 숫자 없이 범위만 알린다 */}
          <p>{t("users.deleteConfirm.intro", { count: action.user.page_count })}</p>
          <fieldset className="mt-3 space-y-2">
            <label className="flex items-start gap-2">
              <input type="radio" name="posts" checked={posts === "keep"} onChange={() => setPosts("keep")} className="mt-1" />
              <span>{t("users.deleteConfirm.keep")} <span className="block text-xs text-slate-500">{t("users.deleteConfirm.keepHint")}</span></span>
            </label>
            <label className="flex items-start gap-2">
              <input type="radio" name="posts" checked={posts === "delete"} onChange={() => setPosts("delete")} className="mt-1" />
              <span>{t("users.deleteConfirm.remove")} <span className="block text-xs text-slate-500">{t("users.deleteConfirm.removeHint")}</span></span>
            </label>
          </fieldset>
        </ConfirmDialog>
      )}
    </div>
  );
}

function CreateUserDialog({
  canCreateOwner,
  onCreated,
  onCancel,
}: {
  canCreateOwner: boolean;
  onCreated: (issued: Issued) => void;
  onCancel: () => void;
}) {
  const t = useTranslations("admin.users.createDialog");
  const tc = useTranslations("common");
  const [loginId, setLoginId] = useState("");
  const [name, setName] = useState("");
  // 역할은 고르게 한다 (기본값 없음). owner 로그인은 member 만 만들 수 있어 member 고정 (06. 화면 정의 · 사용자 등록)
  const [role, setRole] = useState<"" | "member" | "owner">(canCreateOwner ? "" : "member");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await api<IssuedResponse>("/api/admin/users", { method: "POST", body: { login_id: loginId, display_name: name, role } });
      onCreated({ name, loginId: loginId.trim().toLowerCase(), password: r.temp_password, expiresAt: r.temp_password_expires_at, kind: "create" });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("failed"));
      setBusy(false);
    }
  }

  return (
    <Modal title={t("title")} onClose={onCancel}>
      <form onSubmit={submit} className="space-y-4">
        <ErrorText>{error}</ErrorText>
        <label className="block">
          <span className="mb-1 block text-sm font-medium text-slate-700">{t("loginId")}</span>
          <TextInput value={loginId} onChange={(e) => setLoginId(e.target.value)} required autoFocus />
        </label>
        <label className="block">
          <span className="mb-1 block text-sm font-medium text-slate-700">{t("name")}</span>
          <TextInput value={name} onChange={(e) => setName(e.target.value)} required />
        </label>
        <label className="block">
          <span className="mb-1 block text-sm font-medium text-slate-700">{t("role")}</span>
          <select
            value={role}
            onChange={(e) => setRole(e.target.value as "member" | "owner")}
            disabled={!canCreateOwner}
            required
            className="w-full rounded border border-slate-300 bg-white px-3 py-2 text-sm"
          >
            {canCreateOwner && <option value="" disabled>{t("rolePlaceholder")}</option>}
            <option value="member">{t("roleMember")}</option>
            {canCreateOwner && <option value="owner">{t("roleOwner")}</option>}
          </select>
        </label>
        <p className="text-xs text-slate-500">{t("hint")}</p>
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onCancel} className="rounded px-4 py-2 text-sm text-slate-700 hover:bg-slate-100">{tc("cancel")}</button>
          <button type="submit" disabled={busy} className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">{t("submit")}</button>
        </div>
      </form>
    </Modal>
  );
}

function TempPasswordDialog({ issued, onClose }: { issued: Issued; onClose: () => void }) {
  const t = useTranslations("admin.users.tempDialog");
  const [copied, setCopied] = useState<"ok" | "fail" | null>(null);
  const strong = (c: ReactNode) => <b className="text-slate-900">{c}</b>;

  async function copy() {
    try {
      await navigator.clipboard.writeText(issued.password);
      setCopied("ok");
    } catch {
      setCopied("fail");
    }
  }

  return (
    <Modal title={t("title")} onClose={onClose}>
      <div className="space-y-4 text-sm text-slate-700">
        <p>
          {t.rich(issued.kind === "create" ? "introCreate" : issued.kind === "signup" ? "introSignup" : "introReset", {
            name: issued.name,
            loginId: issued.loginId,
            b: strong,
            id: (c) => <span className="font-mono">{c}</span>,
          })}
        </p>
        {issued.email && (
          <p className="rounded bg-blue-50 px-3 py-2 text-blue-900">
            {t.rich("email", { email: issued.email, b: (c) => <b className="break-all">{c}</b> })}
          </p>
        )}
        <div className="flex items-center gap-2 rounded border border-slate-300 bg-slate-50 px-3 py-2">
          <code aria-label={t("passwordLabel")} className="flex-1 select-all break-all font-mono text-lg tracking-wide text-slate-900">
            {issued.password}
          </code>
          <button type="button" onClick={copy} className="shrink-0 rounded border border-slate-300 bg-white px-3 py-1 text-sm hover:bg-slate-100">
            {t("copy")}
          </button>
        </div>
        {copied === "ok" && <p role="status" className="text-xs text-blue-800">{t("copied")}</p>}
        {copied === "fail" && <p role="status" className="text-xs text-red-700">{t("copyFailed")}</p>}
        <ul className="list-disc space-y-1 pl-5">
          <li>{t.rich("noteOnce", { b: strong })}</li>
          <li>{t.rich("noteExpires", { time: formatKst(issued.expiresAt), b: strong })}</li>
          <li>{t("noteChange")}</li>
          <li>{t("noteDeliver")}</li>
        </ul>
        <div className="flex justify-end">
          <button type="button" onClick={onClose} className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800">
            {t("done")}
          </button>
        </div>
      </div>
    </Modal>
  );
}

type BulkIssued = { users: { login_id: string; display_name: string; role: User["role"]; temp_password: string }[]; temp_password_expires_at: string };

/** 비밀번호 일괄 초기화 — 유출 대응 (2026-12-09). primary-owner 만. 현재 비밀번호를 봉투로 보내 서버가 다시 확인한다 */
function ResetAllDialog({ count, onCancel, onDone }: { count: number; onCancel: () => void; onDone: (r: BulkIssued) => void }) {
  const t = useTranslations("admin.users.resetAll");
  const tc = useTranslations("common");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!password || busy) return;
    setBusy(true);
    setError(null);
    try {
      const r = await postWithPassword<BulkIssued>("/api/admin/users/reset-all-passwords", "reauth", { password });
      setPassword("");
      onDone(r);
    } catch (err) {
      setPassword(""); // 비밀번호를 화면에 남기지 않는다
      setError(err instanceof ApiError ? err.message : t("failed"));
      setBusy(false);
    }
  }

  return (
    <Modal title={t("title")} onClose={onCancel}>
      <form onSubmit={submit} className="space-y-3 text-sm text-slate-700">
        <p className="rounded bg-red-50 px-3 py-2 text-red-800">{t("warn", { count })}</p>
        <ul className="list-disc space-y-1 pl-5">
          <li>{t("effectLogout")}</li>
          <li>{t("effectTemp")}</li>
          <li>{t("effectSelf")}</li>
        </ul>
        <ErrorText>{error}</ErrorText>
        <PasswordField label={t("password")} value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" autoFocus required />
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onCancel} className="rounded px-4 py-2 text-slate-700 hover:bg-slate-100">{tc("cancel")}</button>
          <button type="submit" disabled={!password || busy} className="rounded bg-red-700 px-4 py-2 font-semibold text-white hover:bg-red-800 disabled:opacity-50">
            {busy ? t("busy") : t("confirm")}
          </button>
        </div>
      </form>
    </Modal>
  );
}

/** 일괄 초기화 결과 — 임시 비밀번호 목록을 한 번만 보여 준다. CSV 로 내려받을 수 있다 (2026-12-09 요청자 결정) */
function BulkPasswordDialog({ issued, onClose }: { issued: BulkIssued; onClose: () => void }) {
  const t = useTranslations("admin.users.resetAll");
  const strong = (c: ReactNode) => <b className="text-slate-900">{c}</b>;

  function download() {
    const lines = [["login_id", "display_name", "role", "temp_password", "expires"],
      ...issued.users.map((u) => [u.login_id, u.display_name, u.role, u.temp_password, issued.temp_password_expires_at])];
    // \ufeff: 엑셀이 한글 이름을 바로 읽게 (UTF-8 BOM)
    const blob = new Blob(["\ufeff" + lines.map((r) => r.map(csvCell).join(",")).join("\r\n")], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `temp-passwords-${issued.temp_password_expires_at.slice(0, 10)}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  return (
    <Modal title={t("resultTitle")} onClose={onClose}>
      <div className="space-y-4 text-sm text-slate-700">
        <p>{t.rich("resultIntro", { count: issued.users.length, b: strong })}</p>
        <div className="max-h-80 overflow-auto rounded border border-slate-200" style={{ overscrollBehavior: "contain" }}>
          <table className="w-full text-left">
            <thead className="sticky top-0 bg-slate-100 text-xs text-slate-600">
              <tr><th className="px-3 py-2">{t("colLogin")}</th><th className="px-3 py-2">{t("colName")}</th><th className="px-3 py-2">{t("colPassword")}</th></tr>
            </thead>
            <tbody>
              {issued.users.map((u) => (
                <tr key={u.login_id} className="border-t border-slate-100">
                  <td className="px-3 py-1.5 font-mono">{u.login_id}</td>
                  <td className="px-3 py-1.5">{u.display_name}</td>
                  <td className="select-all px-3 py-1.5 font-mono text-slate-900">{u.temp_password}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <ul className="list-disc space-y-1 pl-5">
          <li>{t.rich("noteOnce", { b: strong })}</li>
          <li>{t.rich("noteExpires", { time: formatKst(issued.temp_password_expires_at), b: strong })}</li>
          <li>{t("noteFile")}</li>
        </ul>
        <div className="flex justify-end gap-2">
          <button type="button" onClick={download} className="rounded border border-slate-300 px-4 py-2 hover:bg-slate-100">{t("download")}</button>
          <button type="button" onClick={onClose} className="rounded bg-blue-700 px-4 py-2 font-semibold text-white hover:bg-blue-800">{t("done")}</button>
        </div>
      </div>
    </Modal>
  );
}
