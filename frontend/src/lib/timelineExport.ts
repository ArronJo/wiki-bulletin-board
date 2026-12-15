// 전달용 내보내기의 타임라인 부분 (2026-12-03 요청자 지시) — 페이지 묶음(bundleExport.ts)에 함께 들어간다.
// - 타임라인마다 일정 표(작업 · 상태 · 시작일 · 종료일 · 기간 · 내용 · 문서). HTML · PDF 에는 막대 차트도 그린다
// - 첨부 문서 파일은 '페이지별 파일' 묶음(zip)에만 넣고 표에서 링크한다 (요청자 결정). 한 문서(HTML 하나 · PDF · Word 하나)에는 이름만
// - 문서는 보통 내려받기 주소(GET …/files/{id})로 받는다 — 서버가 파일마다 감사 로그(timeline.file_download)를 남긴다

import { Paragraph, Table, TableCell, TableRow, TextRun, WidthType, HeadingLevel } from "docx";
import { api } from "@/lib/api";
import { escapeHtml, exportText, mdInline, safeFileName } from "@/lib/pageExport";
import type { TimelineItem, TimelineStatus } from "@/components/TimelineChart";
import { STATUS_STYLE } from "@/components/TimelineChart";
import { fileUrl } from "@/components/TimelineFiles";

export type TimelineSummaryRow = { id: number; name: string; parent_id: number | null };
export type TimelineDetail = { id: number; name: string; today: string; items: TimelineItem[] };

/** 내보낼 타임라인 하나 — 트리 순서. number: 'T1.2', dir: 상위 폴더들(맨 앞은 '타임라인' 폴더), file: 확장자 뺀 이름 */
export type TimelinePlanItem = { id: number; name: string; depth: number; number: string; dir: string[]; file: string };

const DAY = 86_400_000;
const COLS = ["tl.colTitle", "tl.colStatus", "tl.colStart", "tl.colEnd", "tl.colDays", "tl.colBody", "tl.colFiles"] as const;

/** 부모 번호 → 하위 (받은 순서 = 만든 순서). 부모가 목록에 없으면 맨 위로 */
export function timelineChildren(list: TimelineSummaryRow[]): Map<number | null, TimelineSummaryRow[]> {
  const ids = new Set(list.map((tl) => tl.id));
  const m = new Map<number | null, TimelineSummaryRow[]>();
  for (const tl of list) {
    const key = tl.parent_id !== null && ids.has(tl.parent_id) ? tl.parent_id : null;
    m.set(key, [...(m.get(key) ?? []), tl]);
  }
  return m;
}

/** 고른 것만 트리 순서로. 뺀 타임라인의 하위는 그 자리로 올라온다 (페이지 planExport 와 같다) */
export function planTimelines(list: TimelineSummaryRow[], roots: number[], selected: Set<number>): TimelinePlanItem[] {
  const kids = timelineChildren(list);
  const byId = new Map(list.map((tl) => [tl.id, tl]));
  const out: TimelinePlanItem[] = [];
  const used = new Map<string, Set<string>>();
  const top = safeFileName(exportText().t("timelineFolder"));
  const unique = (dir: string[], name: string) => {
    const key = dir.join("/");
    const set = used.get(key) ?? new Set<string>();
    used.set(key, set);
    let n = name;
    for (let i = 2; set.has(n.toLowerCase()); i++) n = `${name} (${i})`;
    set.add(n.toLowerCase());
    return n;
  };
  const walk = (ids: number[], parentNumber: string, depth: number, dir: string[], counter = { n: 0 }) => {
    for (const id of ids) {
      const tl = byId.get(id);
      if (!tl) continue;
      const childIds = (kids.get(id) ?? []).map((c) => c.id);
      if (selected.has(id)) {
        const number = parentNumber ? `${parentNumber}.${++counter.n}` : `T${++counter.n}`;
        const file = unique(dir, safeFileName(tl.name));
        out.push({ id, name: tl.name, depth, number, dir, file });
        walk(childIds, number, depth + 1, [...dir, file]);
      } else {
        walk(childIds, parentNumber, depth, dir, counter);
      }
    }
  };
  walk(roots, "", 0, [top]);
  return out;
}

export async function fetchTimelines(projectId: number, plan: TimelinePlanItem[]): Promise<Map<number, TimelineDetail>> {
  const out = new Map<number, TimelineDetail>();
  for (const it of plan) out.set(it.id, await api<TimelineDetail>(`/api/projects/${projectId}/timelines/${it.id}`, { fresh: true }));
  return out;
}

const spanDays = (it: TimelineItem) => Math.round((Date.parse(it.end_date) - Date.parse(it.start_date)) / DAY) + 1;

