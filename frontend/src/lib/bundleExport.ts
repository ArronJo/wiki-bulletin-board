// 전달용 내보내기 — 여러 페이지를 HTML · Word · PDF · Markdown 으로 (2026-11-21 요청자 지시).
// 데이터 관리(백업 · 이전, /admin/data)와 다르다: 사람이 읽을 문서를 타 부서 등에 건네기 위한 것이다.
// - 만드는 것은 브라우저다 (pageExport.ts 와 같은 변환기). 서버는 무엇을 내보냈는지만 감사 로그에 남긴다 (POST /api/pages/export-log)
// - 페이지는 마지막 저장 버전 (GET /api/pages/{id}) — 저장하지 않은 공동 초안은 들어가지 않는다
// - 고른 페이지만. 뺀 페이지의 하위는 바로 위의 포함된 페이지 아래로 올라간다 (번호 · 폴더 모두)
// - 스페이스 타임라인도 고를 수 있다 (2026-12-03, timelineExport.ts) — 페이지 뒤에 'T1' 번호로. 첨부 문서는 페이지별 파일(zip)에만

import type { JSONContent } from "@tiptap/react";
import { zipSync, strToU8 } from "fflate";
import { AlignmentType, Document, HeadingLevel, LevelFormat, Packer, Paragraph, TextRun, type Table } from "docx";
import { api } from "@/lib/api";
import {
  FONT,
  blocks,
  escapeHtml,
  exportText,
  headless,
  loadImages,
  normalize,
  mdInline,
  mdSafeBody,
  safeFileName,
  toBase64,
  wrapTables,
  toDocx,
  toPngIfNeeded,
  type Ctx,
  type Img,
} from "@/lib/pageExport";
import { CALLOUT_CSS } from "@/lib/callout";
import {
  TIMELINE_CSS,
  collectFiles,
  fetchTimelines,
  logTimelineExport,
  timelineDocx,
  timelineHtml,
  timelineMd,
  timelineMeta,
  type TimelineDetail,
  type TimelinePlanItem,
} from "@/lib/timelineExport";
import type { PageDetail, TreeRow } from "@/lib/types";

export type BundleFormat = "html" | "docx" | "pdf" | "md";
export type BundleLayout = "per-page" | "single";

/** 내보낼 페이지 하나 — 트리 순서. number: '1.2', dir: 상위 폴더들, file: 확장자 뺀 파일 이름 */
export type PlanItem = { id: number; title: string; depth: number; number: string; dir: string[]; file: string };

// ---------------------------------------------------------------- 순서 · 번호 · 폴더

export function childrenOf(rows: TreeRow[]): Map<number | null, TreeRow[]> {
  const m = new Map<number | null, TreeRow[]>();
  for (const r of rows) {
    const list = m.get(r.parent_id) ?? [];
    list.push(r);
    m.set(r.parent_id, list);
  }
  for (const list of m.values()) list.sort((a, b) => a.position - b.position || a.id - b.id);
  return m;
}

/** roots 부터 트리 순서로 훑어 고른 것만 계획에 넣는다 */
export function planExport(rows: TreeRow[], roots: number[], selected: Set<number>): PlanItem[] {
  const kids = childrenOf(rows);
  const byId = new Map(rows.map((r) => [r.id, r]));
  const out: PlanItem[] = [];
  const used = new Map<string, Set<string>>(); // 폴더 → 쓴 파일 이름 (대소문자 무시)

  function unique(dir: string[], name: string): string {
    const key = dir.join("/");
    const set = used.get(key) ?? new Set<string>();
    used.set(key, set);
    let n = name;
    for (let i = 2; set.has(n.toLowerCase()); i++) n = `${name} (${i})`;
    set.add(n.toLowerCase());
    return n;
  }

  // counter: 같은 단계 번호 세기 — 뺀 페이지의 하위가 올라오면 형제들과 같은 세기를 이어 쓴다
  function walk(ids: number[], parentNumber: string, depth: number, dir: string[], counter = { n: 0 }) {
    for (const id of ids) {
      const row = byId.get(id);
      if (!row) continue;
      const childIds = (kids.get(id) ?? []).map((r) => r.id);
      if (selected.has(id)) {
        const number = parentNumber ? `${parentNumber}.${++counter.n}` : String(++counter.n);
        const file = unique(dir, safeFileName(row.title));
        out.push({ id, title: row.title, depth, number, dir, file });
        walk(childIds, number, depth + 1, [...dir, file]);
      } else {
        // 뺀 페이지 — 하위는 이 자리(같은 번호 단계 · 같은 폴더)로 올라온다
        walk(childIds, parentNumber, depth, dir, counter);
      }
    }
  }
  walk(roots, "", 0, []);
  return out;
}

