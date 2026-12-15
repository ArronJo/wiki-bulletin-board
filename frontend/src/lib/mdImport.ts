// 업로드 페이지 (FR-162) — md · html 파일을 위키 본문(Tiptap JSON)으로 바꿔 새 페이지 편집 화면에 넣는다.
// 해석은 검증된 패키지가 한다 — md: @tiptap/markdown (페이지 내보내기와 같은 패키지 · 편집기와 같은 확장),
// html: 브라우저 DOMParser + ProseMirror DOMParser (편집기가 붙여넣기에 쓰는 것과 같은 규칙. 위키 '내보내기 → HTML' 파일을 그대로 받는다).
// 여기서 직접 하는 일은 위키가 받지 않는 요소를 미리 정리하는 것뿐이다 (서버가 저장할 때 다시 거른다 — backend/app/content.py):
//   - md: 맨 앞 YAML 머리말(--- … ---)은 뺀다
//   - 맨 앞 1단계 제목은 페이지 제목 후보로 쓰고 본문에서 뺀다. html 은 그 뒤의 내보내기 정보 줄(p.meta)도 뺀다
//   - 제목 4 ~ 6단계 → 3단계 (위키는 1 ~ 3). md 는 해석 전에 바꾼다 — 코드 블록 안은 그대로 (clampHeadings)
//   - http · https · 위키 내부 경로가 아닌 링크 → 글자만
//   - 파일 안에 든 그림(data:image/png · jpeg · gif · webp) → 새 페이지에 올린다 (uploadImported). 못 올리면 '[이미지: 이름]' 글자
//   - 그 밖의 https 가 아닌 이미지(로컬 경로 등) → '[이미지: 이름]' 글자 (파일은 함께 올라오지 않는다)
// 편집 화면으로 넘길 때는 이 브라우저 탭의 sessionStorage 에 잠깐 둔다 — 서버에 보내지 않고, 편집 화면이 꺼내면 지운다.
import { MarkdownManager } from "@tiptap/markdown";
import { getSchema } from "@tiptap/core";
import { DOMParser as PMDOMParser } from "@tiptap/pm/model";
import type { JSONContent } from "@tiptap/react";
import { isAllowedHref, wikiExtensions } from "@/lib/extensions";
import { clientMessages } from "@/lib/api";

/** 파일 크기 상한 — 화면 표시용 값. md 는 본문 상한(서버 BODY_MAX_BYTES 2MB, JSON)을 넘지 않게 여유를 둔다.
 *  html 은 그림을 data: 로 품고 있어 크다 — 그림은 따로 올라가고(한 장 UPLOAD_MAX_BYTES 10MB) 본문만 남는다 */
export const MD_MAX_BYTES = 1024 * 1024;
export const HTML_MAX_BYTES = 30 * 1024 * 1024;
export const IMPORT_ACCEPT = ".md,.markdown,text/markdown,.html,.htm,text/html";
export type ImportKind = "md" | "html";
const KEY = (pageId: number) => `wiki:md-import:${pageId}`;
const EMBED = /^data:image\/(png|jpeg|gif|webp);base64,/i;
const EMBED_SRC = /^wiki-import:(\d+)$/; // 올리기 전 자리표시 (data: 는 편집기 이미지 확장이 받지 않는다)

/** 파일 이름으로 종류를 정한다. 받지 않는 파일이면 null */
export function importKind(fileName: string): ImportKind | null {
  if (/\.(md|markdown)$/i.test(fileName)) return "md";
  if (/\.html?$/i.test(fileName)) return "html";
  return null;
}

export function stripImportExt(fileName: string): string {
  return fileName.replace(/\.(md|markdown|html?)$/i, "");
}

/** 바꾼 결과 — embeds: 파일 안에 든 그림 (본문에는 'wiki-import:번호' 로 남아 있다) */
export type Imported = { doc: JSONContent; title: string | null; embeds: string[] };

function text(node: JSONContent): string {
  return node.type === "text" ? (node.text ?? "") : (node.content ?? []).map(text).join("");
}

function placeholder(alt: unknown, src: string): JSONContent {
  const m = clientMessages().editor.mdImport;
  const name = String(alt || src.split("/").pop() || m.image);
  return { type: "paragraph", content: [{ type: "text", text: m.imagePlaceholder.replace("{name}", name) }] };
}

function clean(node: JSONContent, embeds: string[]): JSONContent {
  if (node.type === "image") {
    const src = String(node.attrs?.src ?? "");
    if (EMBED.test(src)) {
      embeds.push(src);
      return { ...node, attrs: { ...node.attrs, src: `wiki-import:${embeds.length - 1}` } };
    }
    if (!/^https:\/\//i.test(src) && !EMBED_SRC.test(src)) {
      return placeholder(node.attrs?.alt, src.startsWith("data:") ? "" : src);
    }
  }
  const out: JSONContent = { ...node };
  if (node.type === "heading" && Number(node.attrs?.level) > 3) out.attrs = { ...node.attrs, level: 3 };
  if (node.marks) {
    out.marks = node.marks.filter((m) => m.type !== "link" || isAllowedHref(String(m.attrs?.href ?? "")));
    if (!out.marks.length) delete out.marks;
  }
  if (node.content) out.content = node.content.map((c) => clean(c, embeds));
  return out;
}

function finish(nodes: JSONContent[], embeds: string[]): Imported {
  let title: string | null = null;
  const cleaned = nodes.map((n) => clean(n, embeds));
  if (cleaned[0]?.type === "heading" && cleaned[0].attrs?.level === 1) {
    title = text(cleaned[0]).trim() || null;
    if (title) cleaned.shift();
  }
  return { doc: { type: "doc", content: cleaned.length ? cleaned : [{ type: "paragraph" }] }, title, embeds };
}

