"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Eye, EyeOff } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { loadFeatures } from "@/lib/features";
import { postWithPassword } from "@/lib/passwordEnvelope";
import { Modal } from "@/components/Modal";
import { ErrorText, PasswordField } from "@/components/ui";
import { useShell } from "@/components/WikiShell";
import { StatusLine, Switch } from "@/components/SettingSwitch";
import { IpBlockSection } from "@/components/IpBlockSection";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { formatBytes } from "@/lib/files";

// 관리 — 시스템 설정 (FR-144, docs/design/06 §4-19). 관리자(owner 이상)만. 바꾸면 감사 로그(system.setting)에 남는다
// 구글 지도 키는 비밀값 — 서버가 값을 돌려주지 않고 '설정됨 · 끝 4자리' 만 준다 (backend/app/system_api.py)

type OnOff = "on" | "off";
// 타임라인 문서 형식 묶음 (2026-12-17) — 묶음 · 확장자는 서버(backend/app/doc_types.py GROUPS)가 doc_type_groups 로 준다
const DOC_GROUPS = ["office", "text", "image", "illust", "mail", "archive"] as const;
type DocTypeKey = `doc_type_${(typeof DOC_GROUPS)[number]}`;
type SettingKey = "link_preview" | "map_geocode" | "external_image" | "signup_request" | "ip_block" | "geo_block" | "password_breach_check" | "password_breach_login" | DocTypeKey;
type BackupKey = "backup_interval_hours" | "backup_retention_days" | "backup_auto_prune" | "backup_subdir";
type Settings = Record<SettingKey, OnOff> & {
  trash_retention_days: string;
  upload_quota_gb: string; // 한 사람이 올린 파일 합계 상한, GB (2026-12-10)
  upload_quota_range?: [number, number];
  backup_interval_hours: string; // DB 백업 (2026-12-04) — 시간
  backup_retention_days: string;
  backup_auto_prune: OnOff;
  backup_subdir: string; // 백업 기본 폴더 아래 상대 경로. "" = 기본 폴더 그대로
  backup?: { interval_choices: number[]; retention_range: [number, number] }; // 휴지통 · 삭제 파일 보관 일수 (FR-168) — 켜기 · 끄기가 아닌 숫자
  updated_at?: Partial<Record<SettingKey | "trash_retention_days" | "upload_quota_gb" | PolicyKey | BackupKey, string | null>>;
  defaults?: Partial<Record<SettingKey, OnOff>> & Partial<Record<"trash_retention_days" | "upload_quota_gb" | PolicyKey | BackupKey, string>>;
  account_policy?: AccountPolicy;
  doc_type_groups?: Record<string, string[]>;
} & Partial<Record<PolicyKey, string>>;
// 계정 보안 정책 (2026-12-03) — 시스템 설정 값. 범위 · 지금 적용 중인 일 수는 서버(backend/app/account_policy.py)가 준다
type PolicyKey = "password_remind_days" | "inactive_days" | "dormant_lock_days";
type AccountPolicy = Record<PolicyKey, number> & { ranges: Record<PolicyKey, [number, number]> };
type MapsKey = { set: boolean; hint: string | null; updated_at: string | null };

// 왼쪽 메뉴의 묶음과 순서. id 는 메시지 열쇠(settings.system.<id>.title) · 주소 끝(#id)으로도 쓴다
const MENU = [
  { group: "external", items: ["linkPreview", "externalImage", "mapsKey"] },
  { group: "access", items: ["signup", "ipBlock", "breach", "accountPolicy"] },
  { group: "data", items: ["retention", "uploadQuota", "docTypes", "backup", "keys"] },
] as const;
type MenuId = (typeof MENU)[number]["items"][number];
const MENU_IDS: readonly MenuId[] = MENU.flatMap((g) => g.items);