// ---------------------------------------------------------------- 불러오기 · 공통 손질

export type Progress = (done: number, total: number) => void;

async function fetchPages(plan: PlanItem[], onProgress: Progress): Promise<Map<number, PageDetail>> {
  const out = new Map<number, PageDetail>();
  for (const [i, it] of plan.entries()) {
    out.set(it.id, await api<PageDetail>(`/api/pages/${it.id}`, { fresh: true }));
    onProgress(i + 1, plan.length);
  }
  return out;
}

/** 위키 안 링크(normalize 가 '<origin>/pages/<id>…' 로 만든 것)를 바꾼다. f 가 null 을 주면 그대로 (위키 주소) */
function rewriteLinks(node: JSONContent, origin: string, f: (id: number, rest: string) => string | null): JSONContent {
  const out: JSONContent = { ...node };
  if (node.marks) {
    out.marks = node.marks.map((m) => {
      if (m.type !== "link" || typeof m.attrs?.href !== "string") return m;
      const hit = m.attrs.href.startsWith(`${origin}/pages/`) ? m.attrs.href.slice(origin.length + 7).match(/^(\d+)(.*)$/) : null;
      const to = hit ? f(Number(hit[1]), hit[2]) : null;
      return to === null ? m : { ...m, attrs: { ...m.attrs, href: to, target: null } };
    });
  }
  if (node.content) out.content = node.content.map((c) => rewriteLinks(c, origin, f));
  return out;
}

function relPath(fromDir: string[], toDir: string[], file: string): string {
  return "../".repeat(fromDir.length) + [...toDir, file].map(encodeURIComponent).join("/");
}

function nowText(): string {
  return new Date().toLocaleString(exportText().locale);
}

type Common = {
  origin: string; rows: TreeRow[]; spaceName: string; title: string; exporter: string;
  projectId: number; timelines: TimelinePlanItem[]; tlData: Map<number, TimelineDetail>;
};

/** 목차 한 줄 — 페이지와 타임라인을 같은 목차에 둔다 */
type TocEntry = { depth: number; number: string; title: string; href: string };

/** 공통 손질 — 위키 고유 요소 바꾸기(하위 목록 · 카드 · 지도 · 이미지 줄 · 이미지 설명) */
function prepared(page: PageDetail, c: Common): JSONContent {
  return normalize(page.body, page.id, c.rows, c.origin)[0];
}

// ---------------------------------------------------------------- HTML