/** 코드 블록(``` · ~~~) 밖의 #### ~ ###### 제목을 ### 로 — 편집기 설정이 1 ~ 3단계라 그대로 두면 문단으로 떨어진다 */
function clampHeadings(md: string): string {
  let fence: string | null = null;
  return md
    .split("\n")
    .map((line) => {
      const f = /^\s{0,3}(`{3,}|~{3,})/.exec(line);
      if (f) {
        if (fence === null) fence = f[1][0];
        else if (f[1][0] === fence) fence = null;
        return line;
      }
      return fence === null ? line.replace(/^(\s{0,3})#{4,6}(?=\s|$)/, "$1###") : line;
    })
    .join("\n");
}

/** md 글자 → { 본문, 제목 후보, 든 그림 } */
export function mdToDoc(md: string): Imported {
  const body = clampHeadings(md.replace(/^﻿/, "").replace(/\r\n?/g, "\n").replace(/^---\n[\s\S]*?\n---\n/, ""));
  const parsed = new MarkdownManager({ extensions: wikiExtensions() }).parse(body);
  return finish(parsed.content ?? [], []);
}

/** html 글자 → { 본문, 제목 후보, 든 그림 }. DOMParser 로 만든 문서는 스크립트를 돌리지 않고 그림도 받아 오지 않는다 */
export function htmlToDoc(html: string): Imported {
  const dom = new DOMParser().parseFromString(html, "text/html");
  dom.querySelectorAll("script, style, noscript, template, iframe, object, embed").forEach((el) => el.remove());
  const body = dom.body;
  // 위키 내보내기 파일: <h1>제목</h1><p class="meta">작성자 · 버전 …</p> 로 시작한다
  const first = body.firstElementChild;
  let title: string | null = null;
  if (first?.tagName === "H1") {
    title = first.textContent?.trim() || null;
    const next = first.nextElementSibling;
    first.remove();
    if (next?.tagName === "P" && next.classList.contains("meta")) next.remove();
  }
  title ??= dom.title.trim() || null;
  // 제목 4 ~ 6단계 → 3단계
  body.querySelectorAll("h4, h5, h6").forEach((h) => {
    const h3 = dom.createElement("h3");
    h3.append(...h.childNodes);
    h.replaceWith(h3);
  });
  // 든 그림은 자리표시로 바꿔 둔다 — 편집기 이미지 확장은 data: 주소를 받지 않는다(allowBase64: false)
  const embeds: string[] = [];
  body.querySelectorAll("img").forEach((img) => {
    const src = img.getAttribute("src") ?? "";
    if (EMBED.test(src)) {
      embeds.push(src);
      img.setAttribute("src", `wiki-import:${embeds.length - 1}`);
    } else if (!/^https:\/\//i.test(src)) {
      const p = dom.createElement("p");
      p.textContent = clientMessages().editor.mdImport.imagePlaceholder.replace("{name}", img.getAttribute("alt") || src.split("/").pop() || clientMessages().editor.mdImport.image);
      img.replaceWith(p);
    }
  });
  const parsed = PMDOMParser.fromSchema(getSchema(wikiExtensions())).parse(body).toJSON() as JSONContent;
  const out = finish(parsed.content ?? [], embeds);
  return { ...out, title: out.title ?? title };
}

export function fileToDoc(kind: ImportKind, source: string): Imported {
  return kind === "md" ? mdToDoc(source) : htmlToDoc(source);
}

/** 든 그림을 새 페이지에 올리고 본문의 자리표시를 올린 주소로 바꾼다. 못 올린 그림은 '[이미지: 이름]' 글자로 */
export async function uploadImported(pageId: number, imported: Imported): Promise<{ doc: JSONContent; failed: number }> {
  const urls: (string | null)[] = [];
  for (const [i, src] of imported.embeds.entries()) {
    try {
      // data: 주소 → 파일. fetch(data:) 는 CSP connect-src 에 막히므로 직접 푼다 (atob — 브라우저 내장 base64 해석)
      const [head, b64] = src.split(",", 2);
      const mime = head.slice(5, head.indexOf(";"));
      const bin = atob(b64);
      const bytes = new Uint8Array(bin.length);
      for (let k = 0; k < bin.length; k++) bytes[k] = bin.charCodeAt(k);
      const form = new FormData();
      form.append("file", new File([bytes], `image-${i + 1}.${mime.split("/")[1] ?? "png"}`, { type: mime }));
      const res = await fetch(`/api/pages/${pageId}/images`, { method: "POST", body: form, credentials: "same-origin" });
      urls.push(res.ok ? String((await res.json()).url) : null);
    } catch {
      urls.push(null);
    }
  }
  let failed = 0;
  const swap = (node: JSONContent): JSONContent => {
    const m = node.type === "image" ? EMBED_SRC.exec(String(node.attrs?.src ?? "")) : null;
    if (m) {
      const url = urls[Number(m[1])];
      if (url) return { ...node, attrs: { ...node.attrs, src: url } };
      failed++;
      return placeholder(node.attrs?.alt, "");
    }
    return node.content ? { ...node, content: node.content.map(swap) } : node;
  };
  const doc = swap(imported.doc);
  return { doc, failed };
}

export function stashMdImport(pageId: number, doc: JSONContent, fileName: string): void {
  sessionStorage.setItem(KEY(pageId), JSON.stringify({ doc, fileName }));
}

/** 편집 화면이 한 번 꺼낸다 (꺼내면 지운다) */
export function takeMdImport(pageId: number): { doc: JSONContent; fileName: string } | null {
  try {
    const raw = sessionStorage.getItem(KEY(pageId));
    if (!raw) return null;
    sessionStorage.removeItem(KEY(pageId));
    return JSON.parse(raw);
  } catch {
    return null;
  }
}
