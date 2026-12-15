"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { FileCode2, FileText, FileType2, Printer } from "lucide-react";
import { Modal } from "@/components/Modal";
import { api } from "@/lib/api";
import { childrenOf, exportBundle, planExport, type BundleFormat, type BundleLayout } from "@/lib/bundleExport";
import { exportPage, safeFileName, saveBlob } from "@/lib/pageExport";
import type { PageDetail, TreeRow } from "@/lib/types";
import { planTimelines, timelineChildren, type TimelineSummaryRow } from "@/lib/timelineExport";

// 전달용 내보내기 (FR-100 · 2026-11-21 요청자 지시, docs/design/06 §4-14). 타 부서 등에 건넬 문서를 만든다 —
// 백업 · 이전용은 관리 > 데이터 관리. 고른 페이지와 그 하위 전체가 기본으로 체크되고, 뺄 페이지를 해제한다.
// 각 페이지의 마지막 저장 버전을 내보낸다 — 저장하지 않은 공동 초안은 들어가지 않는다.
// 스페이스 · 타임라인에서 열면 스페이스 타임라인도 고른다 (2026-12-03) — 스페이스 아래 '페이지' · '타임라인' 두 묶음의 나무 모양 체크.
// 타임라인은 일정 표(+ HTML · PDF 는 막대 차트)로 들어가고, 페이지별 파일(zip)이면 첨부 문서 파일도 넣는다 (lib/timelineExport.ts)

export type ExportScope =
  | { kind: "page"; page: PageDetail }
  | { kind: "space"; projectId: number; name: string }
  | { kind: "timeline"; projectId: number; name: string; timelineId: number; timelineName: string };

/** 묶음 체크 — 모두 골랐으면 켜짐, 일부면 반쯤(indeterminate) */
function GroupCheck({ label, count, total, onChange }: { label: string; count: number; total: number; onChange: (on: boolean) => void }) {
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (ref.current) ref.current.indeterminate = count > 0 && count < total;
  }, [count, total]);
  return (
    <label className="flex cursor-pointer items-center gap-2 py-0.5 pl-3 pr-3 font-semibold text-slate-800 hover:bg-slate-50">
      <input ref={ref} type="checkbox" checked={total > 0 && count === total} disabled={total === 0} onChange={() => onChange(count !== total)} className="h-4 w-4 accent-blue-700" />
      <span>{label}</span>
      <span className="text-xs font-normal text-slate-500">{count} / {total}</span>
    </label>
  );
}

// 설명 문구는 messages/{ko,en}/pages.json exportDialog.* (다국어)
const FORMATS = [
  { id: "html", label: "HTML", desc: "formatHtml", icon: FileCode2, layouts: ["per-page", "single"], defaultLayout: "per-page" },
  { id: "pdf", label: "PDF", desc: "formatPdf", icon: Printer, layouts: ["single"], defaultLayout: "single" },
  { id: "docx", label: "Word", desc: "formatDocx", icon: FileType2, layouts: ["single", "per-page"], defaultLayout: "single" },
  { id: "md", label: "Markdown", desc: "formatMd", icon: FileText, layouts: ["per-page"], defaultLayout: "per-page" },
] as const satisfies readonly { id: BundleFormat; label: string; desc: string; icon: typeof FileText; layouts: readonly BundleLayout[]; defaultLayout: BundleLayout }[];

const LAYOUT_TEXT = {
  "per-page": { label: "layoutPerPage", desc: "layoutPerPageDesc" },
  single: { label: "layoutSingle", desc: "layoutSingleDesc" },
} as const satisfies Record<BundleLayout, { label: string; desc: string }>;

