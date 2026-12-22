"use client";

import { TransferDialog, type TransferState } from "@/components/TransferDialog";
import { readTextInChunks } from "@/lib/chunkRead";
import { BRAND_LOGO_URL, useBranding } from "@/lib/branding";
import { createContext, useCallback, useContext, useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import { usePathname, useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { api, ApiError, type Me } from "@/lib/api";
import { ProjectAvatar } from "@/components/ProjectAvatar";
import { BarChart3, CalendarRange, ChevronDown, Database, Download, Files, Lock, MapPin, ScrollText, Search, Settings, ShieldAlert, SlidersHorizontal, Trash2, Users } from "lucide-react";
import { ExportDialog } from "@/components/ExportDialog";
import { StarButton } from "@/components/StarButton";
import { SpacesMenu } from "@/components/SpacesMenu";
import { buildTree, type ProjectSummary, type TreeNode, type TreeRow } from "@/lib/types";
import { PageTree } from "@/components/PageTree";
import { HTML_MAX_BYTES, IMPORT_ACCEPT, MD_MAX_BYTES, fileToDoc, importKind, stashMdImport, stripImportExt, uploadImported, type Imported } from "@/lib/mdImport";
import { ContentSection } from "@/components/ContentSection";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { SessionTimer } from "@/components/SessionTimer";
import { ManageProjectDialog } from "@/components/ProjectDialog";
import { MainNavItems } from "@/components/MainNav";
import { SidebarToggle, useSidebarCollapsed, useSidebarPresent } from "@/components/SidebarToggle";
import { TimelineSection } from "@/components/TimelineSection";
import { RecentLogins } from "@/components/RecentLogins";
import { PasswordReminder } from "@/components/PasswordReminder";
import { ResetViewsNotice } from "@/components/ResetViewsNotice";
import { BreachNoticeBanner } from "@/components/BreachNotice";
import { TimelineNameDialog, type TimelineListResponse, type TimelineSummary } from "@/components/TimelineNameDialog";

// 로그인 뒤 화면의 공통 틀 — 상단바 · 좌측 트리 · 본문 (docs/design/06 §3)

type Shell = {
  me: Me;
  /** 모든 프로젝트의 페이지 (링크 · 하위 페이지 블록 · 내보내기가 쓴다) */
  rows: TreeRow[];
  /** 지금 프로젝트의 페이지만 */
  projectRows: TreeRow[];
  /** 지금 프로젝트의 트리 */
  tree: TreeNode[];
  projects: ProjectSummary[];
  canAdminProjects: boolean;
  reloadProjects: () => Promise<void>;
  /** 지금 보고 있는 프로젝트. 프로젝트 선택 화면 · 아직 고르지 않았으면 null */
  projectId: number | null;
  /** 트리를 한 번이라도 받아 왔는가 */
  treeLoaded: boolean;
  reloadTree: () => Promise<void>;
  /** 저장 안 한 편집이 있으면 확인을 받고 이동한다 (FR-25) */
  navigate: (href: string) => void;
  setDirty: (dirty: boolean) => void;
  openNewPage: (parent: { id: number; title: string } | null) => void;
  /** 업로드 페이지 (FR-162) — md · html 파일을 고르면 새 페이지 팝업(제목 미리 채움) → 편집 화면에 내용을 넣고 저장을 기다린다 */
  openMdImport: (parent: { id: number; title: string } | null) => void;
  /** 지금 스페이스가 남의 개인 스페이스 — primary-owner 가 읽기만 하는 중 (FR-145) */
  readOnlySpace: boolean;
  /** 지금 스페이스의 타임라인 (FR-170) — 왼쪽 메뉴 · 타임라인 화면이 함께 쓴다 */
  timelines: TimelineSummary[];
  /** '곧 시작' 으로 세는 날 수 (서버 policy.TIMELINE_UPCOMING_DAYS) */
  upcomingDays: number;
  reloadTimelines: () => Promise<void>;
  /** 새 타임라인 팝업 — parent 를 주면 그 아래에 만든다 (하위 타임라인, 2026-12-03) */
  openNewTimeline: (parent?: { id: number; name: string }) => void;
};

const ShellContext = createContext<Shell | null>(null);

export function useShell(): Shell {
  const ctx = useContext(ShellContext);
  if (!ctx) throw new Error("useShell outside WikiShell");
  return ctx;
}

const WIDTH_KEY = "wiki.sidebar.width";

function readWidth(): number {
  if (typeof window === "undefined") return 280; // 서버 렌더링 중에는 브라우저 저장소가 없다
  try {
    const v = Number(localStorage.getItem(WIDTH_KEY));
    return v >= 180 && v <= 600 ? v : 280;
  } catch {
    return 280;
  }
}

function MenuButton({ onClick, children }: { onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="rounded px-2 py-1 text-sm text-slate-700 hover:bg-slate-100 hover:text-slate-900"
    >
      {children}
    </button>
  );
}

// 앱 아이콘 — 브라우저 탭 아이콘(public/icon.svg)과 같은 그림. 외부 파일을 부르지 않게 그대로 그린다
const AppIcon = () => (
  <svg viewBox="0 0 64 64" width="24" height="24" aria-hidden className="shrink-0">
    <rect width="64" height="64" rx="14" fill="#1d4ed8" />
    <polyline points="14,20 23,45 32,26 41,45 50,20" fill="none" stroke="#ffffff" strokeWidth="7" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

const Divider = () => <span className="h-5 w-px bg-slate-200" aria-hidden />;

const ROLES = ["primary-owner", "owner", "member"] as const;

// 로그인 정보 상자(이름 + 자동 로그아웃 시간) 전체를 누르면 여는 메뉴 — 내 설정(언어) · 비밀번호 변경 · 디바이스 관리 · 내 휴지통 · 로그아웃. 바깥을 누르거나 Esc 로 닫힌다
function UserMenu({ me, timer, onSettings, onPassword, onDevices, onTrash, onLogout }: { me: Me; timer: ReactNode; onSettings: () => void; onPassword: () => void; onDevices: () => void; onTrash: () => void; onLogout: () => void }) {
  const t = useTranslations("shell");
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const outside = (e: MouseEvent) => {
      if (!box.current?.contains(e.target as Node)) setOpen(false);
    };
    const esc = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setOpen(false);
      button.current?.focus();
    };
    document.addEventListener("mousedown", outside);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", outside);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);

  const item = "block w-full px-4 py-2 text-left text-sm hover:bg-slate-100";
  return (
    <div ref={box} className="relative">
      <button
        ref={button}
        type="button"
        data-testid="me"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={t("userMenu.buttonLabel", { name: me.display_name })}
        onClick={() => setOpen((v) => !v)}
        className={`flex items-center gap-2 rounded-md border px-2.5 py-1 text-xs text-slate-600 hover:border-slate-300 hover:bg-slate-100 ${open ? "border-slate-300 bg-slate-100" : "border-slate-200 bg-slate-50"}`}
      >
        <span className="flex items-center gap-1 font-semibold text-slate-800">
          {me.display_name}
          <span aria-hidden className="text-[10px] text-slate-500">▾</span>
        </span>
        <span className="h-3 w-px bg-slate-300" aria-hidden />
        {timer}
      </button>
      {open && (
        <div role="menu" aria-label={t("userMenu.title")} className="absolute right-0 top-full z-30 mt-2 w-72 overflow-hidden rounded-md border border-slate-200 bg-white py-1 shadow-lg">
          <div className="border-b border-slate-100 px-4 pb-2 pt-1">
            <p className="text-sm font-semibold text-slate-900">{me.display_name}</p>
            <p className="text-xs text-slate-500">
              {me.login_id} · {(ROLES as readonly string[]).includes(me.role) ? t(`roles.${me.role as (typeof ROLES)[number]}`) : me.role}
            </p>
          </div>
          {/* 직전 · 전전 로그인 (2026-12-03) — 그 아래 구분선, 그다음 메뉴 */}
          <RecentLogins />
          <div role="separator" className="my-1 border-t border-slate-200" />
          <button role="menuitem" type="button" className={`${item} text-slate-700`} onClick={() => (setOpen(false), onSettings())}>
            {t("userMenu.settings")}
          </button>
          <button role="menuitem" type="button" className={`${item} text-slate-700`} onClick={() => (setOpen(false), onPassword())}>
            {t("userMenu.password")}
          </button>
          <button role="menuitem" type="button" className={`${item} text-slate-700`} onClick={() => (setOpen(false), onDevices())}>
            {t("userMenu.devices")}
          </button>
          <button role="menuitem" type="button" className={`${item} text-slate-700`} onClick={() => (setOpen(false), onTrash())}>
            {t("userMenu.trash")}
          </button>
          <button role="menuitem" type="button" className={`${item} border-t border-slate-100 text-red-700`} onClick={() => (setOpen(false), onLogout())}>
            {t("userMenu.logout")}
          </button>
        </div>
      )}
    </div>
  );
}

// 관리 메뉴 (owner 이상) — 사용자 관리 · 휴지통 · 감사 로그 · 데이터를 눌러서 펼치는 메뉴 하나로 묶는다.
// 아이디 메뉴와 같은 방식: 바깥을 누르거나 Esc 면 닫힌다
// 이름 · 설명 문구는 messages/*/shell.json adminMenu.items.<key>
const ADMIN_ITEMS = [
  { href: "/admin/users", key: "users", icon: Users },
  { href: "/admin/trash", key: "trash", icon: Trash2 },
  { href: "/admin/files", key: "files", icon: Files }, // 파일 관리 (FR-167)
  { href: "/admin/audit", key: "audit", icon: ScrollText },
  { href: "/admin/data", key: "data", icon: Database },
  { href: "/admin/dashboard", key: "dashboard", icon: BarChart3 }, // 대시보드 — DAU · MAU (2026-12-01)
  { href: "/admin/ip-location", key: "ipLocation", icon: MapPin }, // IP 위치 데이터 — 관리자만 (2026-11-30 계정 메뉴에서 옮김)
  { href: "/admin/breach-notices", key: "breachNotices", icon: ShieldAlert }, // 개인정보 유출 안내 게시 (2026-12-07)
  { href: "/admin/system", key: "system", icon: SlidersHorizontal },
] as const;

function AdminMenu({ active, onGo, primary }: { active: boolean; onGo: (href: string) => void; primary: boolean }) {
  const t = useTranslations("shell");
  const [open, setOpen] = useState(false);
  // 처리를 기다리는 회원가입 요청 수 (FR-87) — 승인하는 최고 관리자에게만. 메뉴를 열 때 · 요청을 처리했을 때 다시 센다
  const [signups, setSignups] = useState(0);
  useEffect(() => {
    if (!primary) return;
    const count = () =>
      api<{ pending: number }>("/api/admin/signup-requests/count", { fresh: true })
        .then((r) => setSignups(r.pending))
        .catch(() => {});
    count();
    window.addEventListener("wiki:signup-requests", count);
    return () => window.removeEventListener("wiki:signup-requests", count);
  }, [primary, open]);
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const pathname = usePathname();

  useEffect(() => {
    if (!open) return;
    const outside = (e: MouseEvent) => {
      if (!box.current?.contains(e.target as Node)) setOpen(false);
    };
    const esc = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setOpen(false);
      button.current?.focus();
    };
    document.addEventListener("mousedown", outside);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", outside);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);

  return (
    <div ref={box} className="relative">
      <button
        ref={button}
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className={`flex items-center gap-1.5 rounded px-2 py-1 text-sm hover:bg-slate-100 hover:text-slate-900 ${open || active ? "bg-slate-100 text-slate-900" : "text-slate-700"}`}
      >
        <Settings size={15} strokeWidth={2.25} aria-hidden />
        {t("adminMenu.title")}
        {signups > 0 && (
          <span className="rounded-full bg-red-600 px-1.5 text-[11px] font-bold leading-4 text-white" aria-label={t("adminMenu.signupsLabel", { count: signups })} title={t("adminMenu.signupsTitle", { count: signups })}>
            {signups}
          </span>
        )}
        <ChevronDown size={14} strokeWidth={2.25} aria-hidden className={`transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <div role="menu" aria-label={t("adminMenu.title")} className="absolute left-0 top-full z-30 mt-2 w-[276px] overflow-hidden rounded-md border border-slate-200 bg-white py-1 shadow-lg">
          <p className="border-b border-slate-100 px-4 pb-2 pt-1 text-xs text-slate-500">{t("adminMenu.heading")}</p>
          {ADMIN_ITEMS.map(({ href, key, icon: Icon }) => {
            const on = pathname.startsWith(href);
            return (
              <button
                key={href}
                role="menuitem"
                type="button"
                aria-current={on ? "page" : undefined}
                onClick={() => (setOpen(false), onGo(href))}
                className={`flex w-full items-start gap-3 px-4 py-2 text-left hover:bg-slate-100 ${on ? "bg-blue-50" : ""}`}
              >
                <Icon size={16} strokeWidth={2.25} aria-hidden className={`mt-0.5 shrink-0 ${on ? "text-blue-700" : "text-slate-500"}`} />
                <span className="min-w-0">
                  <span className={`block text-sm ${on ? "font-semibold text-blue-900" : "text-slate-800"}`}>
                    {t(`adminMenu.items.${key}.label`)}
                    {href === "/admin/users" && signups > 0 && <span className="ml-2 rounded-full bg-red-600 px-1.5 text-[11px] font-bold text-white">{t("adminMenu.signupsBadge", { count: signups })}</span>}
                  </span>
                  <span className="block text-xs text-slate-500">{t(`adminMenu.items.${key}.desc`)}</span>
                </span>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

// 주소로 지금 프로젝트를 정한다 — /projects/N 이면 N, /pages/N… 이면 그 페이지의 프로젝트
function projectFromPath(path: string, rows: TreeRow[]): number | null {
  const p = /^\/projects\/(\d+)/.exec(path);
  if (p) return Number(p[1]);
  const g = /^\/pages\/(\d+)/.exec(path);
  if (g) return rows.find((r) => r.id === Number(g[1]))?.project_id ?? null;
  return null;
}

export function WikiShell({ children }: { children: ReactNode }) {
  const t = useTranslations("shell");
  const tc = useTranslations("common");
  const locale = useLocale();
  // 새 페이지의 처음 제목 — 편집 화면에서 고친다 (FR-160-1). 지금 화면 언어로
  const NEW_PAGE_TITLE = t("newPageTitle");
  const router = useRouter();
  const pathname = usePathname();
  const brand = useBranding(); // 상단 로고 · 회사 이름 (FR-164). 없으면 기본 W 아이콘 · '위키'
  const [brandLogoBroken, setBrandLogoBroken] = useState(false);
  const [me, setMe] = useState<Me | null>(null);
  const [rows, setRows] = useState<TreeRow[]>([]);
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [canAdminProjects, setCanAdminProjects] = useState(false);
  const [lastProject, setLastProject] = useState<number | null>(null);
  const [treeLoaded, setTreeLoaded] = useState(false);
  // 새 페이지 · 업로드 페이지 — 제목 팝업 없이 바로 만들고 편집 화면으로 (FR-160-1, 2026-11-25 요청자 지시).
  // 제목은 편집 화면에서 고친다. 스페이스 안에 같은 제목이 있으면(D-38) 뒤에 ' (2)' · ' (3)' … 을 붙여 다시 만든다
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  // 업로드 페이지 — 파일을 고를 자리(부모)와, 고른 파일을 바꾼 결과 (새 페이지 팝업에 넘긴다)
  const mdInputId = useId();
  const [mdParent, setMdParent] = useState<{ id: number; title: string } | null>(null);
  type MdResult = { parent: { id: number; title: string } | null; imported: Imported; title: string; fileName: string };
  const openMdImport = useCallback((p: { id: number; title: string } | null) => {
    setMdParent(p);
    const input = document.getElementById(mdInputId) as HTMLInputElement | null;
    if (input) {
      input.value = ""; // 같은 파일을 다시 골라도 change 가 오게
      input.click();
    }
  }, [mdInputId]);
  // 진행 팝업 (FR-162-1) — 파일을 조각으로 읽고(서버로 보내지 않는다) 변환한 뒤, 끝나면 1초 뒤 닫히고 새 페이지 팝업으로 간다
  const [mdTransfer, setMdTransfer] = useState<{ fileName: string; state: TransferState } | null>(null);
  const mdAbort = useRef<AbortController | null>(null);
  const mdResult = useRef<MdResult | null>(null); // 변환 결과 — 팝업이 닫힐 때 새 페이지 팝업으로 넘긴다
  async function onMdPicked(f: File | undefined) {
    if (!f) return;
    const fail = (message: string, loaded?: number) => setMdTransfer({ fileName: f.name, state: { status: "error", message, loaded, total: f.size } });
    const kind = importKind(f.name);
    if (!kind) return fail(t("md.pickMd"));
    const maxBytes = kind === "md" ? MD_MAX_BYTES : HTML_MAX_BYTES;
    if (f.size > maxBytes) return fail(t("md.tooLarge", { max: Math.round(maxBytes / 1024).toLocaleString(locale) }));
    const ctl = new AbortController();
    mdAbort.current = ctl;
    mdResult.current = null;
    const parent = mdParent;
    setMdTransfer({ fileName: f.name, state: { status: "running", phase: t("md.reading"), loaded: 0, total: f.size } });
    try {
      const text = await readTextInChunks(f, (loaded, total) => {
        if (!ctl.signal.aborted) setMdTransfer({ fileName: f.name, state: { status: "running", phase: t("md.reading"), loaded, total } });
      }, ctl.signal);
      setMdTransfer({ fileName: f.name, state: { status: "running", phase: t("md.converting"), loaded: f.size, total: f.size } });
      await new Promise((r) => setTimeout(r, 0)); // '변환 중' 을 한 번 그린 뒤 변환한다
      const imported = fileToDoc(kind, text);
      if (ctl.signal.aborted) return;
      const result = { parent, imported, title: (imported.title ?? stripImportExt(f.name)).slice(0, 200), fileName: f.name };
      mdResult.current = result;
      setMdTransfer({ fileName: f.name, state: { status: "done", loaded: f.size, total: f.size, message: t("md.done") } });
    } catch (e) {
      if (ctl.signal.aborted || (e instanceof DOMException && e.name === "AbortError")) return;
      fail(t("md.readFailed"));
    }
  }
  const [pendingHref, setPendingHref] = useState<string | null>(null);
  const [width, setWidth] = useState(readWidth);
  const [sidebarCollapsed, toggleSidebar] = useSidebarCollapsed();
  const homeNavPresent = useSidebarPresent();
  const [dirty, setDirty] = useState(false);
  const [managing, setManaging] = useState(false);
  const [exportingSpace, setExportingSpace] = useState(false); // 전달용 내보내기 — 스페이스 전체
  const [timelines, setTimelines] = useState<{ projectId: number; list: TimelineSummary[]; canCreate: boolean; depthMax: number; upcomingDays: number } | null>(null);
  // 새 타임라인 팝업 — parent 가 있으면 그 아래에 만든다
  const [creatingTimeline, setCreatingTimeline] = useState<{ parent: { id: number; name: string } | null } | null>(null);

  const reloadTree = useCallback(async () => {
    setRows(await api<TreeRow[]>("/api/pages/tree"));
    setTreeLoaded(true);
  }, []);

  const reloadProjects = useCallback(async () => {
    const r = await api<{ projects: ProjectSummary[]; can_admin: boolean }>("/api/projects", { fresh: true }); // 바꾼 직후 부른다
    setProjects(r.projects);
    setCanAdminProjects(r.can_admin);
  }, []);

  // 관리 화면 · 검색으로 가도 마지막으로 본 프로젝트를 사이드바에 둔다. 첫 화면(최근 · 스페이스 목록)에서는 비운다
  const isHome = pathname === "/" || pathname === "/spaces" || pathname === "/spaces/mine";
  const fromPath = isHome ? null : projectFromPath(pathname, rows);
  if (fromPath !== null && fromPath !== lastProject) setLastProject(fromPath);
  if (isHome && lastProject !== null) setLastProject(null);
  const projectId = fromPath ?? (isHome ? null : lastProject);

  // 스페이스에 들어가면(스페이스 첫 화면 · 그 안의 페이지) 마지막으로 들어간 때를 남긴다 — 팝업의 최근 스페이스 (FR-142)
  useEffect(() => {
    if (fromPath === null) return;
    api<{ visited_at: string }>(`/api/projects/${fromPath}/visit`, { method: "PUT" })
      .then((r) => setProjects((ps) => ps.map((p) => (p.id === fromPath ? { ...p, visited_at: r.visited_at } : p))))
      .catch(() => {});
  }, [fromPath]);
  const projectRows = useMemo(() => rows.filter((r) => r.project_id === projectId), [rows, projectId]);

  // 타임라인 목록 (FR-170) — 스페이스가 바뀌면 다시 받는다
  const reloadTimelines = useCallback(async () => {
    if (projectId === null) return;
    const r = await api<TimelineListResponse>(`/api/projects/${projectId}/timelines`, { fresh: true });
    setTimelines({ projectId, list: r.timelines, canCreate: r.can_create, depthMax: r.depth_max, upcomingDays: r.upcoming_days });
  }, [projectId]);
  useEffect(() => {
    if (projectId === null) return;
    let alive = true;
    api<TimelineListResponse>(`/api/projects/${projectId}/timelines`)
      .then((r) => alive && setTimelines({ projectId, list: r.timelines, canCreate: r.can_create, depthMax: r.depth_max, upcomingDays: r.upcoming_days }))
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [projectId]);
  const timelineList = useMemo(() => (timelines && timelines.projectId === projectId ? timelines.list : []), [timelines, projectId]);
  const upcomingDays = timelines?.upcomingDays ?? 7;

  useEffect(() => {
    api<Me>("/api/auth/me")
      .then((m) => {
        if (m.must_change_password) {
          // 임시 비밀번호 — 로그인 화면의 변경 팝업으로 보낸다 (FR-64)
          const here = window.location.pathname + window.location.search;
          router.replace(`/login?change=1&next=${encodeURIComponent(here)}`);
        }
        else {
          setMe(m);
          reloadTree().catch(() => {});
          reloadProjects().catch(() => {});
        }
      })
      .catch(() => {});
  }, [router, reloadTree, reloadProjects]);

  const navigate = useCallback(
    (href: string) => {
      if (dirty) setPendingHref(href);
      else router.push(href);
    },
    [router, dirty],
  );

  const createPageNow = useCallback(async (parent: { id: number; title: string } | null, baseTitle: string, md?: { imported: Imported; fileName: string }) => {
    if (creating) return;
    if (!parent && projectId === null) return;
    setCreating(true);
    try {
      const base = baseTitle.trim().slice(0, 190) || NEW_PAGE_TITLE;
      let id: number | null = null;
      for (let n = 1; id === null; n++) {
        try {
          const r = await api<{ id: number }>("/api/pages", { method: "POST", body: { title: n === 1 ? base : `${base} (${n})`, parent_id: parent?.id ?? null, project_id: projectId } });
          id = r.id;
        } catch (e) {
          if (!(e instanceof ApiError && e.code === "DUPLICATE_TITLE") || n >= 100) throw e;
        }
      }
      if (md) stashMdImport(id, (await uploadImported(id, md.imported)).doc, md.fileName); // 파일 안에 든 그림은 새 페이지에 올린다
      await reloadTree();
      reloadProjects().catch(() => {});
      navigate(`/pages/${id}/edit`);
    } catch (e) {
      setCreateError(e instanceof ApiError ? e.message : t("createFailed"));
    } finally {
      setCreating(false);
    }
  }, [creating, projectId, reloadTree, reloadProjects, navigate, NEW_PAGE_TITLE, t]);
  const closeMdTransfer = useCallback((done: boolean) => {
    mdAbort.current?.abort(); // 진행 중에 닫으면 취소
    mdAbort.current = null;
    const result = mdResult.current;
    mdResult.current = null;
    setMdTransfer(null);
    if (done && result) createPageNow(result.parent, result.title, result);
  }, [createPageNow]);
  const readOnlySpace = projects.find((p) => p.id === projectId)?.personal?.mine === false;

  const shell = useMemo<Shell | null>(
    () =>
      me && {
        me,
        rows,
        projectRows,
        tree: buildTree(projectRows),
        projects,
        canAdminProjects,
        reloadProjects,
        projectId,
        treeLoaded,
        reloadTree,
        navigate,
        setDirty,
        openNewPage: (p) => createPageNow(p, NEW_PAGE_TITLE),
        openMdImport,
        readOnlySpace,
        timelines: timelineList,
        upcomingDays,
        reloadTimelines,
        openNewTimeline: (parent) => setCreatingTimeline({ parent: parent ?? null }),
      },
    [me, rows, projectRows, projects, canAdminProjects, reloadProjects, projectId, treeLoaded, reloadTree, navigate, setDirty, readOnlySpace, openMdImport, createPageNow, NEW_PAGE_TITLE, timelineList, upcomingDays, reloadTimelines],
  );

  function startResize(e: React.PointerEvent) {
    e.preventDefault();
    const startX = e.clientX;
    const startW = width;
    const move = (ev: PointerEvent) => setWidth(Math.min(600, Math.max(180, startW + ev.clientX - startX)));
    const up = (ev: PointerEvent) => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      try {
        localStorage.setItem(WIDTH_KEY, String(Math.min(600, Math.max(180, startW + ev.clientX - startX))));
      } catch {}
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  }

  async function logout() {
    await api("/api/auth/logout", { method: "POST" }).catch(() => {});
    router.replace("/login");
  }

  if (!me || !shell) return <div className="p-8 text-slate-500">{tc("loading")}</div>;

  const isAdmin = me.role !== "member";
  const current = projects.find((p) => p.id === projectId);
  const timelineActive = projectId !== null && pathname.startsWith(`/projects/${projectId}/timelines`);
  const activeTimeline = /^\/projects\/\d+\/timelines\/(\d+)/.exec(pathname);

  return (
    <ShellContext.Provider value={shell}>
      <div className="flex h-screen flex-col">
        <header className="flex h-12 shrink-0 items-center gap-3 border-b border-slate-200 bg-white px-4">
          {/* 왼쪽 메뉴 접기 · 펼치기 — 메뉴가 있는 화면에서만 (스페이스 사이드바 · 첫 화면 메뉴) */}
          {(projectId !== null || homeNavPresent) && <SidebarToggle collapsed={sidebarCollapsed} onToggle={toggleSidebar} />}
          <button type="button" onClick={() => navigate("/")} className="flex shrink-0 items-center gap-2 font-bold text-slate-900" title={t("header.home")}>
            {brand?.has_logo && !brandLogoBroken ? (
              // 회사 로고 (FR-164) — 서버가 주는 작은 그림 하나라 next/image 최적화가 필요 없다
              // eslint-disable-next-line @next/next/no-img-element
              <img src={BRAND_LOGO_URL} alt="" onError={() => setBrandLogoBroken(true)} className="h-6 w-auto max-w-[96px] shrink-0 object-contain" />
            ) : (
              <AppIcon />
            )}
            {brand?.name ? (
              <span>
                {t.rich("header.brandTitle", { name: brand.name, brand: (c) => <span className="brand-name mr-3">{c}</span> })}
              </span>
            ) : (
              tc("appTitle")
            )}
          </button>
          <form
            role="search"
            className="flex-1"
            onSubmit={(e) => {
              e.preventDefault();
              const q = String(new FormData(e.currentTarget).get("q") ?? "").trim();
              if (q) navigate(`/search?q=${encodeURIComponent(q)}`);
            }}
          >
            <div className="relative w-full max-w-sm">
              <Search size={15} strokeWidth={2.25} aria-hidden className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
              <input
                name="q"
                type="search"
                placeholder={t("header.search")}
                aria-label={t("header.search")}
                maxLength={100}
                className="w-full rounded border border-slate-300 bg-slate-50 py-1 pl-8 pr-3 text-sm outline-none placeholder:text-slate-400 focus:border-blue-600 focus:bg-white"
              />
            </div>
          </form>
          {/* 누르는 메뉴(버튼 모양)와 보기만 하는 정보(회색 상자)를 나눈다. 묶음 사이는 세로선.
              '스페이스' 는 모두에게, 관리 메뉴(사용자 관리 …) 바로 앞에 */}
          <nav className="flex items-center gap-1" aria-label={t("header.navGo")}>
            <SpacesMenu variant="header" />
          </nav>
          {/* 스페이스 | 관리 메뉴(owner 이상) | 사용자 | 도움말 — 권한이 다른 묶음 사이는 세로선 */}
          <Divider />
          {isAdmin && (
            <>
              <nav className="flex items-center gap-1" aria-label={t("adminMenu.title")}>
                <AdminMenu active={pathname.startsWith("/admin")} onGo={navigate} primary={me?.role === "primary-owner"} />
              </nav>
              <Divider />
            </>
          )}
          <UserMenu me={me} timer={<SessionTimer dirty={dirty} />} onSettings={() => navigate("/account/settings")} onPassword={() => navigate("/password")} onDevices={() => navigate("/account/devices")} onTrash={() => navigate("/account/trash")} onLogout={logout} />
          <Divider />
          <nav className="flex items-center gap-1" aria-label={t("header.navAccount")}>
            <MenuButton onClick={() => navigate("/help")}>{t("header.help")}</MenuButton>
          </nav>
        </header>
        {/* 게시 중인 개인정보 유출 안내 — 게시를 끝낼 때까지 모든 화면 위에 */}
        <BreachNoticeBanner variant="shell" />
        <div className="flex min-h-0 flex-1">
          {/* 사이드바는 프로젝트를 고른 뒤에만 — 선택 화면 · 아직 고르지 않은 채 연 도움말 · 관리 화면에는 두지 않는다 */}
          {projectId !== null && (
          <aside style={{ width: sidebarCollapsed ? 56 : width }} className="relative flex shrink-0 flex-col border-r border-slate-200 bg-white">
            {sidebarCollapsed ? (
              <>
                <nav aria-label={t("sidebar.mainNav")} className="border-b border-slate-200 px-2 pb-2 pt-2">
                  <MainNavItems collapsed />
                </nav>
                <div className="flex justify-center pt-3">
                  <button type="button" onClick={() => navigate(`/projects/${projectId}`)} title={current?.name} aria-label={t("sidebar.spaceHome", { name: current?.name ?? t("spaces.space") })} className="rounded hover:opacity-80">
                    <ProjectAvatar id={projectId} name={current?.name} avatar={current?.avatar} size="sm" />
                  </button>
                </div>
                <div className="flex justify-center pt-2">
                  <button
                    type="button"
                    onClick={() => navigate(`/projects/${projectId}/timelines`)}
                    title={t("sidebar.timeline")}
                    aria-label={t("sidebar.timelineLabel", { name: current?.name ?? t("spaces.space") })}
                    aria-current={timelineActive ? "page" : undefined}
                    className={`rounded p-1.5 ${timelineActive ? "bg-blue-50 text-blue-700" : "text-slate-500 hover:bg-slate-100 hover:text-slate-800"}`}
                  >
                    <CalendarRange size={18} strokeWidth={2.25} aria-hidden />
                  </button>
                </div>
              </>
            ) : (
            <>
                {/* 기본 메뉴 — 스페이스 안에서도 최근 · 스페이스 · 나만의 스페이스로 바로 간다 */}
                <nav aria-label={t("sidebar.mainNav")} className="border-b border-slate-200 bg-white px-2 pb-5 pt-2">
                  <MainNavItems />
                </nav>
                {/* 프로젝트 머리 — 트리(회색 바탕)와 떼어 흰 바탕 · 아래 선 · 큰 글자로. 이름 앞 네모는 고른 아바타 (FR-132) */}
                <div className="flex items-center gap-3 bg-white px-3 py-5">
                  <ProjectAvatar id={projectId} name={current?.name} avatar={current?.avatar} size="md" />
                  <div className="min-w-0 flex-1">
                    {/* 개인 스페이스만 이름 위에 알린다. 공개 스페이스는 이름만 (2026-11-24 요청자 지시) */}
                    {current?.personal && (
                      <p className="flex items-center gap-1 text-[11px] font-medium text-slate-500">
                        <Lock size={11} strokeWidth={2.5} aria-hidden />
                        {current.personal.mine ? t("sidebar.personalMine") : t("sidebar.personalOther")}
                      </p>
                    )}
                    <button
                      type="button"
                      onClick={() => navigate(`/projects/${projectId}`)}
                      className="block max-w-full truncate text-left text-base font-bold leading-tight text-slate-900 hover:text-blue-700"
                      title={current?.name}
                    >
                      {current?.name ?? "…"}
                    </button>
                  </div>
                  {current && <StarButton id={current.id} name={current.name} starred={current.starred} />}
                  {/* 전달용 내보내기 (HTML · Word · PDF) — 볼 수 있는 사람 누구나. 백업 · 이전은 관리 > 데이터 관리 */}
                  {current && (
                    <button
                      type="button"
                      onClick={() => setExportingSpace(true)}
                      title={t("sidebar.exportTitle")}
                      aria-label={t("sidebar.exportLabel", { name: current.name })}
                      className="shrink-0 rounded p-1 text-slate-500 hover:bg-slate-100 hover:text-slate-800"
                    >
                      <Download size={16} aria-hidden />
                    </button>
                  )}
                  {/* 관리 팝업은 관리자 기능이라 관리자에게만. 프로젝트를 바꿀 때는 상단 메뉴 '프로젝트' */}
                  {current?.can_admin && (
                    <button
                      type="button"
                      onClick={() => setManaging(true)}
                      aria-label={t("sidebar.manageLabel", { name: current?.name ?? t("spaces.space") })}
                      className="shrink-0 rounded border border-slate-200 px-2 py-1 text-xs text-slate-600 hover:bg-slate-100"
                    >
                      {t("sidebar.manage")}
                    </button>
                  )}
                </div>
                {readOnlySpace && (
                  <div className="px-3 pb-1">
                    <p className="rounded bg-amber-50 px-3 py-2 text-xs leading-relaxed text-amber-900">
                      {t("sidebar.readOnly")}
                    </p>
                  </div>
                )}
                {/* 타임라인 묶음 (FR-170) — 페이지가 아닌 스페이스 기능. 여러 개를 만들어 나눠 관리한다 */}
                <TimelineSection
                  timelines={timelineList}
                  activeId={activeTimeline ? Number(activeTimeline[1]) : null}
                  canCreate={!readOnlySpace && (timelines?.canCreate ?? false)}
                  onOpen={(id) => navigate(`/projects/${projectId}/timelines/${id}`)}
                  depthMax={timelines?.depthMax ?? 1}
                  upcomingDays={upcomingDays}
                  onCreate={(parent) => setCreatingTimeline({ parent: parent ?? null })}
                />
                {/* 콘텐츠 묶음 (FR-160) — 페이지 트리를 안에 두고, 오른쪽 '+' 메뉴에서 새 페이지를 만든다 */}
                <ContentSection canCreate={!readOnlySpace} onNewPage={() => createPageNow(null, NEW_PAGE_TITLE)} onMdUpload={() => openMdImport(null)}>
                  <PageTree />
                </ContentSection>
            </>
            )}
            {!sidebarCollapsed && (
              <div
                role="separator"
                aria-orientation="vertical"
                aria-label={t("sidebar.resize")}
                onPointerDown={startResize}
                className="absolute inset-y-0 -right-1 w-2 cursor-col-resize hover:bg-blue-200/50"
              />
            )}
          </aside>
          )}
          <main className="min-w-0 flex-1 overflow-auto bg-white">{children}</main>
        </div>
      </div>

      <input id={mdInputId} type="file" accept={IMPORT_ACCEPT} hidden aria-hidden tabIndex={-1} onChange={(e) => onMdPicked(e.target.files?.[0])} />
      {mdTransfer && <TransferDialog kind="upload" fileName={mdTransfer.fileName} state={mdTransfer.state} onClose={closeMdTransfer} />}
      {createError && (
        <ConfirmDialog title={t("createMenu.newPage")} confirmLabel={tc("confirm")} onConfirm={() => setCreateError(null)} onCancel={() => setCreateError(null)}>
          {createError}
        </ConfirmDialog>
      )}
      {exportingSpace && current && me && (
        <ExportDialog
          scope={{ kind: "space", projectId: current.id, name: current.name }}
          rows={rows}
          timelines={timelineList}
          exporter={me.display_name}
          onClose={() => setExportingSpace(false)}
        />
      )}
      {/* 관리자 임시 비밀번호 발급 뒤 내 개인 스페이스가 열린 기록 (보안 점검 2차 F17) — 비밀번호 변경 화면에서는 띄우지 않는다 */}
      {pathname !== "/password" && <ResetViewsNotice userId={me.id} />}
      {/* 비밀번호 변경 주기 안내 — 비밀번호 변경 화면에서는 띄우지 않는다 */}
      {me.password_change_due && pathname !== "/password" && (
        <PasswordReminder days={me.password_age_days ?? 0} remindDays={me.password_change_remind_days ?? 90} onChange={() => navigate("/password")} />
      )}
      {creatingTimeline && projectId !== null && (
        <TimelineNameDialog
          projectId={projectId}
          parent={creatingTimeline.parent ?? undefined}
          onClose={() => setCreatingTimeline(null)}
          onDone={(id) => {
            setCreatingTimeline(null);
            reloadTimelines().catch(() => {});
            navigate(`/projects/${projectId}/timelines/${id}`);
          }}
        />
      )}
      {managing && projectId !== null && (
        <ManageProjectDialog
          projectId={projectId}
          onClose={() => setManaging(false)}
          onChanged={() => reloadProjects().catch(() => {})}
          onDeleted={() => {
            setManaging(false);
            reloadProjects().catch(() => {});
            navigate("/spaces");
          }}
        />
      )}
      {pendingHref && (
        <ConfirmDialog
          title={t("unsaved.title")}
          confirmLabel={t("unsaved.confirm")}
          danger
          onCancel={() => setPendingHref(null)}
          onConfirm={() => {
            setDirty(false);
            const href = pendingHref;
            setPendingHref(null);
            router.push(href);
          }}
        >
          {t("unsaved.body")}
        </ConfirmDialog>
      )}
    </ShellContext.Provider>
  );
}
