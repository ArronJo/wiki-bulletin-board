"use client";

import { ChunkedDownloadBody, type ChunkedSource } from "@/components/files/ChunkedDownloadDialog";
import { useCallback, useEffect, useRef, useState } from "react";
import { Unzip, UnzipInflate } from "fflate";
import { useLocale, useTranslations } from "next-intl";
import { useShell } from "@/components/WikiShell";
import { Modal } from "@/components/Modal";
import { ErrorText, TextInput } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { formatKst } from "@/lib/types";

// 프로젝트 내보내기 · 가져오기 — 관리자 (FR-120 ~ 131, docs/design/06 §4-12). 판정은 서버가 한다.
// 서버는 작업을 만들고 바로 돌아온다 — 화면은 진행률을 묻는다. 작업 중에는 그 프로젝트가 잠긴다 (FR-127).

type Manifest = { created_at: string; created_by: string; project?: { name?: string }; rows?: Record<string, number>; parts?: Part[] };
/** 스페이스마다 고르는 내용 (2026-12-03) — 페이지 · 타임라인. 서버 project_io.PARTS */
type Part = "pages" | "timelines";
const PARTS: Part[] = ["pages", "timelines"];
/** 고른 것 안의 프로젝트 하나. folder 는 고른 것 안 경로 ('' 이면 고른 것 자체가 프로젝트) */
type Group = { folder: string; manifest: Manifest; mode: "new" | "existing"; name: string; targetId: string; parts: Part[] };
/** 파일에 든 내용 — 타임라인은 2026-12-03 전 내보내기에는 없다 */
const has = (m: Manifest, part: Part) => (part === "pages" ? (m.rows?.pages ?? 0) > 0 : (m.rows?.timelines ?? 0) > 0);
/** 고른 것 — 폴더(files) 또는 zip 파일 하나(archive). zip 은 그대로 올리고 서버가 푼다 */
type Picked = { files: File[]; archive: File | null; groups: Group[]; folder: string; bytes: number; problem: string | null };
type Imported = { project_id: number; pages: number; versions: number; images: number; editors: number; comments?: number; timelines?: number; timeline_items?: number; timeline_files?: number; unmapped_logins: string[]; unmapped_more?: number };
type Job = {
  id: string;
  kind: "export" | "import" | "ip_location"; // ip_location: IP 위치 데이터 업로드 (FR-159-3) — 같은 작업 기록을 쓴다
  state: "running" | "done" | "failed";
  phase: string | null;
  done: number;
  total: number;
  message: string | null;
  result: { download_name?: string; bytes?: number; sha256?: string; projects?: Imported[] } | null;
  projects: string[];
  created_at: string;
  created_by_name: string | null;
  download: boolean;
  download_chunk?: number; // 조각 크기 (서버 policy.EXPORT_DOWNLOAD_CHUNK_BYTES)
};

// 운영체제가 몰래 만드는 파일 (서버 project_io._OS_JUNK 와 같은 규칙)
const OS_JUNK = /(^|\/)(\.DS_Store|Thumbs\.db|desktop\.ini|\._[^/]*)$|(^|\/)__MACOSX(\/|$)/;
const POLL_MS = 1000;

type T = ReturnType<typeof useTranslations<"admin.data">>;

/** 경로 → manifest 내용 들에서 프로젝트 칸을 만든다. 서버(split_groups)와 같은 규칙 */
function groupsFrom(t: T, manifests: { path: string; text: string }[]): { groups: Group[]; problem: string | null } {
  const root = manifests.find((m) => m.path === "manifest.json");
  const list = root ? [root] : manifests.filter((m) => /^[^/]+\/manifest\.json$/.test(m.path));
  if (!list.length) return { groups: [], problem: t("noManifest") };
  const groups: Group[] = [];
  for (const m of list.sort((a, b) => a.path.localeCompare(b.path))) {
    try {
      const manifest = JSON.parse(m.text) as Manifest;
      groups.push({ folder: m.path === "manifest.json" ? "" : m.path.split("/")[0], manifest, mode: "new", name: manifest.project?.name ?? "", targetId: "", parts: PARTS.filter((x) => has(manifest, x)) });
    } catch {
      return { groups: [], problem: t("unreadable", { path: m.path }) };
    }
  }
  return { groups, problem: null };
}

