// 페이지 한 개를 Markdown · HTML · Word(.docx) 로 내보낸다 (FR-100, docs/design/06 §4-14).
// 변환은 검증된 패키지가 한다 — HTML: Tiptap getHTML(), Markdown: @tiptap/markdown, Word: docx, zip: fflate.
// 여기서 하는 일은 ① 위키 고유 요소(하위 페이지 목록 블록)를 일반 목록으로 바꾸고 ② 이미지를 파일에 담고 ③ 형식별로 부르는 것뿐이다.
// 내보내기는 브라우저 안에서만 한다 — 화면이 이미 받은 본문 · 이미지를 쓰고 서버에 새 파일을 만들지 않는다.

import { Editor, type JSONContent } from "@tiptap/react";
import { createTranslator } from "next-intl";
import { Markdown } from "@tiptap/markdown";
import { zipSync, strToU8 } from "fflate";
import {
  AlignmentType,
  BorderStyle,
  Document,
  ExternalHyperlink,
  HeadingLevel,
  ImageRun,
  LevelFormat,
  Packer,
  Paragraph,
  ShadingType,
  Table,
  TableBorders,
  TableCell,
  TableRow,
  TextRun,
  WidthType,
  type ParagraphChild,
} from "docx";
import { wikiExtensions } from "@/lib/extensions";
import { mapOpenUrl } from "@/components/MapBlock";
import { imageBorder } from "@/lib/imageBorder";
import { CALLOUT_CSS, CALLOUT_KINDS, calloutKind, calloutsToQuotes } from "@/lib/callout";
import type { PageDetail, TreeRow } from "@/lib/types";
import { DEFAULT_LOCALE, isLocale, MESSAGES, type Locale } from "../../messages";

export type ExportFormat = "md" | "html" | "docx";
export type Img = { name: string; mime: string; data: Uint8Array; width: number; height: number };

export const FONT = "'Pretendard Variable', Pretendard, -apple-system, BlinkMacSystemFont, system-ui, 'Apple SD Gothic Neo', 'Noto Sans KR', 'Malgun Gothic', sans-serif";

/** 내보낸 파일에 적는 글자 · 날짜 — 내보내는 때의 화면 언어(<html lang>)를 따른다 (messages/{ko,en}/pages.json exportFile.*) */
export function exportText() {
  const lang = typeof document === "undefined" ? null : document.documentElement.lang;
  const locale: Locale = isLocale(lang) ? lang : DEFAULT_LOCALE;
  return { locale, t: createTranslator({ locale, messages: MESSAGES[locale], namespace: "pages.exportFile" }) };
}

/** 파일 이름에 쓸 수 없는 글자를 뺀다.
 *  점만으로 된 이름('.' · '..')은 zip 안에서 폴더를 거슬러 오르는 경로가 된다 — 점을 밑줄로 바꾼다.
 *  끝의 점 · 빈칸은 Windows 가 조용히 떼어 내 다른 이름과 겹치므로 미리 뗀다 */