/** 첨부 문서를 받아 zip 자리에 둔다. 돌려주는 값: 일정 번호 → 문서 번호 → zip 안 경로 */
export async function collectFiles(
  projectId: number,
  plan: TimelinePlanItem[],
  details: Map<number, TimelineDetail>,
  files: Record<string, Uint8Array>,
): Promise<Map<number, Map<number, string>>> {
  const where = new Map<number, Map<number, string>>();
  const { t } = exportText();
  for (const it of plan) {
    const tl = details.get(it.id)!;
    const dir = [...it.dir, safeFileName(t("docsFolder", { name: it.file }))];
    const used = new Set<string>();
    for (const item of tl.items) {
      for (const f of item.files) {
        const res = await fetch(fileUrl(`/api/projects/${projectId}/timelines/${it.id}`, item.id, f.id), { credentials: "same-origin" });
        if (!res.ok) throw new Error(`file ${f.id}: ${res.status}`);
        let name = safeFileName(f.name);
        const dot = name.lastIndexOf(".");
        for (let i = 2; used.has(name.toLowerCase()); i++) name = dot > 0 ? `${f.name.slice(0, dot)} (${i})${f.name.slice(dot)}` : `${f.name} (${i})`;
        used.add(name.toLowerCase());
        const path = [...dir, name].join("/");
        files[path] = new Uint8Array(await res.arrayBuffer());
        const m = where.get(item.id) ?? new Map<number, string>();
        m.set(f.id, path);
        where.set(item.id, m);
      }
    }
  }
  return where;
}

function statusName(s: TimelineStatus): string {
  return exportText().t(`status.${s}`);
}

// ---------------------------------------------------------------- HTML (HTML 파일 · PDF 인쇄)

export const TIMELINE_CSS = `
.tlc { margin: 12px 0 20px; font-size: 13px; }
.tlc .r { display: flex; align-items: center; height: 26px; border-bottom: 1px solid #eef0f3; }
.tlc .n { width: 32%; flex: none; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; padding-right: 8px; }
.tlc .k { position: relative; flex: 1; height: 100%; }
.tlc .b { position: absolute; top: 7px; height: 12px; border-radius: 3px; min-width: 3px; }
.tlc .today { position: absolute; top: 0; bottom: 0; width: 2px; background: #dc2626; }
.tlc .scale { display: flex; justify-content: space-between; color: #6b778c; font-size: 11px; margin-left: 32%; }
.tl-status { white-space: nowrap; } .tl-status i { display: inline-block; width: 9px; height: 9px; border-radius: 2px; margin-right: 5px; }
td.num { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; } td.d { white-space: nowrap; font-variant-numeric: tabular-nums; }
td.body { white-space: pre-line; }
`;

function chartHtml(tl: TimelineDetail): string {
  if (!tl.items.length) return "";
  const { t } = exportText();
  const starts = tl.items.map((i) => Date.parse(i.start_date));
  const ends = tl.items.map((i) => Date.parse(i.end_date) + DAY);
  const today = Date.parse(tl.today);
  const min = Math.min(...starts, today);
  const max = Math.max(...ends, today + DAY);
  const pct = (x: number) => ((x - min) / (max - min)) * 100;
  const rows = tl.items
    .map((i) => {
      const s = Date.parse(i.start_date);
      const e = Date.parse(i.end_date) + DAY;
      return `<div class="r"><div class="n" title="${escapeHtml(i.title)}">${escapeHtml(i.title)}</div><div class="k"><span class="b" style="left:${pct(s).toFixed(2)}%;width:${(pct(e) - pct(s)).toFixed(2)}%;background:${STATUS_STYLE[i.status].bar}" title="${escapeHtml(`${statusName(i.status)} · ${i.start_date} ~ ${i.end_date}`)}"></span><span class="today" style="left:${pct(today).toFixed(2)}%"></span></div></div>`;
    })
    .join("");
  const iso = (x: number) => new Date(x).toISOString().slice(0, 10);
  return `<div class="tlc" role="img" aria-label="${escapeHtml(t("timelineChart", { name: tl.name }))}">${rows}<div class="scale"><span>${iso(min)}</span><span style="color:#dc2626">${escapeHtml(t("today", { date: tl.today }))}</span><span>${iso(max - DAY)}</span></div></div>`;
}