/** zip 을 처음부터 흘려 읽으며 manifest.json 만 꺼낸다 — 나머지는 풀지 않는다 (큰 zip 도 브라우저 메모리에 다 올리지 않는다) */
async function zipManifests(file: File): Promise<{ names: string[]; manifests: { path: string; text: string }[] }> {
  const names: string[] = [];
  const found: Promise<{ path: string; text: string }>[] = [];
  const uz = new Unzip();
  uz.register(UnzipInflate);
  uz.onfile = (f) => {
    if (OS_JUNK.test(f.name) || f.name.endsWith("/")) return;
    names.push(f.name);
    if (!f.name.endsWith("manifest.json")) return;
    found.push(
      new Promise((resolve, reject) => {
        const parts: Uint8Array[] = [];
        f.ondata = (err, data, final) => {
          if (err) return reject(err);
          parts.push(data);
          if (final) resolve({ path: f.name, text: new TextDecoder().decode(new Uint8Array(parts.flatMap((p) => Array.from(p)))) });
        };
        f.start();
      }),
    );
  };
  const reader = file.stream().getReader();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    uz.push(value);
  }
  uz.push(new Uint8Array(0), true);
  // 내보내기가 만든 zip 처럼 전체가 폴더 하나로 싸여 있으면 그 폴더를 고른 것처럼 맨 앞 이름을 뗀다 (서버와 같은 규칙)
  const tops = new Set(names.map((n) => n.split("/")[0]));
  const strip = tops.size === 1 && !names.includes("manifest.json") && names.every((n) => n.includes("/"));
  const manifests = (await Promise.all(found)).map((m) => ({ path: strip ? m.path.split("/").slice(1).join("/") : m.path, text: m.text }));
  return { names, manifests };
}

/** 고른 폴더 안의 경로 (맨 앞 폴더 이름을 뗀다) */
function inner(f: File): string {
  return (f.webkitRelativePath || f.name).split("/").slice(1).join("/");
}