export function safeFileName(title: string): string {
  const cleaned = title.replace(/[\\/:*?"<>|\u0000-\u001f]/g, "_").trim().slice(0, 120);
  const name = cleaned.replace(/[. ]+$/, "");
  if (name) return name;
  return cleaned ? cleaned.replace(/[. ]/g, "_") : "page";
}

/** Markdown 한 줄 글자(제목 · 표 칸)에 넣을 값 — 제목 등에 든 HTML 태그 · 링크 문법이 내보낸 .md 에서 살아나지 않게 한다 */
export function mdInline(s: string): string {
  return s.replace(/[\\`*_[\]<>]/g, (ch) => (ch === "<" ? "&lt;" : ch === ">" ? "&gt;" : "\\" + ch));
}

/** Markdown 주소 칸 — 괄호 · 꺾쇠 · 따옴표 · 공백을 %로 바꾼다. 그대로 두면 `)` 로 링크를 닫고 뒤에 HTML 을 이어 붙여,
 *  내보낸 .md 를 HTML 을 그리는 보기 도구로 열면 그 HTML 이 살아났다 (6차 F28) */
function mdUrl(u: unknown): unknown {
  return typeof u === "string" ? u.replace(/[ ()<>"'\\]/g, (ch) => "%" + ch.charCodeAt(0).toString(16).toUpperCase().padStart(2, "0")) : u;
}

/** Markdown 으로 바꾸기 전에 링크 주소 · 이미지 주소 · 설명 · 제목을 Markdown 에 안전한 글자로 바꾼 사본 (6차 F28).
 *  편집기의 Markdown 변환은 글자 칸만 피하고 이 칸들은 그대로 쓴다 */
export function mdSafeBody(node: JSONContent): JSONContent {
  const out: JSONContent = { ...node };
  if (node.marks) out.marks = node.marks.map((m) => (m.type === "link" && m.attrs ? { ...m, attrs: { ...m.attrs, href: mdUrl(m.attrs.href) } } : m));
  if (node.attrs && (node.type === "image" || node.type === "captionedImage")) {
    const a = node.attrs;
    out.attrs = { ...a, src: mdUrl(a.src),
      ...(typeof a.alt === "string" ? { alt: mdInline(a.alt).replace(/"/g, "&quot;") } : {}),
      ...(typeof a.title === "string" ? { title: mdInline(a.title).replace(/"/g, "&quot;") } : {}) };
  }
  if (node.content) out.content = node.content.map(mdSafeBody);
  return out;
}

/** 본문 HTML 의 표마다 가로 스크롤 상자를 씌운다.
 *  글자로 바꿔치기하지 않는다 — 속성 값(이미지 설명 등)에 '<table' 이 들어 있으면 그 자리에 따옴표가 끼어들어
 *  속성이 닫히고, 뒤따르는 글자가 태그로 살아난다 (내보낸 파일에는 CSP 가 없다). <template> 은 불러오거나 실행하지 않는다 */
export function wrapTables(html: string): string {
  const tpl = document.createElement("template");
  tpl.innerHTML = html;
  tpl.content.querySelectorAll("table").forEach((table) => {
    const box = document.createElement("div");
    box.className = "tw";
    table.replaceWith(box);
    box.appendChild(table);
  });
  return tpl.innerHTML;
}

// ---------- 공통: 위키 고유 요소 바꾸기 · 이미지 모으기 ----------

/** 하위 페이지 목록 블록 → "하위 페이지" 문단 + 링크 목록 (지금 트리 기준). 위키 안 링크는 절대 주소로 */
export function normalize(node: JSONContent, pageId: number, rows: TreeRow[], origin: string): JSONContent[] {
  if (node.type === "childPages") {
    const { t } = exportText();
    const children = rows.filter((r) => r.parent_id === pageId).sort((a, b) => a.position - b.position || a.id - b.id);
    if (!children.length) return [{ type: "paragraph", content: [{ type: "text", text: t("noChildren") }] }];
    return [
      { type: "paragraph", content: [{ type: "text", text: t("children"), marks: [{ type: "bold" }] }] },
      {
        type: "bulletList",
        content: children.map((c) => ({
          type: "listItem",
          content: [{ type: "paragraph", content: [{ type: "text", text: c.title, marks: [{ type: "link", attrs: { href: `${origin}/pages/${c.id}` } }] }] }],
        })),
      },
    ];
  }
  if (node.type === "linkInline") {
    const href = String(node.attrs?.href ?? "");
    return [{ type: "text", text: href, marks: [{ type: "link", attrs: { href } }] }];
  }
  if (node.type === "imageRow") {
    // 나란히 블록 → 안의 이미지를 차례로 (Markdown · Word 에는 가로 배치가 없다)
    return (node.content ?? []).flatMap((c) => normalize(c, pageId, rows, origin));
  }
  if (node.type === "googleMap") {
    // 지도 블록 → '지도: 검색어' 링크 한 줄 (내보낸 파일에는 iframe 을 넣지 않는다). 캡처 이미지가 있으면 그 앞에 이미지
    const { t } = exportText();
    const q = String(node.attrs?.q ?? "");
    const text = node.attrs?.address ? t("mapWithAddress", { q, address: String(node.attrs.address) }) : t("map", { q });
    const link: JSONContent = { type: "paragraph", content: [{ type: "text", text, marks: [{ type: "link", attrs: { href: mapOpenUrl(q) } }] }] };
    // 캡처 이미지가 있으면 그 이미지 + 링크 한 줄 (이미지는 다른 이미지처럼 파일에 담긴다)
    const image = typeof node.attrs?.image === "string" ? node.attrs.image : null;
    return image ? [{ type: "image", attrs: { src: image, alt: t("map", { q }) } }, link] : [link];
  }
  if (node.type === "fileAttachment") {
    // 첨부 파일 칸 → '[첨부 파일] 이름' 한 줄 (파일 자체는 내보낸 파일에 담지 않는다 — 위키의 내려받기로만 준다)
    const { t } = exportText();
    return [{ type: "paragraph", content: [{ type: "text", text: t("attachment", { name: String(node.attrs?.name ?? "") }) }] }];
  }
  if (node.type === "linkCard") {
    // 미리보기 카드 → 주소 링크 한 줄 (내보낸 파일은 서버 캐시를 볼 수 없다)
    const href = String(node.attrs?.href ?? "");
    return [{ type: "paragraph", content: [{ type: "text", text: href, marks: [{ type: "link", attrs: { href } }] }] }];
  }
  if (node.type === "image" && typeof node.attrs?.caption === "string" && node.attrs.caption) {
    // 이미지 설명 글 → 이미지 아래 기울임 문단 (설명은 이미지 속성이라 HTML · Word · MD 변환이 그리지 않는다)
    const { caption, ...attrs } = node.attrs;
    return [{ ...node, attrs }, { type: "paragraph", content: [{ type: "text", text: String(caption), marks: [{ type: "italic" }] }] }];
  }
  const out: JSONContent = { ...node };
  if (node.marks) {
    out.marks = node.marks.map((m) =>
      m.type === "link" && typeof m.attrs?.href === "string" && m.attrs.href.startsWith("/") ? { ...m, attrs: { ...m.attrs, href: origin + m.attrs.href } } : m,
    );
  }
  if (node.content) out.content = node.content.flatMap((c) => normalize(c, pageId, rows, origin));
  return [out];
}

function imageSrcs(node: JSONContent, acc: Set<string> = new Set()): Set<string> {
  if (node.type === "image" && typeof node.attrs?.src === "string") acc.add(node.attrs.src);
  node.content?.forEach((c) => imageSrcs(c, acc));
  return acc;
}

export async function loadImages(body: JSONContent): Promise<Map<string, Img>> {
  const out = new Map<string, Img>();
  for (const src of imageSrcs(body)) {
    if (!src.startsWith("/api/images/")) continue; // 외부 이미지는 받아 오지 않는다 — 내보낸 문서에도 주소로 남는다 (FR-150)
    const res = await fetch(src, { credentials: "same-origin" });
    if (!res.ok) continue;
    const blob = await res.blob();
    const bitmap = await createImageBitmap(blob);
    out.set(src, { name: src.split("/").pop() ?? "image", mime: blob.type, data: new Uint8Array(await blob.arrayBuffer()), width: bitmap.width, height: bitmap.height });
    bitmap.close();
  }
  return out;
}

export function mapImages(node: JSONContent, f: (src: string) => string): JSONContent {
  const out: JSONContent = { ...node };
  if (node.type === "image" && typeof node.attrs?.src === "string") out.attrs = { ...node.attrs, src: f(node.attrs.src) };
  if (node.content) out.content = node.content.map((c) => mapImages(c, f));
  return out;
}

export function headless(content: JSONContent, withMarkdown: boolean): Editor {
  return new Editor({ extensions: [...wikiExtensions(), ...(withMarkdown ? [Markdown] : [])], content: withMarkdown ? calloutsToQuotes(content) : content });
}

export function toBase64(data: Uint8Array): string {
  let s = "";
  for (let i = 0; i < data.length; i += 0x8000) s += String.fromCharCode(...data.subarray(i, i + 0x8000));
  return btoa(s);
}

export function escapeHtml(s: string): string {
  return s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);
}

// ---------- HTML: 이미지를 data: 로 넣은 파일 하나 ----------

function toHtml(page: PageDetail, body: JSONContent, images: Map<string, Img>, origin: string): Blob {
  const withData = mapImages(body, (src) => {
    const im = images.get(src);
    return im ? `data:${im.mime};base64,${toBase64(im.data)}` : src;
  });
  const ed = headless(withData, false);
  // 열 너비를 넓힌 표가 본문을 밀지 않게 표마다 가로 스크롤 상자로 감싼다
  const inner = wrapTables(ed.getHTML());
  ed.destroy();
  const { locale, t } = exportText();
  const html = `<!doctype html>
<html lang="${locale}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${escapeHtml(page.title)}</title>
<style>
body { font-family: ${FONT}; max-width: 860px; margin: 40px auto; padding: 0 16px; line-height: 1.7; color: #172b4d; }
img { max-width: 100%; height: auto; }
.tw { overflow-x: auto; } table { border-collapse: collapse; width: 100%; } th, td { border: 1px solid #c1c7d0; padding: 6px 10px; vertical-align: top; } th { background: #f4f5f7; text-align: left; } table[data-borderless] > tbody > tr > :is(th, td) { border-color: transparent; }
blockquote { border-left: 3px solid #c1c7d0; margin-left: 0; padding-left: 1em; color: #42526e; }
pre { background: #f4f5f7; padding: 12px 16px; overflow-x: auto; } code { background: #f4f5f7; padding: 0 4px; border-radius: 3px; } pre code { background: none; padding: 0; }
.meta { color: #6b778c; font-size: 13px; }${CALLOUT_CSS}
</style>
</head>
<body>
<h1>${escapeHtml(page.title)}</h1>
<p class="meta">${escapeHtml(t("pageMeta", { author: page.author.name, editor: page.updated_by.name, time: page.updated_at, version: page.version_no, url: `${origin}/pages/${page.id}` }))}</p>
${inner}
</body>
</html>
`;
  return new Blob([html], { type: "text/html;charset=utf-8" });
}

// ---------- Markdown: 이미지가 있으면 zip(문서.md + images/) ----------

function toMarkdown(page: PageDetail, body: JSONContent, images: Map<string, Img>): { blob: Blob; ext: string } {
  // 편집기에는 원래 주소를 그대로 준다 — 상대 주소를 주면 편집기가 만든 <img> 가 엉뚱한 주소를 불러온다(404).
  // 이미지 주소는 만들어진 Markdown 글자에서 바꾼다
  const ed = headless(mdSafeBody(body), true);
  let md = `# ${mdInline(page.title)}\n\n${ed.getMarkdown()}\n`;
  ed.destroy();
  for (const [src, im] of images) md = md.split(`](${src}`).join(`](images/${im.name}`);
  if (!images.size) return { blob: new Blob([md], { type: "text/markdown;charset=utf-8" }), ext: "md" };
  const files: Record<string, Uint8Array> = { [`${safeFileName(page.title)}.md`]: strToU8(md) };
  for (const im of images.values()) files[`images/${im.name}`] = im.data;
  return { blob: new Blob([zipSync(files)], { type: "application/zip" }), ext: "zip" };
}

// ---------- Word(.docx) ----------

const MAX_IMAGE_WIDTH = 600; // px — A4 본문 폭에 맞춘다

export async function toPngIfNeeded(im: Img): Promise<{ type: "png" | "jpg" | "gif"; data: Uint8Array }> {
  if (im.mime === "image/png") return { type: "png", data: im.data };
  if (im.mime === "image/jpeg") return { type: "jpg", data: im.data };
  if (im.mime === "image/gif") return { type: "gif", data: im.data };
  // WebP 는 docx 가 받지 않는다 → 브라우저에서 PNG 로 바꾼다
  const bitmap = await createImageBitmap(new Blob([im.data as BlobPart], { type: im.mime }));
  const canvas = document.createElement("canvas");
  canvas.width = bitmap.width;
  canvas.height = bitmap.height;
  canvas.getContext("2d")!.drawImage(bitmap, 0, 0);
  bitmap.close();
  const png = await new Promise<Blob>((ok) => canvas.toBlob((b) => ok(b!), "image/png"));
  return { type: "png", data: new Uint8Array(await png.arrayBuffer()) };
}

/** headingShift: 본문 제목을 몇 단계 내릴지 (여러 페이지를 한 문서로 합칠 때 페이지 제목이 '제목 1' 이다) */
export type Ctx = { images: Map<string, Img>; converted: Map<string, { type: "png" | "jpg" | "gif"; data: Uint8Array }>; orderedLists: number; headingShift?: number; box?: BoxStyle };
/** 메모 안의 문단에 입히는 배경 · 왼쪽 선 (Word 에는 블록 틀이 없어 문단마다 입힌다) */
type BoxStyle = { shading: { type: typeof ShadingType.CLEAR; fill: string; color: string }; border: { left: { style: typeof BorderStyle.SINGLE; size: number; color: string; space: number } } };

function runs(nodes: JSONContent[] | undefined, extra: { code?: boolean } = {}): ParagraphChild[] {
  const out: ParagraphChild[] = [];
  for (const n of nodes ?? []) {
    if (n.type === "hardBreak") {
      out.push(new TextRun({ text: "", break: 1 }));
      continue;
    }
    if (n.type !== "text") continue;
    const marks = new Set((n.marks ?? []).map((m) => m.type));
    const link = n.marks?.find((m) => m.type === "link")?.attrs?.href as string | undefined;
    // 글자색 · 크기 · 형광펜 (FR-155). Word 글자 크기 단위는 0.5pt (1px = 0.75pt)
    const style = n.marks?.find((m) => m.type === "textStyle")?.attrs;
    const mark = n.marks?.find((m) => m.type === "highlight")?.attrs?.color as string | undefined;
    const px = typeof style?.fontSize === "string" ? parseInt(style.fontSize, 10) : 0;
    const textColor = typeof style?.color === "string" ? style.color.slice(1).toUpperCase() : undefined;
    const run = new TextRun({
      text: n.text ?? "",
      bold: marks.has("bold"),
      italics: marks.has("italic"),
      underline: marks.has("underline") || link ? {} : undefined,
      strike: marks.has("strike"),
      font: marks.has("code") || extra.code ? "Consolas" : undefined,
      color: textColor ?? (link ? "0052CC" : undefined),
      size: px ? Math.round(px * 1.5) : undefined,
      shading: marks.has("code") ? { type: ShadingType.CLEAR, fill: "F4F5F7", color: "auto" } : mark ? { type: ShadingType.CLEAR, fill: mark.slice(1).toUpperCase(), color: "auto" } : undefined,
    });
    out.push(link ? new ExternalHyperlink({ link, children: [run] }) : run);
  }
  return out;
}

/** 이미지 테두리 (FR-152) — Word 의 선 두께 단위는 EMU (1px = 9525) */
function wordOutline(attrs: Record<string, unknown> | undefined) {
  const b = imageBorder(attrs);
  return b ? { outline: { type: "solidFill" as const, solidFillType: "rgb" as const, value: b.hex.slice(1).toUpperCase(), width: b.px * 9525 } } : {};
}

const WORD_ALIGN = { left: AlignmentType.LEFT, center: AlignmentType.CENTER, right: AlignmentType.RIGHT } as const;
/** 문단 정렬 (FR-155) */
function wordAlign(attrs: Record<string, unknown> | undefined) {
  const a = attrs?.textAlign;
  return a === "left" || a === "center" || a === "right" ? { alignment: WORD_ALIGN[a] } : {};
}

export function blocks(nodes: JSONContent[] | undefined, ctx: Ctx, list?: { kind: "bullet" | "ordered"; level: number; instance: number }): (Paragraph | Table)[] {
  const out: (Paragraph | Table)[] = [];
  for (const n of nodes ?? []) {
    switch (n.type) {
      case "paragraph":
        out.push(
          new Paragraph({
            children: runs(n.content),
            ...wordAlign(n.attrs),
            ...(ctx.box ?? {}),
            ...(list ? (list.kind === "bullet" ? { bullet: { level: list.level } } : { numbering: { reference: "ordered", level: list.level, instance: list.instance } }) : {}),
          }),
        );
        break;
      case "heading": {
        const levels = [HeadingLevel.HEADING_1, HeadingLevel.HEADING_2, HeadingLevel.HEADING_3, HeadingLevel.HEADING_4, HeadingLevel.HEADING_5, HeadingLevel.HEADING_6];
        const level = levels[Math.min(levels.length, Math.min(3, Number(n.attrs?.level ?? 1)) + (ctx.headingShift ?? 0)) - 1];
        out.push(new Paragraph({ heading: level, children: runs(n.content), ...wordAlign(n.attrs), ...(ctx.box ?? {}) }));
        break;
      }
      case "bulletList":
      case "orderedList": {
        const kind = n.type === "bulletList" ? "bullet" : "ordered";
        const level = list ? list.level + 1 : 0;
        const instance = kind === "ordered" ? ++ctx.orderedLists : 0;
        for (const item of n.content ?? []) out.push(...blocks(item.content, ctx, { kind, level, instance }));
        break;
      }
      case "blockquote":
        // 인용 안의 문단은 왼쪽 선 · 들여쓰기를 붙여 다시 만든다. 문단이 아닌 것(목록 · 표 등)은 그대로
        for (const child of n.content ?? []) {
          if (child.type === "paragraph") {
            out.push(new Paragraph({ children: runs(child.content), indent: { left: 360 }, border: { left: { style: BorderStyle.SINGLE, size: 12, color: "C1C7D0", space: 8 } } }));
          } else {
            out.push(...blocks([child], ctx));
          }
        }
        break;
      case "callout": {
        const k = CALLOUT_KINDS[calloutKind(n.attrs?.kind)];
        const box: BoxStyle = { shading: { type: ShadingType.CLEAR, fill: k.word, color: "auto" }, border: { left: { style: BorderStyle.SINGLE, size: 24, color: k.line.slice(1).toUpperCase(), space: 8 } } };
        out.push(new Paragraph({ ...box, children: [new TextRun({ text: `${k.mark} ${k.label}`, bold: true, color: k.text.slice(1).toUpperCase() })] }));
        const outer = ctx.box;
        ctx.box = box;
        out.push(...blocks(n.content, ctx));
        ctx.box = outer;
        break;
      }
      case "codeBlock":
        for (const line of (n.content?.map((c) => c.text ?? "").join("") ?? "").split("\n")) {
          out.push(new Paragraph({ children: [new TextRun({ text: line, font: "Consolas" })], shading: { type: ShadingType.CLEAR, fill: "F4F5F7", color: "auto" } }));
        }
        break;
      case "horizontalRule":
        out.push(new Paragraph({ children: [], border: { bottom: { style: BorderStyle.SINGLE, size: 6, color: "DFE1E6", space: 1 } } }));
        break;
      case "image": {
        const src = n.attrs?.src as string;
        const im = ctx.images.get(src);
        const conv = ctx.converted.get(src);
        if (typeof src === "string" && src.startsWith("https://")) { // Word 에는 외부 이미지를 넣지 않고 주소를 남긴다 (FR-150)
          out.push(new Paragraph({ children: [new TextRun({ text: exportText().t("externalImage", { src }) })] }));
          break;
        }
        if (!im || !conv) break;
        const wanted = Number(n.attrs?.width) || im.width;
        const width = Math.min(wanted, MAX_IMAGE_WIDTH);
        const height = Math.round((im.height / im.width) * width); // 세로는 비율대로
        out.push(new Paragraph({ alignment: AlignmentType.LEFT, children: [new ImageRun({ type: conv.type, data: conv.data, transformation: { width, height }, ...wordOutline(n.attrs) })] }));
        break;
      }
      case "table":
        out.push(
          new Table({
            width: { size: 100, type: WidthType.PERCENTAGE },
            borders: n.attrs?.borderless === true ? TableBorders.NONE : undefined,
            rows: (n.content ?? []).map(
              (row) =>
                new TableRow({
                  children: (row.content ?? []).map(
                    (cell) =>
                      new TableCell({
                        children: blocks(cell.content, ctx).filter((b): b is Paragraph => b instanceof Paragraph),
                        shading: cell.type === "tableHeader" ? { type: ShadingType.CLEAR, fill: "F4F5F7", color: "auto" } : undefined,
                        columnSpan: Number(cell.attrs?.colspan) || undefined,
                        rowSpan: Number(cell.attrs?.rowspan) || undefined,
                      }),
                  ),
                }),
            ),
          }),
        );
        break;
      default:
        if (n.content) out.push(...blocks(n.content, ctx, list));
    }
  }
  return out;
}

export async function toDocx(page: PageDetail, body: JSONContent, images: Map<string, Img>, origin: string): Promise<Blob> {
  const converted = new Map<string, { type: "png" | "jpg" | "gif"; data: Uint8Array }>();
  for (const [src, im] of images) converted.set(src, await toPngIfNeeded(im));
  const ctx: Ctx = { images, converted, orderedLists: 0 };
  const { t } = exportText();
  const doc = new Document({
    creator: page.author.name,
    title: page.title,
    styles: { default: { document: { run: { font: "Malgun Gothic" } } } },
    numbering: {
      config: [
        {
          reference: "ordered",
          levels: Array.from({ length: 9 }, (_, i) => ({ level: i, format: LevelFormat.DECIMAL, text: `%${i + 1}.`, alignment: AlignmentType.START, style: { paragraph: { indent: { left: 720 * (i + 1), hanging: 360 } } } })),
        },
      ],
    },
    sections: [
      {
        children: [
          new Paragraph({ heading: HeadingLevel.TITLE, children: [new TextRun(page.title)] }),
          new Paragraph({
            children: [new TextRun({ text: t("pageMeta", { author: page.author.name, editor: page.updated_by.name, time: page.updated_at, version: page.version_no, url: `${origin}/pages/${page.id}` }), color: "6B778C", size: 18 })],
          }),
          ...blocks(body.content, ctx),
        ],
      },
    ],
  });
  return Packer.toBlob(doc);
}

// ---------- 진입 ----------

export async function exportPage(page: PageDetail, rows: TreeRow[], format: ExportFormat): Promise<{ blob: Blob; fileName: string }> {
  const origin = window.location.origin;
  const body = normalize(page.body, page.id, rows, origin)[0];
  const images = await loadImages(body);
  const base = safeFileName(page.title);
  if (format === "html") return { blob: toHtml(page, body, images, origin), fileName: `${base}.html` };
  if (format === "md") {
    const { blob, ext } = toMarkdown(page, body, images);
    return { blob, fileName: `${base}.${ext}` };
  }
  return { blob: await toDocx(page, body, images, origin), fileName: `${base}.docx` };
}

export function saveBlob(blob: Blob, fileName: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = fileName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