/** 일정 표 · 차트. href: 문서를 링크할 상대 주소 (없으면 이름만) */
export function timelineHtml(tl: TimelineDetail, href?: (itemId: number, fileId: number) => string | null): string {
  const { t } = exportText();
  const head = COLS.map((k) => `<th>${escapeHtml(t(k))}</th>`).join("");
  const body = tl.items
    .map((i) => {
      const docs = i.files
        .map((f) => {
          const to = href?.(i.id, f.id);
          return to ? `<a href="${escapeHtml(to)}">${escapeHtml(f.name)}</a>` : escapeHtml(f.name);
        })
        .join("<br>");
      return `<tr><td>${escapeHtml(i.title)}</td><td class="tl-status"><i style="background:${STATUS_STYLE[i.status].bar}"></i>${escapeHtml(statusName(i.status))}</td><td class="d">${i.start_date}</td><td class="d">${i.end_date}</td><td class="num">${escapeHtml(t("tl.days", { n: spanDays(i) }))}</td><td class="body">${escapeHtml(i.body)}</td><td>${docs}</td></tr>`;
    })
    .join("");
  const table = tl.items.length ? `<div class="tw"><table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>` : `<p class="meta">${escapeHtml(t("tl.empty"))}</p>`;
  return `${chartHtml(tl)}${table}`;
}

export function timelineMeta(tl: TimelineDetail, origin: string, projectId: number): string {
  const { t } = exportText();
  const url = `${origin}/projects/${projectId}/timelines/${tl.id}`;
  const marker = "\u0000URL\u0000";
  const text = escapeHtml(t("timelineMeta", { count: tl.items.length, today: tl.today, url: marker }));
  return `<p class="meta">${text.replace(marker, `<a href="${escapeHtml(url)}">${escapeHtml(url)}</a>`)}</p>`;
}

// ---------------------------------------------------------------- Word

export function timelineDocx(tl: TimelineDetail, it: TimelinePlanItem, origin: string, projectId: number, pageBreak: boolean): (Paragraph | Table)[] {
  const { t } = exportText();
  const grey = (text: string) => new TextRun({ text, color: "6B778C", size: 18 });
  const cell = (text: string, opts: { bold?: boolean; color?: string } = {}) =>
    new TableCell({ children: text.split("\n").map((line) => new Paragraph({ children: [new TextRun({ text: line, bold: opts.bold, color: opts.color, size: 18 })] })) });
  const out: (Paragraph | Table)[] = [
    new Paragraph({ heading: HeadingLevel.HEADING_1, pageBreakBefore: pageBreak, children: [new TextRun(`${it.number}  ${tl.name}`)] }),
    new Paragraph({ children: [grey(t("timelineMeta", { count: tl.items.length, today: tl.today, url: `${origin}/projects/${projectId}/timelines/${tl.id}` }))] }),
  ];
  if (!tl.items.length) return [...out, new Paragraph({ children: [grey(t("tl.empty"))] })];
  const head = COLS.map((k) => cell(t(k), { bold: true }));
  const rows = tl.items.map(
    (i) =>
      new TableRow({
        children: [
          cell(i.title),
          cell(`■ ${statusName(i.status)}`, { color: STATUS_STYLE[i.status].bar.slice(1) }),
          cell(i.start_date),
          cell(i.end_date),
          cell(t("tl.days", { n: spanDays(i) })),
          cell(i.body),
          cell(i.files.map((f) => f.name).join("\n")),
        ],
      }),
  );
  out.push(new Table({ width: { size: 100, type: WidthType.PERCENTAGE }, rows: [new TableRow({ tableHeader: true, children: head }), ...rows] }));
  return out;
}

// ---------------------------------------------------------------- Markdown

const mdCell = (s: string) => mdInline(s).replace(/\|/g, "\\|").replace(/\r?\n/g, "<br>");

export function timelineMd(tl: TimelineDetail, it: TimelinePlanItem, href: (itemId: number, fileId: number) => string | null): string {
  const { t } = exportText();
  const cols = COLS.map((k) => t(k));
  let md = `# ${it.number} ${mdInline(tl.name)}\n\n${t("timelineMetaShort", { count: tl.items.length, today: tl.today })}\n\n`;
  if (!tl.items.length) return `${md}${t("tl.empty")}\n`;
  md += `| ${cols.join(" | ")} |\n|${cols.map(() => "---").join("|")}|\n`;
  for (const i of tl.items) {
    const docs = i.files.map((f) => {
      const to = href(i.id, f.id);
      return to ? `[${mdCell(f.name)}](${to})` : mdCell(f.name);
    });
    md += `| ${[mdCell(i.title), statusName(i.status), i.start_date, i.end_date, t("tl.days", { n: spanDays(i) }), mdCell(i.body), docs.join("<br>")].join(" | ")} |\n`;
  }
  return md;
}

/** 감사 로그 — 무엇을 내보냈는지 (이름은 남기지 않는다). 실패해도 이미 만든 파일은 준다 */
export async function logTimelineExport(projectId: number, plan: TimelinePlanItem[], format: string, layout: string, files: number) {
  if (!plan.length) return;
  await api(`/api/projects/${projectId}/timelines/export-log`, {
    method: "POST",
    body: { timeline_ids: plan.map((it) => it.id), format, layout, files },
  }).catch(() => undefined);
}