export function ExportDialog({ scope, rows, timelines = [], exporter, onClose }: {
  scope: ExportScope;
  rows: TreeRow[];
  /** 이 스페이스의 타임라인 (스페이스 · 타임라인에서 열 때) */
  timelines?: TimelineSummaryRow[];
  exporter: string;
  onClose: () => void;
}) {
  const t = useTranslations("pages.exportDialog");
  const tc = useTranslations("common");
  const projectId = scope.kind === "page" ? scope.page.project.id : scope.projectId;
  const projectRows = useMemo(() => rows.filter((r) => r.project_id === projectId), [rows, projectId]);
  const kids = useMemo(() => childrenOf(projectRows), [projectRows]);
  const roots = useMemo(
    () => (scope.kind === "page" ? [scope.page.id] : scope.kind === "timeline" ? [] : (kids.get(null) ?? []).map((r) => r.id)),
    [scope, kids],
  );
  // 타임라인 — 페이지에서 열면 넣지 않는다, 타임라인에서 열면 그것과 하위만
  const tlList = useMemo(() => (scope.kind === "page" ? [] : timelines), [scope.kind, timelines]);
  const tlKids = useMemo(() => timelineChildren(tlList), [tlList]);
  const tlRoots = useMemo(
    () => (scope.kind === "timeline" ? [scope.timelineId] : (tlKids.get(null) ?? []).map((tl) => tl.id)),
    [scope, tlKids],
  );
  const tlLines = useMemo(() => {
    const byId = new Map(tlList.map((tl) => [tl.id, tl]));
    const out: { tl: TimelineSummaryRow; depth: number }[] = [];
    const walk = (ids: number[], depth: number) => {
      for (const id of ids) {
        const tl = byId.get(id);
        if (!tl) continue;
        out.push({ tl, depth });
        walk((tlKids.get(id) ?? []).map((c) => c.id), depth + 1);
      }
    };
    walk(tlRoots, 0);
    return out;
  }, [tlList, tlKids, tlRoots]);
  const byId = useMemo(() => new Map(projectRows.map((r) => [r.id, r])), [projectRows]);

  /** 트리 순서로 펼친 목록 (체크박스 줄) */
  const lines = useMemo(() => {
    const out: { row: TreeRow; depth: number }[] = [];
    const walk = (ids: number[], depth: number) => {
      for (const id of ids) {
        const row = byId.get(id);
        if (!row) continue;
        out.push({ row, depth });
        walk((kids.get(id) ?? []).map((r) => r.id), depth + 1);
      }
    };
    walk(roots, 0);
    return out;
  }, [roots, kids, byId]);

  const [selected, setSelected] = useState<Set<number>>(() => new Set(lines.map((l) => l.row.id)));
  const [selectedTl, setSelectedTl] = useState<Set<number>>(() => new Set(tlLines.map((l) => l.tl.id)));
  const [format, setFormat] = useState<BundleFormat>("html");
  const [layouts, setLayouts] = useState<Record<BundleFormat, BundleLayout>>(
    () => Object.fromEntries(FORMATS.map((f) => [f.id, f.defaultLayout])) as Record<BundleFormat, BundleLayout>,
  );
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  const fmt = FORMATS.find((f) => f.id === format)!;
  const layout = layouts[format];
  const title = scope.kind === "page" ? scope.page.title : scope.kind === "timeline" ? scope.timelineName : scope.name;
  const spaceName = scope.kind === "page" ? scope.page.project.name : scope.name;

  /** 이 페이지와 하위 전체를 함께 켜고 끈다 (하위 하나씩도 따로 바꿀 수 있다) */
  function toggle(id: number) {
    const on = !selected.has(id);
    const next = new Set(selected);
    const walk = (x: number) => {
      if (on) next.add(x);
      else next.delete(x);
      for (const r of kids.get(x) ?? []) walk(r.id);
    };
    walk(id);
    setSelected(next);
  }

  /** 타임라인도 하위 전체를 함께 켜고 끈다 */
  function toggleTl(id: number) {
    const on = !selectedTl.has(id);
    const next = new Set(selectedTl);
    const walk = (x: number) => {
      if (on) next.add(x);
      else next.delete(x);
      for (const c of tlKids.get(x) ?? []) walk(c.id);
    };
    walk(id);
    setSelectedTl(next);
  }

  async function run() {
    setError(null);
    setDone(null);
    const plan = planExport(projectRows, roots, selected);
    const tlPlan = planTimelines(tlList, tlRoots, selectedTl);
    if (!plan.length && !tlPlan.length) return;
    try {
      setBusy(t("loadingPages"));
      // 한 페이지만 고르고 파일로 받을 때는 기존 페이지 내보내기 그대로 (표지 · 목차 없이 깔끔한 파일 하나)
      if (plan.length === 1 && !tlPlan.length && format !== "pdf") {
        const page = await api<PageDetail>(`/api/pages/${plan[0].id}`, { fresh: true });
        setBusy(t("building"));
        const one = await exportPage(page, rows, format);
        // 스페이스 내보내기면 파일 이름을 스페이스 이름으로 시작한다 (여러 페이지 묶음과 같게, 2026-11-30 요청자 지시)
        const fileName = scope.kind === "space" ? `${safeFileName(spaceName)} - ${one.fileName}` : one.fileName;
        const blob = one.blob;
        saveBlob(blob, fileName);
        await api("/api/pages/export-log", { method: "POST", body: { page_ids: [page.id], format, layout: "single" } }).catch(() => undefined);
        setDone(t("downloaded", { file: fileName }));
        return;
      }
      const out = await exportBundle(
        { rows, plan, format, layout, spaceName, title, exporter, projectId, timelines: tlPlan },
        (n, total) => setBusy(n < total ? t("loadingPagesProgress", { done: n, total }) : t("building")),
      );
      if (out) {
        saveBlob(out.blob, out.fileName);
        setDone(tlPlan.length ? t("downloadedWithTimelines", { file: out.fileName, count: plan.length, timelines: tlPlan.length }) : t("downloadedMany", { file: out.fileName, count: plan.length }));
      } else {
        setDone(tlPlan.length ? t("printOpenedWithTimelines", { count: plan.length, timelines: tlPlan.length }) : t("printOpened", { count: plan.length }));
      }
    } catch {
      setError(t("failed"));
    } finally {
      setBusy(null);
    }
  }

  const count = lines.filter((l) => selected.has(l.row.id)).length;
  const tlCount = tlLines.filter((l) => selectedTl.has(l.tl.id)).length;
  const grouped = scope.kind !== "page"; // 스페이스 · 타임라인에서 열었다 — '페이지' · '타임라인' 묶음으로 보인다
  return (
    <Modal title={scope.kind === "page" ? t("titlePage") : scope.kind === "timeline" ? t("titleTimeline") : t("titleSpace")} onClose={onClose} size="lg">
      <div className="space-y-4 text-sm">
        <p className="text-slate-600">
          {t.rich("intro", { b: (chunks) => <b>{chunks}</b> })}
        </p>

        {grouped && tlLines.length > 0 && <p className="text-slate-600">{t("timelineIntro")}</p>}
        {grouped ? (
          <section>
            <div className="mb-1 flex items-center gap-2">
              <h3 className="font-semibold text-slate-800">{t("contents", { name: spaceName })}</h3>
              <span className="flex-1" />
              <button
                type="button"
                onClick={() => (setSelected(new Set(lines.map((l) => l.row.id))), setSelectedTl(new Set(tlLines.map((l) => l.tl.id))))}
                className="rounded px-2 py-0.5 text-xs text-blue-700 hover:bg-blue-50"
              >
                {t("selectAll")}
              </button>
              <button type="button" onClick={() => (setSelected(new Set()), setSelectedTl(new Set()))} className="rounded px-2 py-0.5 text-xs text-slate-600 hover:bg-slate-100">{t("selectNone")}</button>
            </div>
            <ul className="max-h-72 overflow-auto rounded border border-slate-200 py-1">
              {scope.kind === "space" && (
                <li>
                  <GroupCheck label={t("pages")} count={count} total={lines.length} onChange={(on) => setSelected(on ? new Set(lines.map((l) => l.row.id)) : new Set())} />
                  <ul>
                    {lines.map(({ row, depth }) => (
                      <li key={row.id}>
                        <label className="flex cursor-pointer items-center gap-2 py-0.5 pr-3 hover:bg-slate-50" style={{ paddingLeft: 30 + depth * 18 }}>
                          <input type="checkbox" checked={selected.has(row.id)} onChange={() => toggle(row.id)} className="h-4 w-4 accent-blue-700" />
                          <span className={`truncate ${selected.has(row.id) ? "text-slate-800" : "text-slate-400 line-through"}`}>{row.title}</span>
                        </label>
                      </li>
                    ))}
                  </ul>
                </li>
              )}
              <li>
                <GroupCheck label={t("timelines")} count={tlCount} total={tlLines.length} onChange={(on) => setSelectedTl(on ? new Set(tlLines.map((l) => l.tl.id)) : new Set())} />
                {tlLines.length === 0 ? (
                  <p className="py-0.5 pl-[30px] text-xs text-slate-500">{t("noTimelines")}</p>
                ) : (
                  <ul>
                    {tlLines.map(({ tl, depth }) => (
                      <li key={tl.id}>
                        <label className="flex cursor-pointer items-center gap-2 py-0.5 pr-3 hover:bg-slate-50" style={{ paddingLeft: 30 + depth * 18 }}>
                          <input type="checkbox" checked={selectedTl.has(tl.id)} onChange={() => toggleTl(tl.id)} className="h-4 w-4 accent-blue-700" />
                          <span className={`truncate ${selectedTl.has(tl.id) ? "text-slate-800" : "text-slate-400 line-through"}`}>{tl.name}</span>
                        </label>
                      </li>
                    ))}
                  </ul>
                )}
              </li>
            </ul>
            <p className="mt-1 text-xs text-slate-500">{t("toggleHint")}</p>
          </section>
        ) : (
        <section>
          <div className="mb-1 flex items-center gap-2">
            <h3 className="font-semibold text-slate-800">{t("pages")}</h3>
            <span className="text-xs text-slate-500">{t("selectedCount", { count, total: lines.length })}</span>
            <span className="flex-1" />
            <button type="button" onClick={() => setSelected(new Set(lines.map((l) => l.row.id)))} className="rounded px-2 py-0.5 text-xs text-blue-700 hover:bg-blue-50">{t("selectAll")}</button>
            <button type="button" onClick={() => setSelected(new Set())} className="rounded px-2 py-0.5 text-xs text-slate-600 hover:bg-slate-100">{t("selectNone")}</button>
          </div>
          <ul className="max-h-60 overflow-auto rounded border border-slate-200 py-1">
            {lines.map(({ row, depth }) => (
              <li key={row.id}>
                <label className="flex cursor-pointer items-center gap-2 py-0.5 pr-3 hover:bg-slate-50" style={{ paddingLeft: 12 + depth * 18 }}>
                  <input type="checkbox" checked={selected.has(row.id)} onChange={() => toggle(row.id)} className="h-4 w-4 accent-blue-700" />
                  <span className={`truncate ${selected.has(row.id) ? "text-slate-800" : "text-slate-400 line-through"}`}>{row.title}</span>
                </label>
              </li>
            ))}
          </ul>
          <p className="mt-1 text-xs text-slate-500">{t("toggleHint")}</p>
        </section>
        )}

        <section>
          <h3 className="mb-1 font-semibold text-slate-800">{t("format")}</h3>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4" role="radiogroup" aria-label={t("format")}>
            {FORMATS.map((f) => (
              <button
                key={f.id}
                type="button"
                role="radio"
                aria-checked={format === f.id}
                onClick={() => setFormat(f.id)}
                className={`flex flex-col items-start gap-1 rounded border px-3 py-2 text-left ${format === f.id ? "border-blue-600 bg-blue-50 ring-2 ring-blue-600/20" : "border-slate-200 hover:bg-slate-50"}`}
              >
                <span className="flex items-center gap-1.5 font-semibold text-slate-800"><f.icon size={15} aria-hidden />{f.label}</span>
                <span className="text-xs text-slate-500">{t(f.desc)}</span>
              </button>
            ))}
          </div>
        </section>

        <section>
          <h3 className="mb-1 font-semibold text-slate-800">{t("layout")}</h3>
          <div className="flex flex-col gap-1.5" role="radiogroup" aria-label={t("layout")}>
            {(["per-page", "single"] as BundleLayout[]).map((l) => {
              const ok = (fmt.layouts as readonly BundleLayout[]).includes(l);
              return (
                <label key={l} className={`flex items-start gap-2 ${ok ? "cursor-pointer" : "cursor-not-allowed opacity-40"}`}>
                  <input
                    type="radio"
                    name="layout"
                    disabled={!ok}
                    checked={layout === l}
                    onChange={() => setLayouts((v) => ({ ...v, [format]: l }))}
                    className="mt-0.5 accent-blue-700"
                  />
                  <span>
                    <span className="font-medium text-slate-800">{t(LAYOUT_TEXT[l].label)}</span>{" "}
                    <span className="text-xs text-slate-500">{t(LAYOUT_TEXT[l].desc)}</span>
                    {!ok && <span className="text-xs text-slate-500"> {t("layoutOnly", { format: fmt.label, layouts: fmt.layouts.map((x) => t(LAYOUT_TEXT[x].label)).join(" · ") })}</span>}
                  </span>
                </label>
              );
            })}
          </div>
          {format === "pdf" && (
            <p className="mt-2 rounded bg-slate-50 px-3 py-2 text-xs text-slate-600">
              {t.rich("pdfNote", { b: (chunks) => <b>{chunks}</b> })}
            </p>
          )}
        </section>

        {count > 300 && <p className="rounded bg-amber-50 px-3 py-2 text-xs text-amber-900">{t("manyPages")}</p>}
        {error && <p role="alert" className="rounded bg-red-50 px-3 py-2 text-red-800">{error}</p>}
        {done && <p role="status" className="rounded bg-emerald-50 px-3 py-2 text-emerald-900">{done}</p>}

        <div className="flex items-center justify-end gap-2 border-t border-slate-100 pt-3">
          {busy && <span className="mr-auto text-xs text-slate-500" role="status">{busy}</span>}
          <button type="button" onClick={onClose} className="rounded px-4 py-2 text-slate-700 hover:bg-slate-100">{tc("close")}</button>
          <button
            type="button"
            onClick={run}
            disabled={busy !== null || count + tlCount === 0}
            className="rounded bg-blue-700 px-4 py-2 font-semibold text-white hover:bg-blue-800 disabled:opacity-50"
          >
            {format === "pdf" ? t("openPrint") : t("download")}
          </button>
        </div>
      </div>
    </Modal>
  );
}