const HTML_CSS = `
body { font-family: ${FONT}; max-width: 880px; margin: 40px auto; padding: 0 20px; line-height: 1.7; color: #172b4d; word-break: keep-all; overflow-wrap: anywhere; }
img { max-width: 100%; height: auto; }
.tw { overflow-x: auto; } table { border-collapse: collapse; width: 100%; } th, td { border: 1px solid #c1c7d0; padding: 6px 10px; vertical-align: top; } th { background: #f4f5f7; text-align: left; }
table[data-borderless] > tbody > tr > :is(th, td) { border-color: transparent; }
blockquote { border-left: 3px solid #c1c7d0; margin-left: 0; padding-left: 1em; color: #42526e; }
pre { background: #0f172a; color: #e2e8f0; padding: 12px 16px; border-radius: 6px; overflow-x: auto; } code { font-family: Consolas, "D2Coding", monospace; } :not(pre) > code { background: #f1f5f9; padding: 0 4px; border-radius: 3px; }
.meta { color: #6b778c; font-size: 13px; } .nav { font-size: 13px; margin-bottom: 8px; } a { color: #0052cc; }
.toc ol { list-style: none; padding-left: 1.25em; } .toc > ol { padding-left: 0; } .toc .num { color: #6b778c; margin-right: .5em; font-variant-numeric: tabular-nums; }
.cover { border-bottom: 2px solid #172b4d; padding-bottom: 16px; margin-bottom: 24px; }
.cover h1 { margin: 0 0 8px; font-size: 30px; }
section.page { border-top: 1px solid #dfe1e6; margin-top: 40px; padding-top: 8px; }
h1.pt .num, h1 .num { color: #6b778c; margin-right: .4em; font-weight: 600; }
@media print {
  @page { size: A4; margin: 18mm 16mm; }
  body { max-width: none; margin: 0; padding: 0; font-size: 10.5pt; }
  .cover { break-after: page; border: 0; } .toc { break-after: page; }
  section.page { break-before: page; border: 0; margin-top: 0; padding-top: 0; }
  .tw { overflow: visible; } table { width: 100% !important; min-width: 0 !important; } /* 넓힌 표도 종이 폭에 맞춘다 */ /* i18n-ok — CSS 주석 */
  pre, table, img, blockquote { break-inside: avoid-page; }
  h1, h2, h3, h4 { break-after: avoid-page; }
  * { print-color-adjust: exact; -webkit-print-color-adjust: exact; }
  a { color: inherit; text-decoration: none; }
}${CALLOUT_CSS}${TIMELINE_CSS}`;

function htmlDoc(title: string, inner: string): string {
  return `<!doctype html>
<html lang="${exportText().locale}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${escapeHtml(title)}</title>
<style>${HTML_CSS}</style>
</head>
<body>
${inner}
</body>
</html>
`;
}

/** 본문 HTML — 표는 가로 스크롤 틀로 감싸고, 제목은 shift 단계만큼 내린다 */
function bodyHtml(body: JSONContent, shift: number): string {
  const ed = headless(body, false);
  let html = ed.getHTML();
  ed.destroy();
  if (shift) html = html.replace(/<(\/?)h([1-5])(\s|>)/g, (_, slash, n, tail) => `<${slash}h${Math.min(6, Number(n) + shift)}${tail}`);
  return wrapTables(html);
}

function tocHtml(plan: TocEntry[]): string {
  // 깊이에 따라 중첩 목록
  let html = "<ol>";
  let depth = 0;
  for (const [i, it] of plan.entries()) {
    while (depth < it.depth) {
      html += "<ol>";
      depth++;
    }
    while (depth > it.depth) {
      html += "</li></ol>";
      depth--;
    }
    if (i > 0 && plan[i - 1].depth >= it.depth) html += "</li>";
    html += `<li><a href="${escapeHtml(it.href)}"><span class="num">${it.number}</span>${escapeHtml(it.title)}</a>`;
  }
  while (depth > 0) {
    html += "</li></ol>";
    depth--;
  }
  return `${html}</li></ol>`;
}

function coverText(c: Common, count: number): string {
  const { t } = exportText();
  const base = t("coverMeta", { space: c.spaceName, count, time: nowText(), exporter: c.exporter });
  return c.timelines.length ? `${base} · ${t("coverTimelines", { count: c.timelines.length })}` : base;
}

function coverHtml(c: Common, count: number): string {
  const { t } = exportText();
  return `<header class="cover"><h1>${escapeHtml(c.title)}</h1>
<p class="meta">${escapeHtml(coverText(c, count))}<br>
${escapeHtml(t("coverNote", { origin: c.origin }))}</p></header>`;
}