export default function SystemSettings() {
  const [s, setS] = useState<Settings | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const t = useTranslations("settings.system");
  const tc = useTranslations("common");
  const { me } = useShell();
  const isPrimary = me.role === "primary-owner"; // 회원가입 요청은 승인하는 사람(primary-owner)만 켜고 끈다 — 서버도 막는다
  const tip = useTranslations("settings.ipBlock");
  // 왼쪽 메뉴 (2026-12-04 요청자 지시) — 고른 설정 하나만 오른쪽에 보인다. 주소 끝(#backup 등)에 남겨 새로고침 · 링크에도 그 칸이 열린다
  const [tab, setTab] = useState<MenuId>(MENU[0].items[0]);
  useEffect(() => {
    const read = () => {
      const h = window.location.hash.slice(1);
      if (MENU_IDS.includes(h as MenuId)) setTab(h as MenuId);
    };
    read();
    window.addEventListener("hashchange", read);
    return () => window.removeEventListener("hashchange", read);
  }, []);
  function pick(id: MenuId) {
    setTab(id);
    setError(null);
    window.history.replaceState(null, "", `#${id}`);
  }
  const menuTitle = (id: MenuId) => (id === "ipBlock" ? tip("title") : t(`${id}.title`));

  useEffect(() => {
    api<Settings>("/api/admin/settings")
      .then(setS)
      .catch((e) => setError(e instanceof ApiError ? e.message : t("loadFailed")));
  }, [t]);

  async function toggle(key: SettingKey, next: boolean) {
    setBusy(true);
    setError(null);
    try {
      setS(await api<Settings>(`/api/admin/settings/${key}`, { method: "PUT", body: { value: next ? "on" : "off" } }));
      await loadFeatures(true); // 링크 창의 '카드로 넣기' · 지도 창의 주소 자동 채우기 표시를 바로 바꾼다
      if (key === "external_image") window.location.reload(); // 브라우저 보안 정책(CSP)은 화면을 다시 받아야 바뀐다
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("changeFailed"));
    } finally {
      setBusy(false);
    }
  }

  const on = s?.link_preview === "on";
  return (
    <div className="mx-auto max-w-5xl px-10 py-6">
      <h1 className="text-2xl font-bold text-slate-900">{t("title")}</h1>
      <p className="mt-1 text-sm text-slate-600">{t("intro")}</p>
      <div className="mt-6 flex items-start gap-8">
      {/* 관리자가 아니면 왼쪽 메뉴 없이 '관리자만 쓸 수 있습니다' 만 (2026-12-19 확인 — 주소를 직접 친 member) */}
      {me.role !== "member" && (
      <nav aria-label={t("menu.label")} className="sticky top-4 w-56 shrink-0">
        {MENU.map((g) => (
          <div key={g.group} className="mb-8">
            <p className="px-3 pb-1 text-xs font-semibold text-slate-500">{t(`menu.${g.group}`)}</p>
            <ul>
              {g.items.map((id) => (
                <li key={id}>
                  <button
                    type="button"
                    onClick={() => pick(id)}
                    aria-current={tab === id ? "page" : undefined}
                    className={`w-full rounded px-3 py-1.5 text-left text-sm ${tab === id ? "bg-blue-100 font-semibold text-blue-900" : "text-slate-700 hover:bg-slate-100"}`}
                  >
                    {menuTitle(id)}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </nav>
      )}
      <div className="min-w-0 max-w-3xl flex-1">
      {error && <p role="alert" className="mb-4 rounded bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      {!s && !error && <p className="text-slate-400">{tc("loading")}</p>}
      {s && tab === "linkPreview" && (
        <section className="rounded-lg border border-slate-200">
          <div className="flex items-start gap-4 p-5">
            <div className="min-w-0 flex-1">
              <h2 id="lp-title" className="font-semibold text-slate-900">{t("linkPreview.title")}</h2>
              <p className="mt-1 text-sm text-slate-600">
                {t("linkPreview.desc")}
              </p>
              <ul className="mt-2 list-disc space-y-0.5 pl-5 text-xs text-slate-500">
                <li>{t("linkPreview.note1")}</li>
                <li>{t("linkPreview.note2")}</li>
                <li>{t("linkPreview.note3")}</li>
                <li>{t("linkPreview.note4")}</li>
              </ul>
            </div>
            <Switch on={on} labelledBy="lp-title" disabled={busy} onChange={() => toggle("link_preview", !on)} />
          </div>
          <StatusLine label={t("now")} on={on} at={s.updated_at?.link_preview} def={s.defaults?.link_preview} />
        </section>
      )}
      {s && tab === "externalImage" && (
        <section className="rounded-lg border border-slate-200">
          <div className="flex items-start gap-4 p-5">
            <div className="min-w-0 flex-1">
              <h2 id="ei-title" className="font-semibold text-slate-900">{t("externalImage.title")}</h2>
              <p className="mt-1 text-sm text-slate-600">{t("externalImage.desc")}</p>
              <ul className="mt-2 list-disc space-y-0.5 pl-5 text-xs text-slate-500">
                <li>{t("externalImage.note1")}</li>
                <li>{t("externalImage.note2")}</li>
                <li>{t("externalImage.note3")}</li>
                <li>{t("externalImage.note4")}</li>
              </ul>
            </div>
            <Switch on={s.external_image === "on"} labelledBy="ei-title" disabled={busy} onChange={() => toggle("external_image", s.external_image !== "on")} />
          </div>
          <StatusLine label={t("now")} on={s.external_image === "on"} at={s.updated_at?.external_image} def={s.defaults?.external_image} />
        </section>
      )}
      {s && tab === "mapsKey" && (
        <MapsKeySection on={s.map_geocode === "on"} at={s.updated_at?.map_geocode} def={s.defaults?.map_geocode} busy={busy} onToggle={() => toggle("map_geocode", s.map_geocode !== "on")} />
      )}
      {s && tab === "signup" && (
        <section className="rounded-lg border border-slate-200">
          <div className="flex items-start gap-4 p-5">
            <div className="min-w-0 flex-1">
              <h2 id="su-title" className="font-semibold text-slate-900">{t("signup.title")}</h2>
              <p className="mt-1 text-sm text-slate-600">{t("signup.desc")}</p>
              <ul className="mt-2 list-disc space-y-0.5 pl-5 text-xs text-slate-500">
                <li>{t("signup.note1")}</li>
                <li>{t("signup.note2")}</li>
                <li>{isPrimary ? t("primaryOnly") : t("primaryOnlyViewOnly")}</li>
              </ul>
            </div>
            <Switch on={s.signup_request === "on"} labelledBy="su-title" disabled={busy || !isPrimary} onChange={() => toggle("signup_request", s.signup_request !== "on")} />
          </div>
          <StatusLine label={t("now")} on={s.signup_request === "on"} at={s.updated_at?.signup_request} def={s.defaults?.signup_request} />
        </section>
      )}
      {s && tab === "ipBlock" && (
        <IpBlockSection
          on={s.ip_block === "on"}
          geo={s.geo_block === "on"}
          at={s.updated_at?.ip_block}
          geoAt={s.updated_at?.geo_block}
          defaults={{ on: s.defaults?.ip_block, geo: s.defaults?.geo_block }}
          busy={busy}
          canEdit={isPrimary}
          onToggle={() => toggle("ip_block", s.ip_block !== "on")}
          onToggleGeo={() => toggle("geo_block", s.geo_block !== "on")}
        />
      )}
      {s && tab === "retention" && <RetentionSection s={s} canEdit={isPrimary} onSaved={setS} />}
      {s?.upload_quota_range && tab === "uploadQuota" && <UploadQuotaSection s={s} canEdit={isPrimary} onSaved={setS} />}
      {s?.doc_type_groups && tab === "docTypes" && (
        <section className="rounded-lg border border-slate-200">
          <div className="p-5">
            <h2 className="font-semibold text-slate-900">{t("docTypes.title")}</h2>
            <p className="mt-1 text-sm text-slate-600">{t("docTypes.desc")}</p>
            <ul className="mt-2 list-disc space-y-0.5 pl-5 text-xs text-slate-500">
              <li>{t("docTypes.note1")}</li>
              <li>{t("docTypes.note2")}</li>
            </ul>
          </div>
          {DOC_GROUPS.map((g) => {
            const key: DocTypeKey = `doc_type_${g}`;
            return (
              <div key={g} className="border-t border-slate-200 px-5 py-4">
                <div className="flex items-start gap-4">
                  <div className="min-w-0 flex-1">
                    <h3 id={`dt-${g}`} className="text-sm font-semibold text-slate-900">{t(`docTypes.group.${g}`)}</h3>
                    <p className="mt-1 text-xs text-slate-500">{(s.doc_type_groups?.[g] ?? []).map((e) => `.${e}`).join(" · ")}</p>
                  </div>
                  <Switch on={s[key] === "on"} labelledBy={`dt-${g}`} disabled={busy} onChange={() => toggle(key, s[key] !== "on")} />
                </div>
                <StatusLine label={t(`docTypes.group.${g}`)} on={s[key] === "on"} at={s.updated_at?.[key]} def={s.defaults?.[key]} />
              </div>
            );
          })}
        </section>
      )}
      {s?.backup && tab === "backup" && <BackupSection s={s} canEdit={isPrimary} onSaved={setS} />}
      {s && tab === "breach" && (
        // 유출된 비밀번호 체크 (2026-12-03, HIBP 조회) — 기본 꺼짐, primary-owner 만 바꾼다 (서버 system_api.PRIMARY_OWNER_ONLY)
        // 아래 '로그인할 때마다 체크' 는 위 설정이 켜져 있을 때만 동작한다 (서버 auth_api._breached_at_login)
        <section className="rounded-lg border border-slate-200">
          <div className="flex items-start gap-4 p-5">
            <div className="min-w-0 flex-1">
              <h2 id="pb-title" className="font-semibold text-slate-900">{t("breach.title")}</h2>
              <p className="mt-1 text-sm text-slate-600">{t("breach.desc")}</p>
              <ul className="mt-2 list-disc space-y-0.5 pl-5 text-xs text-slate-500">
                <li>{t.rich("breach.note1", { code: (c) => <code>{c}</code> })}</li>
                <li>{t("breach.note2")}</li>
                <li>{t("breach.note3")}</li>
                <li>{isPrimary ? t("primaryOnly") : t("primaryOnlyViewOnly")}</li>
              </ul>
            </div>
            <Switch on={s.password_breach_check === "on"} labelledBy="pb-title" disabled={busy || !isPrimary} onChange={() => toggle("password_breach_check", s.password_breach_check !== "on")} />
          </div>
          <StatusLine label={t("now")} on={s.password_breach_check === "on"} at={s.updated_at?.password_breach_check} def={s.defaults?.password_breach_check} />
          {isPrimary && <BreachTest />}
          <div className="border-t border-slate-200 px-5 py-4">
            <div className="flex items-start gap-4">
              <div className="min-w-0 flex-1">
                <h3 id="pbl-title" className="text-sm font-semibold text-slate-900">{t("breach.loginTitle")}</h3>
                <p className="mt-1 text-sm text-slate-600">
                  {t("breach.loginDesc")}
                  {s.password_breach_check !== "on" && t("breach.loginOffNote")}
                </p>
                <p className="mt-1 text-xs text-slate-500">{t("breach.loginNote")}</p>
              </div>
              <Switch on={s.password_breach_login === "on"} labelledBy="pbl-title" disabled={busy || !isPrimary} onChange={() => toggle("password_breach_login", s.password_breach_login !== "on")} />
            </div>
            <StatusLine label={t("breach.loginTitle")} on={s.password_breach_login === "on"} at={s.updated_at?.password_breach_login} def={s.defaults?.password_breach_login} />
          </div>
        </section>
      )}
      {tab === "keys" && <KeySection />}
      {s?.account_policy && tab === "accountPolicy" && <AccountPolicySection s={s} p={s.account_policy} canEdit={isPrimary} onSaved={setS} />}
      </div>
      </div>
    </div>
  );
}


type BreachTestResult = { ok: boolean; known_breached: boolean | null; random_breached: boolean | null; error: string | null; elapsed_ms: number };

/** 유출된 비밀번호 체크 — 연결 시험 (2026-12-03 요청자 지시). 켜 둘지 정하기 전에 이 서버에서 HIBP 조회가 되는지 본다.
 *  서버(POST /api/admin/password-breach/test)가 알려진 유출 값과 난수 값을 묻는다. 사람의 비밀번호는 쓰지 않는다 */
function BreachTest() {
  const t = useTranslations("settings.system.breach");
  const [busy, setBusy] = useState(false);
  const [r, setR] = useState<BreachTestResult | null>(null);
  const [err, setErr] = useState<string | null>(null);

  async function run() {
    setBusy(true);
    setErr(null);
    setR(null);
    try {
      setR(await api<BreachTestResult>("/api/admin/password-breach/test", { method: "POST" }));
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : t("testFailed"));
    } finally {
      setBusy(false);
    }
  }

  const yn = (v: boolean | null) => (v ? t("yes") : t("no"));
  return (
    <div className="border-t border-slate-200 px-5 py-4">
      <div className="flex items-start gap-4">
        <p className="min-w-0 flex-1 text-xs text-slate-500">{t("testDesc")}</p>
        <button type="button" onClick={run} disabled={busy} className="shrink-0 rounded border border-slate-300 px-3 py-1.5 text-sm text-slate-800 hover:bg-slate-50 disabled:opacity-50">
          {busy ? t("testing") : t("testButton")}
        </button>
      </div>
      <div aria-live="polite">
        {r && (
          <p className={`mt-2 rounded px-3 py-2 text-sm ${r.ok ? "bg-green-50 text-green-900" : "bg-red-50 text-red-800"}`}>
            {r.error
              ? t("testFail", { error: r.error, ms: r.elapsed_ms })
              : r.ok
                ? t("testOk", { ms: r.elapsed_ms })
                : t("testWrong", { known: yn(r.known_breached), random: yn(r.random_breached), ms: r.elapsed_ms })}
          </p>
        )}
        {err && <p role="alert" className="mt-2 rounded bg-red-50 px-3 py-2 text-sm text-red-800">{err}</p>}
      </div>
    </div>
  );
}

/** 저장된 키를 보기 전 본인 확인 (FR-148-1). 판정은 서버가 한다 — 비밀번호는 봉투로 보내고 닫으면 화면에서 사라진다 */
function RevealKeyDialog({ onDone, onCancel }: { onDone: (value: string) => void; onCancel: () => void }) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const t = useTranslations("settings.system.revealKey");
  const tc = useTranslations("common");

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!password || busy) return;
    setBusy(true);
    setError(null);
    try {
      const r = await postWithPassword<{ value: string }>("/api/admin/google-maps-key/reveal", "reauth", { password });
      setPassword("");
      onDone(r.value);
    } catch (err) {
      setPassword("");
      setError(err instanceof ApiError ? err.message : t("failed"));
      setBusy(false);
    }
  }

  return (
    <Modal title={t("title")} onClose={onCancel}>
      <form onSubmit={submit} className="space-y-3">
        <p className="text-sm leading-6 text-slate-600">{t("desc")}</p>
        <ErrorText>{error}</ErrorText>
        <PasswordField label={t("password")} value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" autoFocus required />
        <p className="text-xs text-slate-500">{t("hint")}</p>
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onCancel} className="rounded px-4 py-2 text-sm text-slate-700 hover:bg-slate-100">{tc("cancel")}</button>
          <button type="submit" disabled={busy || !password} className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
            {busy ? t("checking") : tc("confirm")}
          </button>
        </div>
      </form>
    </Modal>
  );
}

function MapsKeySection({ on, at, def, busy: switching, onToggle }: { on: boolean; at: string | null | undefined; def?: OnOff; busy: boolean; onToggle: () => void }) {
  const [k, setK] = useState<MapsKey | null>(null);
  const [value, setValue] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [showInput, setShowInput] = useState(false); // 입력 중인 키를 글자로 보기
  const [shown, setShown] = useState<string | null>(null); // 저장된 키 (보기 누른 동안만)
  const [asking, setAsking] = useState(false); // 비밀번호 확인 팝업
  const hideTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const t = useTranslations("settings.system");
  const tc = useTranslations("common");
  const dateLocale = useLocale() === "en" ? "en-US" : "ko-KR";

  useEffect(() => () => {
    if (hideTimer.current) clearTimeout(hideTimer.current);
  }, []);

  /** 저장된 키 보기 — 비밀번호를 다시 확인한 뒤에만. 서버가 볼 때마다 감사 로그에 남긴다 */
  function reveal() {
    if (shown) {
      setShown(null);
      return;
    }
    setError(null);
    setAsking(true);
  }

  /** 확인되면 보여 주고 30초 뒤 다시 가린다 */
  function showKey(value: string) {
    setAsking(false);
    setShown(value);
    if (hideTimer.current) clearTimeout(hideTimer.current);
    hideTimer.current = setTimeout(() => setShown(null), 30_000);
  }

  useEffect(() => {
    api<MapsKey>("/api/admin/google-maps-key")
      .then(setK)
      .catch((e) => setError(e instanceof ApiError ? e.message : t("loadFailed")));
  }, [t]);

  async function run(method: "PUT" | "DELETE") {
    setBusy(true);
    setError(null);
    try {
      setK(await api<MapsKey>("/api/admin/google-maps-key", method === "PUT" ? { method, body: { value } } : { method }));
      setValue(""); // 입력한 키를 화면에 남기지 않는다
      setShowInput(false);
      setShown(null);
      await loadFeatures(true); // 지도 창의 주소 자동 채우기를 바로 바꾼다
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("changeFailed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="rounded-lg border border-slate-200">
      <div className="p-5">
        <div className="flex items-start gap-4">
          <div className="min-w-0 flex-1">
            <h2 id="gm-title" className="font-semibold text-slate-900">{t("mapsKey.title")}</h2>
            <p className="mt-1 text-sm text-slate-600">
              {t("mapsKey.desc")}
            </p>
          </div>
          <Switch on={on} labelledBy="gm-title" disabled={switching} onChange={onToggle} />
        </div>
        {on && !k?.set && k !== null && <p className="mt-2 rounded bg-amber-50 px-3 py-2 text-xs text-amber-900">{t("mapsKey.missingKey")}</p>}
        <ul className="mt-2 list-disc space-y-0.5 pl-5 text-xs text-slate-500">
          <li>{t("mapsKey.note1")}</li>
          <li>{t("mapsKey.note2")}</li>
          <li>{t("mapsKey.note3")}</li>
          <li>{t("mapsKey.note4")}</li>
        </ul>
        {error && <p role="alert" className="mt-3 rounded bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
        <form
          className="mt-3 flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (value.trim()) run("PUT");
          }}
        >
          <span className="relative block w-full">
            <input
              type={showInput ? "text" : "password"}
              autoComplete="off"
              spellCheck={false}
              value={value}
              onChange={(e) => setValue(e.target.value)}
              placeholder={k?.set ? t("mapsKey.placeholderReplace") : t("mapsKey.placeholderNew")}
              aria-label={t("mapsKey.inputLabel")}
              className="w-full rounded border border-slate-300 bg-white py-2 pl-3 pr-10 font-mono text-sm outline-none focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20"
            />
            <button
              type="button"
              onClick={() => setShowInput((v) => !v)}
              title={showInput ? t("mapsKey.hideInput") : t("mapsKey.showInput")}
              aria-label={showInput ? t("mapsKey.hideInput") : t("mapsKey.showInput")}
              aria-pressed={showInput}
              className="absolute inset-y-0 right-0 flex w-9 items-center justify-center text-slate-500 hover:text-slate-800"
            >
              {showInput ? <EyeOff size={16} aria-hidden /> : <Eye size={16} aria-hidden />}
            </button>
          </span>
          <button type="submit" disabled={busy || !value.trim()} className="shrink-0 rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
            {tc("save")}
          </button>
          {k?.set && (
            <button type="button" disabled={busy} onClick={() => run("DELETE")} className="shrink-0 rounded px-3 py-2 text-sm text-red-700 hover:bg-red-50 disabled:opacity-50">
              {t("mapsKey.remove")}
            </button>
          )}
        </form>
      </div>
      <StatusLine label="API" on={on} at={at} def={def} />
      <p className="flex flex-wrap items-center gap-x-1 border-t border-slate-200 bg-slate-50 px-5 py-2 text-sm text-slate-700">
        {t("mapsKey.keyLabel")}{" "}
        {k === null ? "…" : k.set ? (
          <>
            <b className="text-blue-800">{t("mapsKey.isSet")}</b>{" "}
            <span className="break-all font-mono text-slate-600">{shown ?? k.hint}</span>{" "}
            <button
              type="button"
              onClick={reveal}
              title={shown ? t("mapsKey.hide") : t("mapsKey.revealTitle")}
              aria-label={shown ? t("mapsKey.hideSaved") : t("mapsKey.showSaved")}
              aria-pressed={!!shown}
              className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 align-middle text-xs text-slate-600 hover:bg-slate-200"
            >
              {shown ? <EyeOff size={14} aria-hidden /> : <Eye size={14} aria-hidden />}
              {shown ? t("mapsKey.hide") : t("mapsKey.show")}
            </button>
            {k.updated_at && <span className="ml-auto text-xs text-slate-500">{t("mapsKey.savedAt", { time: new Date(k.updated_at).toLocaleString(dateLocale) })}</span>}
          </>
        ) : (
          <b className="text-slate-900">{t("mapsKey.none")}</b>
        )}
      </p>
      {asking && <RevealKeyDialog onDone={showKey} onCancel={() => setAsking(false)} />}
    </section>
  );
}

/** 보관 일수 범위 — 서버 값(backend/app/policy.py TRASH_RETENTION_MIN_DAYS · MAX_DAYS)의 안내용 사본. 판정은 서버가 한다 */
const RETENTION_MIN = 7;
const RETENTION_MAX = 365;

/** 휴지통 · 삭제 파일 보관 기간 (FR-168). primary-owner 만 바꾼다 — 서버도 막는다 (PRIMARY_OWNER_ONLY).
 * 줄일 때는 다음 정리 때 영구 삭제될 개수를 먼저 받아(impact) 확인을 받는다 */
function RetentionSection({ s, canEdit, onSaved }: { s: Settings; canEdit: boolean; onSaved: (s: Settings) => void }) {
  const t = useTranslations("settings.system");
  const tc = useTranslations("common");
  const current = Number(s.trash_retention_days);
  const [value, setValue] = useState(s.trash_retention_days);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [impact, setImpact] = useState<{ days: number; pages: number; files: number } | null>(null);
  const days = Number(value);
  const valid = /^\d+$/.test(value) && days >= RETENTION_MIN && days <= RETENTION_MAX;

  async function save(n: number) {
    setBusy(true);
    setError(null);
    try {
      const next = await api<Settings>("/api/admin/settings/trash_retention_days", { method: "PUT", body: { value: String(n) } });
      onSaved(next);
      setValue(next.trash_retention_days);
      setImpact(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("changeFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!canEdit || busy) return;
    if (!valid) {
      setError(t("retention.invalid", { min: RETENTION_MIN, max: RETENTION_MAX }));
      return;
    }
    if (days === current) return;
    if (days > current) {
      save(days);
      return;
    }
    // 줄이면 바로 영구 삭제될 것이 생긴다 — 개수를 먼저 보여 준다
    setBusy(true);
    setError(null);
    try {
      setImpact(await api<{ days: number; pages: number; files: number }>(`/api/admin/settings/trash_retention_days/impact?days=${days}`, { fresh: true }));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("changeFailed"));
    } finally {
      setBusy(false);
    }
  }

  const def = s.defaults?.trash_retention_days;
  return (
    <section className="rounded-lg border border-slate-200">
      <div className="p-5">
        <h2 id="rt-title" className="font-semibold text-slate-900">{t("retention.title")}</h2>
        <p className="mt-1 text-sm text-slate-600">{t("retention.desc")}</p>
        <ul className="mt-2 list-disc space-y-0.5 pl-5 text-xs text-slate-500">
          <li>{t("retention.note1", { min: RETENTION_MIN, max: RETENTION_MAX })}</li>
          <li>{t("retention.note2")}</li>
          <li>{canEdit ? t("primaryOnly") : t("primaryOnlyViewOnly")}</li>
        </ul>
        {error && <p role="alert" className="mt-3 rounded bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
        <form className="mt-3 flex items-center gap-2" onSubmit={submit}>
          <input
            type="number"
            inputMode="numeric"
            min={RETENTION_MIN}
            max={RETENTION_MAX}
            step={1}
            value={value}
            disabled={!canEdit || busy}
            onChange={(e) => setValue(e.target.value)}
            aria-label={t("retention.inputLabel")}
            aria-describedby="rt-title"
            className="w-28 rounded border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20 disabled:bg-slate-100 disabled:text-slate-500"
          />
          <span className="text-sm text-slate-600">{t("retention.daysUnit")}</span>
          {canEdit && (
            <button type="submit" disabled={busy || value === s.trash_retention_days} className="shrink-0 rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
              {tc("save")}
            </button>
          )}
        </form>
      </div>
      <StatusLine
        label={t("now")}
        on
        at={s.updated_at?.trash_retention_days}
        def={def}
        value={{ text: t("retention.value", { days: current }), isDefault: def === s.trash_retention_days }}
      />
      {impact && (
        <ConfirmDialog
          title={t("retention.confirmTitle")}
          confirmLabel={t("retention.confirmLabel")}
          danger
          busy={busy}
          onCancel={() => setImpact(null)}
          onConfirm={() => save(impact.days)}
        >
          {t("retention.confirmBody", { pages: impact.pages, files: impact.files })}
        </ConfirmDialog>
      )}
    </section>
  );
}

/** 한 사람이 올린 파일(이미지 · 타임라인 첨부) 합계 상한, GB (2026-12-10, 보안 점검 2차 F6).
 * primary-owner 만 바꾼다 — 서버도 막는다 (PRIMARY_OWNER_ONLY). 범위는 서버가 준다(upload_quota_range). 판정은 서버가 한다 */
function UploadQuotaSection({ s, canEdit, onSaved }: { s: Settings; canEdit: boolean; onSaved: (s: Settings) => void }) {
  const t = useTranslations("settings.system");
  const tc = useTranslations("common");
  const [min, max] = s.upload_quota_range ?? [1, 100];
  const current = Number(s.upload_quota_gb);
  const [value, setValue] = useState(s.upload_quota_gb);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const gb = Number(value);
  const valid = /^\d+$/.test(value) && gb >= min && gb <= max;

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!canEdit || busy) return;
    if (!valid) {
      setError(t("uploadQuota.invalid", { min, max }));
      return;
    }
    if (gb === current) return;
    setBusy(true);
    setError(null);
    try {
      const next = await api<Settings>("/api/admin/settings/upload_quota_gb", { method: "PUT", body: { value: String(gb) } });
      onSaved(next);
      setValue(next.upload_quota_gb);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("changeFailed"));
    } finally {
      setBusy(false);
    }
  }

  const def = s.defaults?.upload_quota_gb;
  return (
    <section className="rounded-lg border border-slate-200">
      <div className="p-5">
        <h2 id="uq-title" className="font-semibold text-slate-900">{t("uploadQuota.title")}</h2>
        <p className="mt-1 text-sm text-slate-600">{t("uploadQuota.desc")}</p>
        <ul className="mt-2 list-disc space-y-0.5 pl-5 text-xs text-slate-500">
          <li>{t("uploadQuota.note1", { min, max })}</li>
          <li>{t("uploadQuota.note2")}</li>
          <li>{canEdit ? t("primaryOnly") : t("primaryOnlyViewOnly")}</li>
        </ul>
        {error && <p role="alert" className="mt-3 rounded bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
        <form className="mt-3 flex items-center gap-2" onSubmit={submit}>
          <input
            type="number"
            inputMode="numeric"
            min={min}
            max={max}
            step={1}
            value={value}
            disabled={!canEdit || busy}
            onChange={(e) => setValue(e.target.value)}
            aria-label={t("uploadQuota.inputLabel")}
            aria-describedby="uq-title"
            className="w-28 rounded border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20 disabled:bg-slate-100 disabled:text-slate-500"
          />
          <span className="text-sm text-slate-600">GB</span>
          {canEdit && (
            <button type="submit" disabled={busy || value === s.upload_quota_gb} className="shrink-0 rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
              {tc("save")}
            </button>
          )}
        </form>
      </div>
      <StatusLine
        label={t("now")}
        on
        at={s.updated_at?.upload_quota_gb}
        def={def}
        value={{ text: t("uploadQuota.value", { gb: current }), isDefault: def === s.upload_quota_gb }}
      />
    </section>
  );
}

type KeyStatus = {
  source: "keys_env" | "env" | "default";
  folder: string | null;
  folder_private: boolean | null;
  outside_data: boolean;
  files: { kind: "audit" | "pepper" | "secret" | "collab" | "tls_key" | "tls_cert" | "tls_pq_key" | "tls_pq_cert"; name: string; exists: boolean; private: boolean | null }[];
};

// 키 보관 위치 (2026-12-04 요청자 지시) — 보기만 한다. 바꾸는 것은 서버의 conf/keys.env (WIKI_KEY_DIR) 로만 (서버 system_api.key_status)
function KeySection() {
  const t = useTranslations("settings.system.keys");
  const tc = useTranslations("common");
  const [k, setK] = useState<KeyStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [whyOpen, setWhyOpen] = useState(false);

  useEffect(() => {
    api<KeyStatus>("/api/admin/keys/status", { fresh: true })
      .then(setK)
      .catch((e) => setError(e instanceof ApiError ? e.message : t("loadFailed")));
  }, [t]);

  const mark = (ok: boolean | null, good: string, bad: string) =>
    ok === null ? <span className="text-slate-400">—</span> : <span className={ok ? "text-green-800" : "font-semibold text-red-700"}>{ok ? good : bad}</span>;
  return (
    <section className="rounded-lg border border-slate-200" aria-labelledby="ks-title">
      <div className="p-5">
        <h2 id="ks-title" className="font-semibold text-slate-900">{t("title")}</h2>
        <p className="mt-1 text-sm text-slate-600">{t("desc")}</p>
        <button type="button" onClick={() => setWhyOpen(true)} className="mt-2 rounded border border-slate-300 px-2.5 py-1 text-xs text-slate-700 hover:bg-slate-50">
          {t("whyButton")}
        </button>
        {error && <p role="alert" className="mt-3 rounded bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
        {!k && !error && <p className="mt-3 text-sm text-slate-400">{tc("loading")}</p>}
      </div>
      {k && (
        <>
          <dl className="grid grid-cols-[8rem_1fr] gap-x-4 gap-y-2 border-t border-slate-200 px-5 py-4 text-sm">
            <dt className="text-slate-500">{t("folder")}</dt>
            <dd>
              <code className="font-mono">$WIKI_KEY_DIR</code>
              {k.folder && <> = <code className="font-mono">{k.folder}</code></>}
            </dd>
            <dt className="text-slate-500">{t("source")}</dt>
            <dd>{t(`sources.${k.source}`)}</dd>
            <dt className="text-slate-500">{t("separation")}</dt>
            <dd>{mark(k.outside_data, t("outsideOk"), t("outsideBad"))}</dd>
            <dt className="text-slate-500">{t("folderPerm")}</dt>
            <dd>{mark(k.folder_private, t("privateOk"), t("privateBad"))}</dd>
          </dl>
          <table className="w-full border-t border-slate-200 text-sm">
            <thead className="bg-slate-50 text-left text-xs text-slate-500">
              <tr>
                <th className="px-5 py-2 font-medium">{t("colKey")}</th>
                <th className="px-3 py-2 font-medium">{t("colFile")}</th>
                <th className="whitespace-nowrap px-3 py-2 font-medium">{t("colExists")}</th>
                <th className="whitespace-nowrap px-5 py-2 font-medium">{t("colPerm")}</th>
              </tr>
            </thead>
            <tbody>
              {k.files.map((f) => (
                <tr key={f.kind} className="border-t border-slate-100 align-top">
                  <td className="px-5 py-2">
                    <p className="text-slate-900">{t(`kinds.${f.kind}.name`)}</p>
                    <p className="mt-0.5 text-xs text-slate-500">{t(`kinds.${f.kind}.role`)}</p>
                  </td>
                  <td className="whitespace-nowrap px-3 py-2"><code className="font-mono text-xs">{f.name}</code></td>
                  <td className="whitespace-nowrap px-3 py-2">
                    {/* HTTPS 키 · 인증서는 HTTPS 를 끈 실행 방식(pwa-local)에서는 없어도 된다 — 빨간색으로 알리지 않는다 */}
                    {!f.exists && f.kind.startsWith("tls") ? <span className="text-slate-500">{t("missingOptional")}</span> : mark(f.exists, t("exists"), t("missing"))}
                  </td>
                  <td className="whitespace-nowrap px-5 py-2">{f.kind.endsWith("_cert") ? <span className="text-xs text-slate-500">{t("publicOk")}</span> : mark(f.private, t("privateOk"), t("privateBad"))}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="border-t border-slate-200 px-5 py-3 text-xs text-slate-500">
            <p>{t.rich("howToChange", { code: (c) => <code className="font-mono">{c}</code> })}</p>
            <p className="mt-1">{t.rich("backupNote", { code: (c) => <code className="font-mono">{c}</code> })}</p>
          </div>
        </>
      )}
      {whyOpen && (
        <Modal title={t("whyTitle")} onClose={() => setWhyOpen(false)}>
          <ul className="list-disc space-y-2 pl-5 text-sm leading-6 text-slate-700">
            <li>{t("why1")}</li>
            <li>{t("why2")}</li>
            <li>{t("why3")}</li>
          </ul>
        </Modal>
      )}
    </section>
  );
}

/** 백업 기본 폴더를 가리키는 서버 설정 변수 — 화면은 서버의 절대 경로 대신 이 이름으로 위치를 적는다 */
const BASE_VAR = "$WIKI_BACKUP_DIR";

type BackupStatus = { count: number; bytes: number; oldest_at: string | null; last_at: string | null; next_at: string; base_in_data: string | null };

// DB 백업 주기 · 보관 · 자동 삭제 (2026-12-04 요청자 지시, 서버 backend/app/backup_policy.py). 최고 관리자만 바꾼다 (서버도 막는다).
// 정기 작업이 돌 때마다 설정을 읽으므로 재기동 없이 바로 적용된다. 자동 삭제가 켜진 채 보관 기간을 줄이거나, 자동 삭제를 켜면
// 바로 지워질 백업 수를 먼저 보여 주고 확인을 받는다 — 지운 백업은 되돌릴 수 없다
function BackupSection({ s, canEdit, onSaved }: { s: Settings; canEdit: boolean; onSaved: (s: Settings) => void }) {
  const t = useTranslations("settings.system.backup");
  const ts = useTranslations("settings.system");
  const tc = useTranslations("common");
  const lang = useLocale();
  const dateLocale = lang === "en" ? "en-US" : "ko-KR";
  const [lo, hi] = s.backup!.retention_range;
  const [days, setDays] = useState(s.backup_retention_days);
  const [dir, setDir] = useState(s.backup_subdir);
  const sub = dir.trim().replace(/^\/+|\/+$/g, ""); // 미리보기용 — 판정 · 다듬기는 서버(backup_policy.check_subdir)가 한다
  const [whyOpen, setWhyOpen] = useState(false); // '절대 경로를 받지 않는 까닭' 팝업 (2026-12-04 요청자 지시 — 긴 설명은 버튼 뒤 팝업으로)
  const [status, setStatus] = useState<BackupStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState<{ key: BackupKey; value: string; backups: number; days: number } | null>(null);
  const prune = s.backup_auto_prune === "on";

  useEffect(() => {
    api<BackupStatus>("/api/admin/backups/status", { fresh: true }).then(setStatus).catch(() => setStatus(null));
  }, [s.backup_interval_hours, s.backup_retention_days, s.backup_auto_prune, s.backup_subdir]);

  async function save(key: BackupKey, value: string) {
    setBusy(true);
    setError(null);
    try {
      const next = await api<Settings>(`/api/admin/settings/${key}`, { method: "PUT", body: { value } });
      onSaved(next);
      setDays(next.backup_retention_days);
      setDir(next.backup_subdir);
      setConfirm(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : ts("changeFailed"));
    } finally {
      setBusy(false);
    }
  }

  /** 자동 삭제가 켜지는 결과에서 보관 기간이 n 일이면 바로 지워질 백업이 있는지 먼저 본다 */
  async function guarded(key: BackupKey, value: string, n: number) {
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ days: number; backups: number }>(`/api/admin/backups/impact?days=${n}`, { fresh: true });
      setBusy(false);
      if (r.backups > 0) setConfirm({ key, value, backups: r.backups, days: n });
      else await save(key, value);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : ts("changeFailed"));
      setBusy(false);
    }
  }

  function submitDays(e: FormEvent) {
    e.preventDefault();
    if (!canEdit || busy) return;
    const n = Number(days);
    if (!/^\d+$/.test(days) || n < lo || n > hi) {
      setError(t("invalid", { min: lo, max: hi }));
      return;
    }
    if (days === s.backup_retention_days) return;
    if (prune && n < Number(s.backup_retention_days)) guarded("backup_retention_days", days, n);
    else save("backup_retention_days", days);
  }

  const hours = (h: number) => (h % 24 === 0 ? t("days", { n: h / 24 }) : t("hours", { n: h }));
  const when = (at: string | null) => (at ? new Date(at).toLocaleString(dateLocale) : t("none"));
  const gb = status ? formatBytes(status.bytes, lang) : "";
  return (
    <section className="rounded-lg border border-slate-200">
      <div className="p-5">
        <h2 id="bk-title" className="font-semibold text-slate-900">{t("title")}</h2>
        <p className="mt-1 text-sm text-slate-600">{t("desc")}</p>
        <ul className="mt-2 list-disc space-y-0.5 pl-5 text-xs text-slate-500">
          <li>{t("note1")}</li>
          <li>{t("note2")}</li>
          <li>{canEdit ? ts("primaryOnly") : ts("primaryOnlyViewOnly")}</li>
        </ul>
        {status && (
          <p className="mt-3 rounded bg-slate-50 px-3 py-2 text-sm text-slate-700">
            {t("status", { count: status.count, size: gb, last: when(status.last_at), next: when(status.next_at) })}
          </p>
        )}
        {error && <p role="alert" className="mt-3 rounded bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      </div>

      <div className="flex items-center gap-3 border-t border-slate-200 px-5 py-3">
        <label htmlFor="bk-interval" className="w-24 shrink-0 text-sm font-medium text-slate-800">{t("interval")}</label>
        <select
          id="bk-interval"
          value={s.backup_interval_hours}
          disabled={!canEdit || busy}
          onChange={(e) => save("backup_interval_hours", e.target.value)}
          className="rounded border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20 disabled:bg-slate-100 disabled:text-slate-500"
        >
          {s.backup!.interval_choices.map((h) => <option key={h} value={String(h)}>{hours(h)}</option>)}
        </select>
      </div>
      <StatusLine label={t("interval")} on at={s.updated_at?.backup_interval_hours} def={s.defaults?.backup_interval_hours && hours(Number(s.defaults.backup_interval_hours))}
        value={{ text: hours(Number(s.backup_interval_hours)), isDefault: s.defaults?.backup_interval_hours === s.backup_interval_hours }} />

      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (canEdit && !busy && dir.trim() !== s.backup_subdir) save("backup_subdir", dir);
        }}
        className="border-t border-slate-200 px-5 py-3"
      >
        <div className="flex items-center gap-3">
          <label htmlFor="bk-dir" className="w-24 shrink-0 text-sm font-medium text-slate-800">{t("dir")}</label>
          <code className="shrink-0 font-mono text-sm text-slate-500">{BASE_VAR}/</code>
          <input
            id="bk-dir"
            type="text"
            value={dir}
            placeholder={t("dirPlaceholder")}
            maxLength={160}
            spellCheck={false}
            autoComplete="off"
            disabled={!canEdit || busy}
            onChange={(e) => setDir(e.target.value)}
            aria-describedby="bk-dir-why"
            className="min-w-0 flex-1 rounded border border-slate-300 bg-white px-3 py-2 font-mono text-sm outline-none focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20 disabled:bg-slate-100 disabled:text-slate-500"
          />
          {canEdit && (
            <button type="submit" disabled={busy || dir.trim() === s.backup_subdir} className="shrink-0 rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
              {tc("save")}
            </button>
          )}
        </div>
        {/* 지금 설정으로 저장될 곳 미리보기 — 입력하는 대로 바뀐다. 서버의 절대 경로 대신 설정 변수 이름으로 적는다
            (백업 기본 폴더 = WIKI_BACKUP_DIR. 따로 정하지 않았으면 WIKI_DATA_DIR/backups — backend/app/config.py) */}
        <p className="mt-2 rounded bg-slate-50 px-3 py-2 text-sm text-slate-700">
          {t.rich(status?.base_in_data != null ? "dirPreviewData" : "dirPreview", {
            path: BASE_VAR + (sub ? `/${sub}` : ""),
            data: `$WIKI_DATA_DIR/${status?.base_in_data ?? ""}` + (sub ? `/${sub}` : ""),
            code: (c) => <code className="font-mono">{c}</code>,
          })}
        </p>
        <div id="bk-dir-why" className="mt-2 text-xs text-slate-500">
          <p>{t("dirDesc")}</p>
          <button type="button" onClick={() => setWhyOpen(true)} className="mt-2 rounded border border-slate-300 px-2.5 py-1 text-xs text-slate-700 hover:bg-slate-50">
            {t("dirWhyButton")}
          </button>
          <p className="mt-2">{t("dirMove")}</p>
        </div>
      </form>
      <StatusLine label={t("dir")} on at={s.updated_at?.backup_subdir} def={`${BASE_VAR}/`}
        value={{ text: `${BASE_VAR}/${s.backup_subdir}`, isDefault: s.backup_subdir === "" }} />

      <form onSubmit={submitDays} className="flex items-center gap-3 border-t border-slate-200 px-5 py-3">
        <label htmlFor="bk-days" className="w-24 shrink-0 text-sm font-medium text-slate-800">{t("retention")}</label>
        <input
          id="bk-days"
          type="number"
          inputMode="numeric"
          min={lo}
          max={hi}
          step={1}
          value={days}
          disabled={!canEdit || busy}
          onChange={(e) => setDays(e.target.value)}
          className="w-28 rounded border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20 disabled:bg-slate-100 disabled:text-slate-500"
        />
        <span className="text-sm text-slate-600">{t("daysUnit", { min: lo, max: hi })}</span>
        {canEdit && (
          <button type="submit" disabled={busy || days === s.backup_retention_days} className="shrink-0 rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
            {tc("save")}
          </button>
        )}
      </form>
      <StatusLine label={t("retention")} on at={s.updated_at?.backup_retention_days} def={s.defaults?.backup_retention_days && t("days", { n: Number(s.defaults.backup_retention_days) })}
        value={{ text: t("days", { n: Number(s.backup_retention_days) }), isDefault: s.defaults?.backup_retention_days === s.backup_retention_days }} />

      <div className="flex items-start gap-4 border-t border-slate-200 px-5 py-3">
        <div className="min-w-0 flex-1">
          <h3 id="bk-prune" className="text-sm font-medium text-slate-800">{t("prune")}</h3>
          <p className="mt-1 text-xs text-slate-500">{t("pruneDesc", { days: Number(s.backup_retention_days) })}</p>
          {!prune && <p className="mt-2 rounded border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900">{t("pruneOffWarn")}</p>}
        </div>
        <Switch on={prune} labelledBy="bk-prune" disabled={busy || !canEdit}
          onChange={() => (prune ? save("backup_auto_prune", "off") : guarded("backup_auto_prune", "on", Number(s.backup_retention_days)))} />
      </div>
      <StatusLine label={t("prune")} on={prune} at={s.updated_at?.backup_auto_prune} def={s.defaults?.backup_auto_prune} />

      {whyOpen && (
        <Modal title={t("dirWhyTitle")} onClose={() => setWhyOpen(false)}>
          <ul className="list-disc space-y-2 pl-5 text-sm leading-6 text-slate-700">
            <li>{t("dirWhy1")}</li>
            <li>{t("dirWhy2")}</li>
            <li>{t("dirWhy3")}</li>
            <li>{t("dirWhy4")}</li>
          </ul>
        </Modal>
      )}
      {confirm && (
        <ConfirmDialog
          title={t("confirmTitle")}
          confirmLabel={t("confirmLabel")}
          danger
          busy={busy}
          onCancel={() => setConfirm(null)}
          onConfirm={() => save(confirm.key, confirm.value)}
        >
          {t("confirmBody", { count: confirm.backups, days: confirm.days })}
        </ConfirmDialog>
      )}
    </section>
  );
}

// 계정 보안 정책 (2026-12-03 요청자 지시) — 비밀번호 변경 안내(FR-171) · 장기 미사용 표시(FR-86-1) · 자동 잠금(FR-86-2) 기간.
// 최고 관리자만 바꾼다 (서버도 막는다). 잠금 기간을 줄이면 바로 잠길 사람 수를 먼저 보여 주고 확인을 받는다
const POLICY_ROWS: { key: PolicyKey; name: "password" | "inactive" | "dormant"; desc: "passwordDesc" | "inactiveDesc" | "dormantDesc" }[] = [
  { key: "password_remind_days", name: "password", desc: "passwordDesc" },
  { key: "inactive_days", name: "inactive", desc: "inactiveDesc" },
  { key: "dormant_lock_days", name: "dormant", desc: "dormantDesc" },
];

function AccountPolicySection({ s, p, canEdit, onSaved }: { s: Settings; p: AccountPolicy; canEdit: boolean; onSaved: (s: Settings) => void }) {
  const t = useTranslations("settings.system.accountPolicy");
  const ts = useTranslations("settings.system");
  const tc = useTranslations("common");
  const [values, setValues] = useState<Record<PolicyKey, string>>(() => ({
    password_remind_days: String(p.password_remind_days), inactive_days: String(p.inactive_days), dormant_lock_days: String(p.dormant_lock_days),
  }));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState<{ days: number; users: number } | null>(null);

  async function save(key: PolicyKey, n: number) {
    setBusy(true);
    setError(null);
    try {
      const next = await api<Settings>(`/api/admin/settings/${key}`, { method: "PUT", body: { value: String(n) } });
      onSaved(next);
      if (next.account_policy) setValues((v) => ({ ...v, [key]: String(next.account_policy![key]) }));
      setConfirm(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : ts("changeFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function submit(key: PolicyKey) {
    const [lo, hi] = p.ranges[key];
    const raw = values[key];
    const n = Number(raw);
    if (!/^\d+$/.test(raw) || n < lo || n > hi) return setError(t("invalid", { min: lo, max: hi }));
    if (n === p[key]) return;
    if (key === "dormant_lock_days" && n < p[key]) {
      // 줄이면 바로 잠길 사람이 생길 수 있다 — 수를 먼저 보여 준다
      setBusy(true);
      setError(null);
      try {
        const r = await api<{ days: number; users: number }>(`/api/admin/settings/dormant_lock_days/impact?days=${n}`, { fresh: true });
        if (r.users > 0) return setConfirm(r);
      } catch (e) {
        return setError(e instanceof ApiError ? e.message : ts("changeFailed"));
      } finally {
        setBusy(false);
      }
    }
    save(key, n);
  }

  return (
    <section className="rounded-lg border border-slate-200" aria-labelledby="ap-title">
      <div className="p-5">
        <h2 id="ap-title" className="font-semibold text-slate-900">{t("title")}</h2>
        <p className="mt-1 text-sm text-slate-600">{t("intro")}</p>
        {error && <p role="alert" className="mt-3 rounded bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
        <table className="mt-3 w-full text-sm">
          <thead>
            <tr className="border-b border-slate-200 text-left text-xs text-slate-500">
              <th scope="col" className="py-1.5 pr-3 font-medium">{t("colName")}</th>
              <th scope="col" className="py-1.5 pr-3 font-medium">{t("colValue")}</th>
              <th scope="col" className="py-1.5 font-medium">{t("colDesc")}</th>
            </tr>
          </thead>
          <tbody>
            {POLICY_ROWS.map((r) => {
              const [lo, hi] = p.ranges[r.key];
              const id = `ap-${r.key}`;
              return (
                <tr key={r.key} className="border-b border-slate-100 align-top last:border-b-0">
                  <td className="whitespace-nowrap py-2.5 pr-3 font-medium text-slate-800">
                    <label htmlFor={id}>{t(r.name)}</label>
                  </td>
                  <td className="whitespace-nowrap py-2 pr-3">
                    <form
                      className="flex items-center gap-1.5"
                      onSubmit={(e) => {
                        e.preventDefault();
                        if (canEdit && !busy) submit(r.key);
                      }}
                    >
                      <input
                        id={id}
                        type="number"
                        inputMode="numeric"
                        min={lo}
                        max={hi}
                        step={1}
                        value={values[r.key]}
                        disabled={!canEdit || busy}
                        onChange={(e) => (setValues((v) => ({ ...v, [r.key]: e.target.value })), setError(null))}
                        className="w-20 rounded border border-slate-300 bg-white px-2 py-1 text-sm tabular-nums outline-none focus:border-blue-600 disabled:bg-slate-100 disabled:text-slate-600"
                      />
                      <span className="text-slate-600">{t("daysUnit")}</span>
                      {canEdit && (
                        <button type="submit" disabled={busy || values[r.key] === String(p[r.key])} className="rounded bg-blue-700 px-2.5 py-1 text-xs font-semibold text-white hover:bg-blue-800 disabled:opacity-40">
                          {tc("save")}
                        </button>
                      )}
                    </form>
                    <p className="mt-1 flex items-center gap-1.5 text-[11px] text-slate-500">
                      <span>{t("range", { min: lo, max: hi })}</span>
                      <span className="rounded bg-slate-100 px-1.5 py-px font-medium text-slate-600">{t("defaultBadge", { def: s.defaults?.[r.key] ?? "" })}</span>
                    </p>
                  </td>
                  <td className="py-2.5 text-slate-600">{t(r.desc)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        <ul className="mt-3 list-disc space-y-0.5 pl-5 text-xs text-slate-500">
          <li>{t("note1")}</li>
          <li>{t("note2")}</li>
          <li>{t("note3")}</li>
          <li>{canEdit ? ts("primaryOnly") : ts("primaryOnlyViewOnly")}</li>
        </ul>
      </div>
      {confirm && (
        <ConfirmDialog
          title={t("lockConfirmTitle")}
          confirmLabel={t("lockConfirm")}
          danger
          busy={busy}
          onConfirm={() => save("dormant_lock_days", confirm.days)}
          onCancel={() => setConfirm(null)}
        >
          {t("lockConfirmBody", { days: confirm.days, n: confirm.users })}
        </ConfirmDialog>
      )}
    </section>
  );
}