function formatBytes(n: number): string {
  return n >= 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)}MB` : `${Math.max(1, Math.round(n / 1024))}KB`;
}

// 내보낸 zip 받기 — 조각(Range)으로 나눠 받으며 진행을 보이고, 해시가 있으면 원본과 같은지 확인한 뒤 브라우저 안에서 저장한다
// (자체 서명 인증서에서 Chrome 내려받기가 실패하는 문제 때문에 화면이 fetch 로 받는다. 도움말과 같은 방식)
function exportSource(job: Job): ChunkedSource {
  return {
    url: `/api/data-jobs/${job.id}/download`,
    name: job.result?.download_name ?? "projects.zip",
    size: job.result?.bytes ?? 0,
    sha256: job.result?.sha256 ?? null,
    mime: "application/zip",
    chunkSize: job.download_chunk ?? 4 * 1024 * 1024,
  };
}

/** 내보내기 진행 창 — 누르자마자 뜬다. 서버가 zip 을 만드는 진행률 → 끝나면 같은 창에서 조각 다운로드.
 *  다 받아도 스스로 닫지 않는다. 닫으면 받을 방법이 없으므로(작업 칸에 버튼을 두지 않는다) 창에 그렇게 알린다 */
function ExportFlowDialog({ job, error, onClose }: { job: Job | null; error: string | null; onClose: () => void }) {
  const t = useTranslations("admin.data.exportFlow");
  const tc = useTranslations("common");
  const locale = useLocale();
  const pct = job && job.total > 0 ? Math.min(100, Math.round((job.done / job.total) * 100)) : null;
  return (
    <Modal title={t("title")} onClose={onClose}>
      {job?.state === "done" ? (
        <ChunkedDownloadBody source={exportSource(job)} onClose={onClose} />
      ) : (
        <div className="space-y-3">
          {job && <p className="break-all text-sm font-medium text-slate-800">{job.projects.join(", ")}</p>}
          {!error && job?.state !== "failed" && (
            <>
              <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-200" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct ?? undefined} aria-label={t("title")}>
                <div className={`h-full bg-blue-700 transition-all ${pct === null ? "w-1/3 animate-pulse" : ""}`} style={pct === null ? undefined : { width: `${pct}%` }} />
              </div>
              <div className="flex flex-wrap justify-between gap-x-4 text-xs text-slate-600">
                <span>{job ? (job.phase ?? t("building")) : t("starting")}</span>
                {job && pct !== null && <span>{`${job.done.toLocaleString(locale)} / ${job.total.toLocaleString(locale)}`}</span>}
                {pct !== null && <span className="font-semibold text-slate-800">{pct}%</span>}
              </div>
              <p className="rounded bg-amber-50 px-3 py-2 text-xs text-amber-900">{t("keepOpen")}</p>
            </>
          )}
          <ErrorText>{error ?? (job?.state === "failed" ? (job.message ?? t("failed")) : null)}</ErrorText>
          {(error || job?.state === "failed") && (
            <div className="flex justify-end">
              <button type="button" onClick={onClose} className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800">
                {tc("close")}
              </button>
            </div>
          )}
        </div>
      )}
    </Modal>
  );
}

const select = "h-9 w-full rounded border border-slate-300 bg-white px-2 text-sm";

function JobPanel({ job, onGoto }: { job: Job; onGoto: (projectId: number) => void }) {
  const t = useTranslations("admin.data.job");
  const locale = useLocale();
  const pct = job.total > 0 ? Math.min(100, Math.round((job.done / job.total) * 100)) : null;
  const what = t(job.kind === "export" ? "export" : job.kind === "ip_location" ? "ipLocation" : "import");
  return (
    <div
      role="status"
      aria-live="polite"
      className={`space-y-2 rounded border p-4 text-sm ${job.state === "failed" ? "border-red-200 bg-red-50 text-red-900" : job.state === "done" ? "border-emerald-200 bg-emerald-50 text-emerald-900" : "border-blue-200 bg-blue-50 text-blue-900"}`}
    >
      <p className="font-semibold">
        {what} {t(job.state === "running" ? "running" : job.state === "done" ? "done" : "failed")}
        {job.projects.length > 0 && <span className="font-normal"> — {job.projects.join(", ")}</span>}
      </p>
      {job.state === "running" && (
        <>
          <p>
            {job.phase ?? t("phaseDefault")}
            {pct !== null && ` · ${job.done.toLocaleString(locale)} / ${job.total.toLocaleString(locale)} (${pct}%)`}
          </p>
          <div className="h-2 overflow-hidden rounded bg-white" aria-hidden>
            <div className={`h-full bg-blue-600 transition-all ${pct === null ? "w-1/3 animate-pulse" : ""}`} style={pct === null ? undefined : { width: `${pct}%` }} />
          </div>
          <p className="text-xs">{t("lockedNote")}</p>
        </>
      )}
      {job.state === "failed" && <p>{job.message}</p>}
      {job.state === "done" && job.kind === "export" && (
        <p>
          {/* 내려받기는 끝나는 순간 진행 창이 자동으로 한 번 연다 — 여기에 버튼을 다시 두지 않는다 (2026-11-30 요청자 지시: 중복) */}
          {job.result?.download_name} · {formatBytes(job.result?.bytes ?? 0)}
          {!job.download && <span className="ml-2 text-xs">{t("expired")}</span>}
        </p>
      )}
      {job.state === "done" && job.kind === "import" && (
        <ul className="space-y-1">
          {(job.result?.projects ?? []).map((d) => (
            <li key={d.project_id}>
              <button type="button" onClick={() => onGoto(d.project_id)} className="font-semibold underline">
                {t("openSpace")}
              </button>{" "}
              {t("importStats", { pages: d.pages, versions: d.versions, images: d.images, editors: d.editors, comments: d.comments ?? 0 })}
              {(d.timelines ?? 0) > 0 && ` ${t("importTimelineStats", { timelines: d.timelines ?? 0, items: d.timeline_items ?? 0, files: d.timeline_files ?? 0 })}`}
              {d.unmapped_logins.length > 0 && (
                <span className="block text-amber-900">{t("unmapped", { logins: d.unmapped_logins.join(", ") + (d.unmapped_more ? ` +${d.unmapped_more}` : "") })}</span>
              )}
              <span className="block text-slate-600">{t("ownerNote")}</span>
            </li>
          ))}
        </ul>
      )}
      <p className="text-xs opacity-80">
        {t("startedBy", { name: job.created_by_name ?? "", time: formatKst(job.created_at) })}
      </p>
    </div>
  );
}

export default function DataPage() {
  const { me, projects, reloadProjects, reloadTree, navigate } = useShell();
  const t = useTranslations("admin.data");
  const tc = useTranslations("common");
  const [exportIds, setExportIds] = useState<number[]>([]);
  const [exportParts, setExportParts] = useState<Record<number, Part[]>>({}); // 없으면 둘 다
  const [error, setError] = useState<string | null>(null);
  // 내보내기 진행 창 — 연 작업 id ('' 이면 아직 작업을 만드는 중) · 시작 실패 문구
  const [flow, setFlow] = useState<{ id: string; error: string | null } | null>(null);
  const [picked, setPicked] = useState<Picked | null>(null);
  const [reading, setReading] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [job, setJob] = useState<Job | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const zipInput = useRef<HTMLInputElement>(null);
  // 파일 · 폴더를 고르면 결과 상자(스페이스 목록 · 가져오기 버튼)가 화면 아래에 생겨 안 보인다 — 고를 때마다 그곳으로 스크롤한다
  const pickedBox = useRef<HTMLDivElement>(null);
  const [pickSeq, setPickSeq] = useState(0);
  useEffect(() => {
    if (pickSeq) pickedBox.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [pickSeq]);
  const isAdmin = me.role !== "member";

  // 화면을 열면 도는 작업이 있는지 본다 (다른 화면에 갔다 와도 진행률이 이어진다)
  useEffect(() => {
    if (!isAdmin) return;
    api<{ active: Job | null; recent: Job[] }>("/api/data-jobs")
      .then((r) => setJob(r.active ?? r.recent[0] ?? null))
      .catch(() => {});
  }, [isAdmin]);

  const finished = useCallback(
    (j: Job) => {
      reloadProjects().catch(() => {});
      if (j.kind === "import") reloadTree().catch(() => {});
    },
    [reloadProjects, reloadTree],
  );

  // 도는 동안 진행률을 묻는다
  useEffect(() => {
    if (!job || job.state !== "running") return;
    const t = setTimeout(() => {
      api<Job>(`/api/data-jobs/${job.id}`)
        .then((j) => {
          setJob(j);
          if (j.state !== "running") finished(j);
        })
        .catch(() => setJob((cur) => (cur ? { ...cur } : cur))); // 다음 번에 다시 묻는다
    }, POLL_MS);
    return () => clearTimeout(t);
  }, [job, finished]);

  if (!isAdmin) return <p className="p-8 text-slate-600">{t("adminOnly")}</p>;
  const busy = job?.state === "running" || uploading;

  async function doExport() {
    setError(null);
    setFlow({ id: "", error: null }); // 창부터 띄운다 — 진행률은 창 안에서
    try {
      const ids = projects.filter((p) => exportIds.includes(p.id) && chosenParts(p.id).length > 0).map((p) => p.id); // 목록에 보이는 순서대로 폴더를 만든다
      const parts = Object.fromEntries(ids.map((id) => [id, chosenParts(id)]));
      const r = await api<{ job_id: string }>("/api/projects/export", { method: "POST", body: { project_ids: ids, parts } });
      setFlow({ id: r.job_id, error: null });
      setJob(await api<Job>(`/api/data-jobs/${r.job_id}`));
      reloadProjects().catch(() => {});
    } catch (e) {
      setFlow({ id: "", error: e instanceof ApiError ? e.message : t("exportFailed") });
    }
  }

  async function onPick(list: FileList | null) {
    setError(null);
    const files = Array.from(list ?? []);
    if (!files.length) return;
    const folder = (files[0].webkitRelativePath || files[0].name).split("/")[0];
    const manifests = await Promise.all(
      files.filter((f) => inner(f).endsWith("manifest.json") && !OS_JUNK.test(inner(f))).map(async (f) => ({ path: inner(f), text: await f.text() })),
    );
    const { groups, problem } = groupsFrom(t, manifests);
    setPicked({ files, archive: null, groups, folder, bytes: files.reduce((n, f) => n + f.size, 0), problem });
    setPickSeq((n) => n + 1);
  }

  async function onPickZip(file: File | undefined) {
    setError(null);
    if (!file) return;
    setReading(true);
    try {
      const { manifests } = await zipManifests(file);
      const { groups, problem } = groupsFrom(t, manifests);
      setPicked({ files: [], archive: file, groups, folder: file.name, bytes: file.size, problem });
    } catch {
      setPicked({ files: [], archive: file, groups: [], folder: file.name, bytes: file.size, problem: t("zipUnreadable") });
    } finally {
      setReading(false);
      setPickSeq((n) => n + 1);
    }
  }

  function update(i: number, patch: Partial<Group>) {
    setPicked((p) => (p ? { ...p, groups: p.groups.map((g, j) => (j === i ? { ...g, ...patch } : g)) } : p));
  }

  async function doImport() {
    if (!picked) return;
    setConfirming(false);
    setUploading(true);
    setError(null);
    try {
      const form = new FormData();
      const plan = picked.groups.map((g) =>
        g.mode === "new" ? { folder: g.folder, mode: "new", name: g.name, parts: g.parts } : { folder: g.folder, mode: "existing", project_id: Number(g.targetId), parts: g.parts },
      );
      form.append("plan", JSON.stringify(plan));
      if (picked.archive) form.append("archive", picked.archive, picked.archive.name);
      else for (const f of picked.files) form.append("files", f, f.webkitRelativePath || f.name);
      const res = await fetch("/api/projects/import", { method: "POST", body: form, credentials: "same-origin" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.message ?? t("importFailed"));
      setPicked(null);
      setJob(await api<Job>(`/api/data-jobs/${data.job_id}`));
    } catch (e) {
      setError(e instanceof Error ? e.message : t("importFailed"));
    } finally {
      setUploading(false);
    }
  }

  const ready = !!picked && !picked.problem && picked.groups.length > 0 && picked.groups.every((g) => g.parts.length > 0 && (g.mode === "new" ? g.name.trim() : g.targetId));
  /** 스페이스 아래 내용 하나를 켜고 끈다 — 모두 끄면 스페이스도 뺀다 */
  function togglePart(id: number, part: Part) {
    const cur = chosenParts(id);
    const next = cur.includes(part) ? cur.filter((x) => x !== part) : PARTS.filter((x) => x === part || cur.includes(x));
    if (!next.length) {
      setExportIds((ids) => ids.filter((x) => x !== id));
      setExportParts((m) => {
        const rest = { ...m };
        delete rest[id];
        return rest;
      });
      return;
    }
    setExportParts((m) => ({ ...m, [id]: next }));
  }
  const projectName = (id: string) => projects.find((p) => String(p.id) === id)?.name ?? "";
  // 남의 개인 스페이스는 내보내거나 넣을 수 없다 (서버가 거부한다, FR-145) — 고를 수 없게 목록에서 뺀다
  const transferable = projects.filter((p) => p.personal?.mine !== false);
  // 0건인 내용은 고를 수 없다 (2026-12-03 요청자 지시) — 페이지 · 타임라인이 모두 0건인 스페이스는 스페이스째 고를 수 없다
  function partsOf(id: number): Part[] {
    const p = projects.find((x) => x.id === id);
    if (!p) return [];
    return PARTS.filter((x) => (x === "pages" ? p.page_count : (p.timeline_count ?? 0)) > 0);
  }
  /** 고른 내용 — 따로 고른 적이 없으면 있는 것 전부. 그 사이 0건이 된 것은 뺀다 */
  function chosenParts(id: number): Part[] {
    const has = partsOf(id);
    return (exportParts[id] ?? has).filter((x) => has.includes(x));
  }
  const openProjects = transferable.filter((p) => !p.locked && partsOf(p.id).length > 0);
  const allChecked = openProjects.length > 0 && exportIds.length === openProjects.length;

  return (
    <article className="mx-auto max-w-3xl space-y-8 px-10 py-6">
      <h1 className="text-3xl font-bold text-slate-900">{t("title")}</h1>
      <ErrorText>{error}</ErrorText>
      {job && (
        <JobPanel
          job={job}
          onGoto={(pid) => navigate(`/projects/${pid}`)}
        />
      )}
      {flow && <ExportFlowDialog job={flow.id && job?.id === flow.id ? job : null} error={flow.error} onClose={() => setFlow(null)} />}

      <section className="space-y-3">
        <h2 className="text-xl font-bold text-slate-900">{t("export.heading")}</h2>
        <p className="text-sm text-slate-600">
          {t.rich("export.intro", { b: (c) => <b>{c}</b> })}
        </p>
        <div className="rounded border border-slate-200">
          <label className="flex items-center gap-2 border-b border-slate-100 bg-slate-50 px-3 py-2 text-sm font-medium text-slate-700">
            <input type="checkbox" checked={allChecked} onChange={(e) => setExportIds(e.target.checked ? openProjects.map((p) => p.id) : [])} />
            {t("export.selectAll", { selected: exportIds.length, total: openProjects.length })}
          </label>
          <ul className="max-h-64 divide-y divide-slate-100 overflow-auto overscroll-contain">
            {transferable.map((p) => (
              <li key={p.id}>
                <label className={`flex items-center gap-2 px-3 py-2 text-sm ${p.locked || !partsOf(p.id).length ? "text-slate-400" : "hover:bg-slate-50"}`}>
                  <input
                    type="checkbox"
                    disabled={!!p.locked || !partsOf(p.id).length}
                    checked={exportIds.includes(p.id)}
                    onChange={(e) => {
                      setExportIds((ids) => (e.target.checked ? [...ids, p.id] : ids.filter((x) => x !== p.id)));
                      setExportParts((m) => {
                        const rest = { ...m }; // 다시 고르면 있는 것 전부
                        delete rest[p.id];
                        return rest;
                      });
                    }}
                  />
                  <span className={`flex-1 ${p.locked || !partsOf(p.id).length ? "" : "text-slate-800"}`}>{p.name}</span>
                  {p.locked ? (
                    <span className="text-xs">{p.locked === "export" ? t("export.lockedExport") : t("export.lockedImport")}</span>
                  ) : (
                    !partsOf(p.id).length && <span className="text-xs">{t("export.empty")}</span>
                  )}
                </label>
                {/* 스페이스 아래 내용 — 페이지 · 타임라인을 따로 고른다 (2026-12-03) */}
                <div className="flex flex-wrap gap-x-5 gap-y-1 pb-2 pl-9 pr-3 text-sm">
                  {PARTS.map((part) => {
                    const on = exportIds.includes(p.id) && chosenParts(p.id).includes(part);
                    const off = !!p.locked || !exportIds.includes(p.id) || !partsOf(p.id).includes(part);
                    return (
                      <label key={part} className={`flex items-center gap-1.5 ${off ? "text-slate-400" : "text-slate-700"}`}>
                        <input type="checkbox" disabled={off} checked={on} onChange={() => togglePart(p.id, part)} />
                        {part === "pages" ? t("export.pages", { count: p.page_count }) : t("export.timelines", { count: p.timeline_count ?? 0 })}
                      </label>
                    );
                  })}
                </div>
              </li>
            ))}
          </ul>
        </div>
        <button
          type="button"
          onClick={doExport}
          disabled={exportIds.length === 0 || busy}
          className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50"
        >
          {t("export.button", { count: exportIds.length })}
        </button>
      </section>

      <section className="space-y-3">
        <h2 className="text-xl font-bold text-slate-900">{t("import.heading")}</h2>
        <p className="text-sm text-slate-600">
          {t.rich("import.intro", { b: (c) => <b>{c}</b> })}
        </p>
        <input
          ref={input}
          type="file"
          hidden
          multiple
          // @ts-expect-error -- 폴더 고르기 (표준 속성이 아니라 타입에 없다)
          webkitdirectory=""
          onChange={(e) => {
            onPick(e.target.files);
            e.target.value = "";
          }}
        />
        <input
          ref={zipInput}
          type="file"
          hidden
          accept=".zip,application/zip"
          onChange={(e) => {
            onPickZip(e.target.files?.[0]);
            e.target.value = "";
          }}
        />
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => zipInput.current?.click()}
            disabled={busy || reading}
            className="rounded border border-slate-300 px-4 py-2 text-sm text-slate-700 hover:bg-slate-100 disabled:opacity-50"
          >
            {reading ? t("import.readingZip") : t("import.pickZip")}
          </button>
          <button
            type="button"
            onClick={() => input.current?.click()}
            disabled={busy || reading}
            className="rounded border border-slate-300 px-4 py-2 text-sm text-slate-700 hover:bg-slate-100 disabled:opacity-50"
          >
            {t("import.pickFolder")}
          </button>
        </div>

        {picked && (
          <div ref={pickedBox} className="scroll-mb-6 space-y-4 rounded border border-slate-200 p-4 text-sm">
            <p className="font-medium text-slate-800">
              {t("import.summary", {
                folder: picked.folder,
                groups: picked.groups.length,
                kind: picked.archive ? "zip" : t("import.fileCount", { count: picked.files.length }),
                size: formatBytes(picked.bytes),
              })}
            </p>
            {picked.problem && <p className="text-red-700">{picked.problem}</p>}
            <ul className="space-y-3">
              {picked.groups.map((g, i) => (
                <li key={g.folder || "."} className="space-y-2 rounded border border-slate-200 p-3">
                  <p className="text-slate-800">
                    <b>{g.manifest.project?.name ?? "?"}</b>
                    <span className="ml-2 text-xs text-slate-500">
                      {t("import.manifestStats", {
                        pages: g.manifest.rows?.pages ?? "?",
                        versions: g.manifest.rows?.page_versions ?? "?",
                        images: g.manifest.rows?.images ?? "?",
                        time: formatKst(g.manifest.created_at),
                        by: g.manifest.created_by,
                      })}
                      {g.manifest.rows?.timelines !== undefined &&
                        ` · ${t("import.manifestTimelines", { timelines: g.manifest.rows.timelines, items: g.manifest.rows.timeline_items ?? 0, files: g.manifest.rows.timeline_files ?? 0 })}`}
                    </span>
                  </p>
                  {/* 가져올 내용 — 파일에 든 것만 고를 수 있다 (2026-12-03) */}
                  <div className="flex flex-wrap items-center gap-x-5 gap-y-1">
                    <span className="text-xs font-medium text-slate-600">{t("import.partsLabel")}</span>
                    {PARTS.map((part) => (
                      <label key={part} className={`flex items-center gap-1.5 ${has(g.manifest, part) ? "" : "text-slate-400"}`}>
                        <input
                          type="checkbox"
                          disabled={!has(g.manifest, part)}
                          checked={g.parts.includes(part)}
                          onChange={() => update(i, { parts: g.parts.includes(part) ? g.parts.filter((x) => x !== part) : PARTS.filter((x) => x === part || g.parts.includes(x)) })}
                        />
                        {part === "pages" ? t("import.partPages") : t("import.partTimelines")}
                      </label>
                    ))}
                    {g.parts.length === 0 && <span className="text-xs text-red-700">{t("import.partsRequired")}</span>}
                  </div>
                  <div className="flex flex-wrap items-center gap-3">
                    <label className="flex items-center gap-1.5">
                      <input type="radio" name={`mode-${i}`} checked={g.mode === "new"} onChange={() => update(i, { mode: "new" })} />
                      {t("import.modeNew")}
                    </label>
                    <label className="flex items-center gap-1.5">
                      <input type="radio" name={`mode-${i}`} checked={g.mode === "existing"} onChange={() => update(i, { mode: "existing" })} />
                      {t("import.modeExisting")}
                    </label>
                  </div>
                  {g.mode === "new" ? (
                    <TextInput value={g.name} onChange={(e) => update(i, { name: e.target.value })} maxLength={100} aria-label={t("import.newNameLabel", { name: g.manifest.project?.name ?? "" })} placeholder={t("import.namePlaceholder")} />
                  ) : (
                    <select value={g.targetId} onChange={(e) => update(i, { targetId: e.target.value })} aria-label={t("import.targetLabel", { name: g.manifest.project?.name ?? "" })} className={select}>
                      <option value="">{t("import.pickSpace")}</option>
                      {openProjects.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name}
                        </option>
                      ))}
                    </select>
                  )}
                </li>
              ))}
            </ul>
            <button
              type="button"
              onClick={() => setConfirming(true)}
              disabled={!ready || busy}
              className="rounded bg-blue-700 px-4 py-2 font-semibold text-white hover:bg-blue-800 disabled:opacity-50"
            >
              {uploading ? t("import.uploading") : t("import.button", { count: picked.groups.length })}
            </button>
          </div>
        )}
      </section>

      {confirming && picked && (
        <Modal title={t("import.confirmTitle", { count: picked.groups.length })} onClose={() => setConfirming(false)}>
          <div className="space-y-4 text-sm text-slate-700">
            <ul className="list-disc space-y-1 pl-5">
              {picked.groups.map((g) => (
                <li key={g.folder || "."}>
                  {t("import.confirmItem", { name: g.manifest.project?.name ?? "", pages: g.manifest.rows?.pages ?? "?" })}{" "}
                  {t("import.confirmParts", { parts: g.parts.map((x) => (x === "pages" ? t("import.partPages") : t("import.partTimelines"))).join(" · ") })}{" "}
                  {g.mode === "new" ? t("import.confirmToNew", { name: g.name.trim() }) : t("import.confirmToExisting", { name: projectName(g.targetId) })}
                </li>
              ))}
            </ul>
            <p className="text-slate-600">
              {picked.groups.some((g) => g.mode === "existing") ? t("import.confirmBodyWithExisting") : t("import.confirmBodyNewOnly")}
            </p>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setConfirming(false)} className="rounded px-4 py-2 text-slate-700 hover:bg-slate-100">
                {tc("cancel")}
              </button>
              <button type="button" onClick={doImport} className="rounded bg-blue-700 px-4 py-2 font-semibold text-white hover:bg-blue-800">
                {t("import.submit")}
              </button>
            </div>
          </div>
        </Modal>
      )}
    </article>
  );
}