function pageMeta(page: PageDetail, c: Common): string {
  const { locale, t } = exportText();
  const url = `${c.origin}/pages/${page.id}`;
  // 글자는 모두 이스케이프한 뒤 원본 주소 자리에만 링크를 넣는다
  const marker = "\u0000URL\u0000";
  const text = escapeHtml(t("pageMeta", { author: page.author.name, editor: page.updated_by.name, time: new Date(page.updated_at).toLocaleString(locale), version: page.version_no, url: marker }));
  return `<p class="meta">${text.replace(marker, `<a href="${escapeHtml(url)}">${escapeHtml(url)}</a>`)}</p>`;
}

/** 목차 — 페이지 다음에 타임라인 */
function toc(plan: PlanItem[], c: Common, pageHref: (it: PlanItem) => string, tlHref: (it: TimelinePlanItem) => string): TocEntry[] {
  return [
    ...plan.map((it) => ({ depth: it.depth, number: it.number, title: it.title, href: pageHref(it) })),
    ...c.timelines.map((it) => ({ depth: it.depth, number: it.number, title: it.name, href: tlHref(it) })),
  ];
}

/** 페이지별 HTML — zip: 목차 index.html + 트리 그대로 폴더 + images/ */
async function htmlPerPage(plan: PlanItem[], pages: Map<number, PageDetail>, c: Common): Promise<Blob> {
  const files: Record<string, Uint8Array> = {};
  const where = new Map(plan.map((it) => [it.id, it]));
  const images = new Map<string, Img>();
  for (const it of plan) {
    const page = pages.get(it.id)!;
    const body = rewriteLinks(prepared(page, c), c.origin, (id, rest) => {
      const t = where.get(id);
      return t ? relPath(it.dir, t.dir, `${t.file}.html`) + rest.replace(/^[^#]*/, "") : null;
    });
    for (const [src, im] of await loadImages(body)) images.set(src, im);
    // 편집기에는 원래 주소를 준다 (상대 주소면 화면에 없는 이미지를 불러와 404) — 만든 HTML 글자에서 바꾼다
    let inner = bodyHtml(body, 0);
    for (const [src, im] of images) inner = inner.split(`src="${src}"`).join(`src="${"../".repeat(it.dir.length)}images/${encodeURIComponent(im.name)}"`);
    const nav = `<p class="nav"><a href="${"../".repeat(it.dir.length)}index.html">${escapeHtml(exportText().t("backToToc"))}</a> · ${escapeHtml(c.title)}</p>`;
    files[[...it.dir, `${it.file}.html`].join("/")] = strToU8(
      htmlDoc(page.title, `${nav}<h1><span class="num">${it.number}</span>${escapeHtml(page.title)}</h1>${pageMeta(page, c)}${inner}`),
    );
  }
  for (const im of images.values()) files[`images/${im.name}`] = im.data;
  const docs = await collectFiles(c.projectId, c.timelines, c.tlData, files);
  for (const it of c.timelines) {
    const tl = c.tlData.get(it.id)!;
    const nav = `<p class="nav"><a href="${"../".repeat(it.dir.length)}index.html">${escapeHtml(exportText().t("backToToc"))}</a> · ${escapeHtml(c.title)}</p>`;
    const href = (item: number, f: number) => {
      const to = docs.get(item)?.get(f);
      return to ? "../".repeat(it.dir.length) + to.split("/").map(encodeURIComponent).join("/") : null;
    };
    files[[...it.dir, `${it.file}.html`].join("/")] = strToU8(
      htmlDoc(tl.name, `${nav}<h1><span class="num">${it.number}</span>${escapeHtml(tl.name)}</h1>${timelineMeta(tl, c.origin, c.projectId)}${timelineHtml(tl, href)}`),
    );
  }
  const path = (dir: string[], file: string) => [...dir, file].map(encodeURIComponent).join("/");
  files["index.html"] = strToU8(
    htmlDoc(c.title, `${coverHtml(c, plan.length)}<nav class="toc"><h2>${escapeHtml(exportText().t("toc"))}</h2>${tocHtml(toc(plan, c, (it) => path(it.dir, `${it.file}.html`), (it) => path(it.dir, `${it.file}.html`)))}</nav>`),
  );
  return new Blob([zipSync(files) as BlobPart], { type: "application/zip" });
}

/** 한 문서 HTML — 표지 + 목차(문서 안 링크) + 페이지. images: data(파일 하나로) · url(인쇄 화면 — 이미 받은 것을 다시 쓴다) */
async function htmlSingle(plan: PlanItem[], pages: Map<number, PageDetail>, c: Common, images: "data" | "url"): Promise<string> {
  const included = new Set(plan.map((it) => it.id));
  let sections = "";
  for (const it of plan) {
    const page = pages.get(it.id)!;
    const body = rewriteLinks(prepared(page, c), c.origin, (id) => (included.has(id) ? `#p-${id}` : null));
    let inner = bodyHtml(body, 1);
    if (images === "data") {
      for (const [src, im] of await loadImages(body)) inner = inner.split(`src="${src}"`).join(`src="data:${im.mime};base64,${toBase64(im.data)}"`);
    } else {
      inner = inner.replace(/src="\/api\//g, `src="${c.origin}/api/`);
    }
    sections += `<section class="page" id="p-${it.id}"><h1 class="pt"><span class="num">${it.number}</span>${escapeHtml(page.title)}</h1>${pageMeta(page, c)}${inner}</section>\n`;
  }
  for (const it of c.timelines) {
    const tl = c.tlData.get(it.id)!;
    sections += `<section class="page" id="t-${it.id}"><h1 class="pt"><span class="num">${it.number}</span>${escapeHtml(tl.name)}</h1>${timelineMeta(tl, c.origin, c.projectId)}${timelineHtml(tl)}</section>\n`;
  }
  return htmlDoc(c.title, `${coverHtml(c, plan.length)}<nav class="toc"><h2>${escapeHtml(exportText().t("toc"))}</h2>${tocHtml(toc(plan, c, (it) => `#p-${it.id}`, (it) => `#t-${it.id}`))}</nav>${sections}`);
}

/** PDF — 인쇄용 화면을 보이지 않는 틀에 띄우고 브라우저 인쇄 창을 연다 ('PDF로 저장' 을 고른다) */
async function printHtml(html: string): Promise<void> {
  const frame = document.createElement("iframe");
  frame.setAttribute("aria-hidden", "true");
  frame.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0;visibility:hidden";
  document.body.appendChild(frame);
  await new Promise<void>((ok) => {
    frame.onload = () => ok();
    frame.srcdoc = html;
  });
  const doc = frame.contentDocument!;
  // 이미지가 다 들어온 뒤에 인쇄해야 빈 칸이 안 생긴다
  await Promise.all(
    Array.from(doc.images).map((img) => (img.complete ? null : new Promise((ok) => { img.onload = img.onerror = ok; }))),
  );
  const win = frame.contentWindow!;
  const cleanup = () => setTimeout(() => frame.remove(), 1000);
  win.addEventListener("afterprint", cleanup, { once: true });
  setTimeout(() => frame.isConnected && frame.remove(), 10 * 60_000); // afterprint 가 안 오는 브라우저 대비
  win.focus();
  win.print();
}

// ---------------------------------------------------------------- Word

async function docxSingle(plan: PlanItem[], pages: Map<number, PageDetail>, c: Common): Promise<Blob> {
  const images = new Map<string, Img>();
  const bodies = new Map<number, JSONContent>();
  for (const it of plan) {
    const body = prepared(pages.get(it.id)!, c);
    bodies.set(it.id, body);
    for (const [src, im] of await loadImages(body)) images.set(src, im);
  }
  const converted = new Map<string, { type: "png" | "jpg" | "gif"; data: Uint8Array }>();
  for (const [src, im] of images) converted.set(src, await toPngIfNeeded(im));
  const ctx: Ctx = { images, converted, orderedLists: 0, headingShift: 1 };
  const { locale, t } = exportText();
  const grey = (text: string) => new TextRun({ text, color: "6B778C", size: 18 });
  const children: (Paragraph | Table)[] = [
    new Paragraph({ heading: HeadingLevel.TITLE, children: [new TextRun(c.title)] }),
    new Paragraph({ children: [grey(coverText(c, plan.length))] }),
    new Paragraph({ children: [grey(t("coverNote", { origin: c.origin }))] }),
    new Paragraph({ spacing: { before: 360 }, children: [new TextRun({ text: t("toc"), bold: true, size: 28 })] }),
    ...toc(plan, c, () => "", () => "").map((it) => new Paragraph({ indent: { left: 360 * it.depth }, children: [new TextRun({ text: `${it.number}  `, color: "6B778C" }), new TextRun(it.title)] })),
  ];
  for (const it of plan) {
    const page = pages.get(it.id)!;
    children.push(
      new Paragraph({ heading: HeadingLevel.HEADING_1, pageBreakBefore: true, children: [new TextRun(`${it.number}  ${page.title}`)] }),
      new Paragraph({ children: [grey(t("pageMeta", { author: page.author.name, editor: page.updated_by.name, time: new Date(page.updated_at).toLocaleString(locale), version: page.version_no, url: `${c.origin}/pages/${page.id}` }))] }),
      ...blocks(bodies.get(it.id)!.content, ctx),
    );
  }
  for (const it of c.timelines) children.push(...timelineDocx(c.tlData.get(it.id)!, it, c.origin, c.projectId, true));
  const doc = new Document({
    creator: c.exporter,
    title: c.title,
    styles: { default: { document: { run: { font: "Malgun Gothic" } } } },
    numbering: {
      config: [
        {
          reference: "ordered",
          levels: Array.from({ length: 9 }, (_, i) => ({ level: i, format: LevelFormat.DECIMAL, text: `%${i + 1}.`, alignment: AlignmentType.START, style: { paragraph: { indent: { left: 720 * (i + 1), hanging: 360 } } } })),
        },
      ],
    },
    sections: [{ children }],
  });
  return Packer.toBlob(doc);
}

async function docxPerPage(plan: PlanItem[], pages: Map<number, PageDetail>, c: Common): Promise<Blob> {
  const files: Record<string, Uint8Array> = {};
  for (const it of plan) {
    const page = pages.get(it.id)!;
    const body = prepared(page, c); // 위키 안 링크는 위키 주소 그대로 (Word 끼리 상대 링크는 열리지 않는 경우가 많다)
    const blob = await toDocx(page, body, await loadImages(body), c.origin);
    files[[...it.dir, `${it.file}.docx`].join("/")] = new Uint8Array(await blob.arrayBuffer());
  }
  await collectFiles(c.projectId, c.timelines, c.tlData, files); // Word 끼리 링크는 열리지 않는 경우가 많다 — 문서는 같은 폴더에 둔다
  for (const it of c.timelines) {
    const doc = new Document({
      creator: c.exporter,
      title: it.name,
      styles: { default: { document: { run: { font: "Malgun Gothic" } } } },
      sections: [{ children: timelineDocx(c.tlData.get(it.id)!, it, c.origin, c.projectId, false) }],
    });
    files[[...it.dir, `${it.file}.docx`].join("/")] = new Uint8Array(await (await Packer.toBlob(doc)).arrayBuffer());
  }
  return new Blob([zipSync(files) as BlobPart], { type: "application/zip" });
}

// ---------------------------------------------------------------- Markdown (페이지별만)

async function mdPerPage(plan: PlanItem[], pages: Map<number, PageDetail>, c: Common): Promise<Blob> {
  const files: Record<string, Uint8Array> = {};
  const where = new Map(plan.map((it) => [it.id, it]));
  for (const it of plan) {
    const page = pages.get(it.id)!;
    const body = rewriteLinks(prepared(page, c), c.origin, (id, rest) => {
      const t = where.get(id);
      return t ? relPath(it.dir, t.dir, `${t.file}.md`) + rest.replace(/^[^#]*/, "") : null;
    });
    const images = await loadImages(body);
    const ed = headless(mdSafeBody(body), true);
    let md = `# ${it.number} ${mdInline(page.title)}\n\n${ed.getMarkdown()}\n`;
    ed.destroy();
    for (const [src, im] of images) {
      md = md.split(`](${src}`).join(`](${"../".repeat(it.dir.length)}images/${im.name}`);
      files[`images/${im.name}`] = im.data;
    }
    files[[...it.dir, `${it.file}.md`].join("/")] = strToU8(md);
  }
  const docs = await collectFiles(c.projectId, c.timelines, c.tlData, files);
  for (const it of c.timelines) {
    const href = (item: number, f: number) => {
      const to = docs.get(item)?.get(f);
      return to ? "../".repeat(it.dir.length) + to.split("/").map(encodeURIComponent).join("/") : null;
    };
    files[[...it.dir, `${it.file}.md`].join("/")] = strToU8(timelineMd(c.tlData.get(it.id)!, it, href));
  }
  return new Blob([zipSync(files) as BlobPart], { type: "application/zip" });
}

// ---------------------------------------------------------------- 진입

export type BundleRequest = {
  rows: TreeRow[];
  plan: PlanItem[];
  format: BundleFormat;
  layout: BundleLayout;
  spaceName: string;
  title: string; // 표지 · 파일 이름 (페이지에서 열었으면 그 페이지 제목, 스페이스면 스페이스 이름)
  exporter: string;
  projectId: number;
  timelines: TimelinePlanItem[]; // 스페이스 타임라인 (없으면 빈 목록)
};

/** 만들어서 돌려준다. PDF 는 인쇄 창을 열고 null */
export async function exportBundle(req: BundleRequest, onProgress: Progress): Promise<{ blob: Blob; fileName: string } | null> {
  const tlData = await fetchTimelines(req.projectId, req.timelines);
  const c: Common = { origin: window.location.origin, rows: req.rows, spaceName: req.spaceName, title: req.title, exporter: req.exporter, projectId: req.projectId, timelines: req.timelines, tlData };
  const pages = await fetchPages(req.plan, onProgress);
  const base = safeFileName(req.title);
  let out: { blob: Blob; fileName: string } | null;
  if (req.format === "pdf") {
    await printHtml(await htmlSingle(req.plan, pages, c, "url"));
    out = null;
  } else if (req.format === "html") {
    out = req.layout === "single"
      ? { blob: new Blob([await htmlSingle(req.plan, pages, c, "data")], { type: "text/html;charset=utf-8" }), fileName: `${base}.html` }
      : { blob: await htmlPerPage(req.plan, pages, c), fileName: `${base} (HTML).zip` };
  } else if (req.format === "docx") {
    out = req.layout === "single"
      ? { blob: await docxSingle(req.plan, pages, c), fileName: `${base}.docx` }
      : { blob: await docxPerPage(req.plan, pages, c), fileName: `${base} (Word).zip` };
  } else {
    out = { blob: await mdPerPage(req.plan, pages, c), fileName: `${base} (Markdown).zip` };
  }
  // 무엇을 내보냈는지 감사 로그에 (제목은 남기지 않는다). 실패해도 이미 만든 파일은 준다
  const layout = req.format === "pdf" ? "single" : req.format === "md" ? "per-page" : req.layout;
  if (req.plan.length) {
    await api("/api/pages/export-log", { method: "POST", body: { page_ids: req.plan.map((it) => it.id), format: req.format, layout } }).catch(() => undefined);
  }
  const fileCount = layout === "per-page" ? [...tlData.values()].reduce((n, tl) => n + tl.items.reduce((m, i) => m + i.files.length, 0), 0) : 0;
  await logTimelineExport(req.projectId, req.timelines, req.format, layout, fileCount);
  return out;
}
