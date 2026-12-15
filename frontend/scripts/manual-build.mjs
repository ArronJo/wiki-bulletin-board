// 사용자 매뉴얼 — docs/manual/src/*.md (영어판은 src-en/) 한 벌로 두 가지를 만든다. 실행은 scripts/manual.sh build (설명: docs/manual/00. 목차.md)
//   ① 위키에 넣을 zip — '스페이스 내보내기' 형식(backend/app/project_io.py). 화면 '데이터 관리 → 가져오기' 로 넣는다
//   ② 배포용 HTML 한 파일 — 세로 문서 템플릿(projects-llm-report/ref/ref-report-vertical) 모양. 그림은 파일 안에 넣는다(외부 요청 없음)
//
//   node scripts/manual-build.mjs <manual 폴더> <출력 폴더> [ko|en]
//   언어를 빼면 ko. en 은 src-en/ · images-en/ 을 읽고 영어 이름으로 내보낸다 (LANGS)
//
// 마크다운 해석은 검증된 패키지가 한다 — @tiptap/markdown (페이지 내보내기 · MD 업로드와 같은 패키지).
// 여기서 직접 하는 일은 패키지에 넘기기 전 · 후의 모양 맞추기뿐이다.
//   ① 그림 줄 `![설명](images/x.jpg)` → 위키 이미지 노드 (본문 폭에 맞춘 너비)
//   ② `> [!경고] …` 인용 → 메모 블록(callout). 종류: 일반 · 중요 · 경고 · 위험 · 팁 (영어판: Info(Note) · Important · Warning · Danger · Tip)
//   ③ `<!-- childPages -->` → 하위 페이지 목록 블록
// 파일 이름 순서대로 00 이 맨 위 페이지, 나머지는 그 아래 장(章)이 된다. 각 파일의 첫 `# 제목` 이 페이지 제목이다.

import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { zipSync, strToU8 } from "fflate";
import { MarkdownManager } from "@tiptap/markdown";
import StarterKit from "@tiptap/starter-kit";
import { TableKit } from "@tiptap/extension-table";

const FORMAT = "wiki-project"; // backend/app/project_io.py FORMAT · FORMAT_VERSION 과 같게
const FORMAT_VERSION = 1;
const IMAGE_WIDTH = 860; // 좁은 페이지(896px) 본문에 맞춘 그림 너비
// 메모 종류 — 한글 · 영어 이름 모두 받는다. 값은 frontend/src/lib/callout.ts
const CALLOUT = {
  일반: "info", 중요: "important", 경고: "warning", 위험: "danger", 팁: "tip",
  Info: "info", Note: "info", Important: "important", Warning: "warning", Danger: "danger", Tip: "tip",
};
// 언어별 이름 · 문구. 스페이스 이름은 위키 안에서 겹칠 수 없다 — 두 언어판과 기존 '위키 사용 안내' 스페이스가 모두 달라야 한다
const LANGS = {
  ko: {
    src: "src", images: "images", spaceName: "사용자 매뉴얼", sourceAuthor: "위키 사용자 매뉴얼", labels: ["안내"],
    zip: "위키 사용자 매뉴얼 (가져오기용).zip", html: "위키 사용자 매뉴얼.html",
    klabel: { info: "일반", important: "중요", warning: "경고", danger: "위험", tip: "팁" },
    intro: "시작하기", chapter: (n) => `${n}장`, top: "↑ 처음으로",
    tpl: {
      LANG: "ko", TITLE_SUFFIX: "사용자 매뉴얼", KICKER: "WIKI · 사용자 매뉴얼",
      HEADLINE: "위키, <em>처음부터 끝까지</em><br>— 로그인에서 관리까지 한 권으로",
      SUBTITLE: "로그인 · 페이지 만들기 · 편집 · 검색 · 권한 · 관리자 기능을 장(章)별로 정리했습니다. 각 장 제목을 누르면 그 장으로 갑니다.",
      KW: (n) => [`${n}개 장`, "화면 그림 포함", "인터넷 없이 열람", "인쇄 · PDF 저장 가능"],
      META: (date, title) => `기준 ${date} · 위키 안 '${title}' 과 같은 원본(docs/manual/src)에서 만들었습니다`,
    },
  },
  en: {
    src: "src-en", images: "images-en", spaceName: "User Manual (English)", sourceAuthor: "Wiki User Manual", labels: ["guide"],
    zip: "Wiki User Manual (for import).zip", html: "Wiki User Manual.html",
    klabel: { info: "Info", important: "Important", warning: "Warning", danger: "Danger", tip: "Tip" },
    intro: "Getting started", chapter: (n) => `Chapter ${n}`, top: "↑ Back to top",
    tpl: {
      LANG: "en", TITLE_SUFFIX: "User Manual", KICKER: "WIKI · USER MANUAL",
      HEADLINE: "The wiki, <em>start to finish</em><br>— from signing in to administration",
      SUBTITLE: "Signing in · creating pages · editing · search · permissions · admin features, chapter by chapter. Click a chapter title to go to it.",
      KW: (n) => [`${n} chapters`, "With screenshots", "Works offline", "Print · save as PDF"],
      META: (date, title) => `As of ${date} · Built from the same source (docs/manual/src-en) as '${title}' in the wiki`,
    },
  },
};
const IMG_TYPES = { ".jpg": "image/jpeg", ".png": "image/png" };

function fail(msg, hint) {
  process.stderr.write(`[manual] 오류: ${msg}\n`);
  if (hint) process.stderr.write(`[manual] 대안: ${hint}\n`);
  process.exit(1);
}

const [root, out, langArg = "ko"] = process.argv.slice(2);
if (!root || !out) fail("인자가 모자랍니다", "./scripts/manual.sh build");
const L = LANGS[langArg];
if (!L) fail(`모르는 언어: ${langArg} (${Object.keys(LANGS).join(" · ")} 만 됩니다)`, `node scripts/manual-build.mjs ${root} ${out} en  (두 언어 모두: ./scripts/manual.sh build)`);
const srcDir = join(root, L.src);
const imgDir = join(root, L.images);
if (!existsSync(srcDir)) fail(`${srcDir} 폴더가 없습니다`, `docs/manual/${L.src}/ 에 장(章)별 .md 를 두세요`);
const files = readdirSync(srcDir).filter((f) => f.endsWith(".md")).sort((a, b) => a.localeCompare(b, langArg, { numeric: true }));
if (!files.length) fail(`${srcDir} 에 .md 가 없습니다`, `docs/manual/${L.src}/00. *.md (맨 위 페이지) 부터 만드세요`);

const md = new MarkdownManager({ extensions: [StarterKit, TableKit] });

// ---------- 마크다운 → 위키 본문 ----------

const usedImages = []; // { page, file, stored, alt, data, mime }

function imageNode(file, alt, pageNo) {
  const path = join(imgDir, file);
  if (!existsSync(path)) fail(`그림 파일이 없습니다: ${path}`, `docs/manual/${L.images}/ 에 ${file} 을 넣거나 md 의 그림 줄을 고치세요`);
  const ext = file.slice(file.lastIndexOf(".")).toLowerCase();
  if (!IMG_TYPES[ext]) fail(`jpg · png 만 넣을 수 있습니다: ${file}`, "그림을 jpg 나 png 로 바꾸세요");
  const data = readFileSync(path);
  const base = file.slice(0, -ext.length).replace(/[^A-Za-z0-9_-]/g, "-");
  // 위키 이미지 파일 이름 규칙: 16~64자 [A-Za-z0-9_-] (project_io.py _IMAGE_SRC). 같은 그림을 두 장에서 쓰면 장마다 따로 둔다
  const stored = `manual-${pageNo}-${base}-${createHash("sha256").update(data).digest("hex").slice(0, 8)}`.slice(0, 64) + ext;
  if (!usedImages.some((u) => u.stored === stored)) usedImages.push({ page: pageNo, file, stored, alt, data, mime: IMG_TYPES[ext] });
  return { type: "image", attrs: { src: `/api/images/${stored}`, alt, width: IMAGE_WIDTH } };
}

const plain = (n) => (n.type === "text" ? n.text ?? "" : (n.content ?? []).map(plain).join(""));

function post(node, pageNo) {
  if (node.type === "paragraph") {
    const t = plain(node).trim();
    const img = /^@@IMG (\S+?)\|(.*)@@$/.exec(t);
    if (img) return imageNode(img[1], img[2], pageNo);
    if (t === "@@CHILDPAGES@@") return { type: "childPages" };
  }
  if (node.type === "blockquote") {
    const first = node.content?.[0]?.content?.[0];
    const m = first?.type === "text" && /^\[!(\S+?)\]\s*/.exec(first.text ?? "");
    if (m) {
      const kind = CALLOUT[m[1]];
      if (!kind) fail(`모르는 메모 종류: ${m[1]}`, `${Object.keys(CALLOUT).join(" · ")} 중 하나로 쓰세요`);
      first.text = first.text.slice(m[0].length);
      if (!first.text) node.content[0].content.shift();
      return { type: "callout", attrs: { kind }, content: node.content.map((c) => post(c, pageNo)) };
    }
  }
  if (node.content) return { ...node, content: node.content.map((c) => post(c, pageNo)) };
  return node;
}

function readPage(file, pageNo) {
  let text = readFileSync(join(srcDir, file), "utf8").replace(/\r\n?/g, "\n");
  const h = /^# (.+)\n/.exec(text);
  if (!h) fail(`첫 줄이 '# 제목' 이 아닙니다: ${file}`, "파일 첫 줄에 '# 페이지 제목' 을 쓰세요");
  text = text.slice(h[0].length);
  text = text
    .replace(/^!\[([^\]]*)\]\(images\/([^)\s]+)\)\s*$/gm, (_, alt, f) => `@@IMG ${f}|${alt}@@`)
    .replace(/^<!--\s*childPages\s*-->\s*$/gm, "@@CHILDPAGES@@");
  const doc = md.parse(text);
  return { title: h[1].trim(), content: (doc.content ?? []).map((n) => post(n, pageNo)) };
}

const pages = files.map((f, i) => ({ id: i + 1, file: f, ...readPage(f, i) }));

// ---------- ① 위키 가져오기 zip ----------

// JSON 은 U+2028 · U+2029 · U+0085 를 그대로 둘 수 있지만 여러 도구가 줄바꿈으로 본다 — \uXXXX 로 적는다 (project_io.py 와 같게)
const LINE_BREAKERS = new RegExp("[\\u2028\\u2029\\u0085]", "g");
const jsonl = (rows) => rows.map((r) => JSON.stringify(r).replace(LINE_BREAKERS, (c) => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0")) + "\n").join("");
const top = pages[0];
const entries = {
  "pages.jsonl": strToU8(jsonl(pages.map((p, i) => ({
    id: p.id, parent_id: i === 0 ? null : top.id, position: i === 0 ? 0 : i - 1, author: null, created_at: null, updated_at: null,
    updated_by: null, current_version_no: 1, width_mode: "narrow", source_author: L.sourceAuthor,
  })))),
  "page_versions.jsonl": strToU8(jsonl(pages.map((p) => ({
    page_id: p.id, version_no: 1, title: p.title, body: { type: "doc", content: p.content.length ? p.content : [{ type: "paragraph" }] },
    created_at: null, created_by: null, source_author: L.sourceAuthor, restored_from_version_no: null,
  })))),
  "images.jsonl": strToU8(jsonl(usedImages.map((u) => ({ page_id: u.page + 1, file: u.stored, original_name: u.file, uploaded_at: null, uploaded_by: null })))),
  "page_editors.jsonl": strToU8(""),
  "project_editors.jsonl": strToU8(""),
};
for (const u of usedImages) entries[`images/${u.stored}`] = new Uint8Array(u.data);
const fileMeta = Object.fromEntries(Object.entries(entries).sort(([a], [b]) => (a < b ? -1 : 1))
  .map(([n, d]) => [n, { sha256: createHash("sha256").update(d).digest("hex"), bytes: d.length }]));
const manifest = {
  format: FORMAT, format_version: FORMAT_VERSION, created_at: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"), created_by: "manual",
  project: { name: L.spaceName, avatar: null, labels: L.labels },
  rows: { pages: pages.length, page_versions: pages.length, images: usedImages.length, page_editors: 0, project_editors: 0, page_comments: 0 },
  files: fileMeta,
};
entries["manifest.json"] = strToU8(JSON.stringify(manifest, null, 2));
mkdirSync(out, { recursive: true });
const zipPath = join(out, L.zip);
writeFileSync(zipPath, zipSync(entries, { level: 6 }));

// ---------- ② 배포용 HTML ----------

const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const chapterId = new Map(pages.map((p, i) => [p.title, i === 0 ? "s0" : `s${i}`]));
const dataUri = new Map(usedImages.map((u) => [`/api/images/${u.stored}`, `data:${u.mime};base64,${Buffer.from(u.data).toString("base64")}`]));
const KBOX = { info: "blue", important: "purple", warning: "", danger: "red", tip: "green" };
const KLABEL = L.klabel;

function inline(n) {
  if (n.type === "hardBreak") return "<br>";
  let s = esc(n.text ?? "");
  const marks = n.marks ?? [];
  if (marks.some((m) => m.type === "code")) s = `<code>${s}</code>`;
  if (marks.some((m) => m.type === "italic")) s = `<em>${s}</em>`;
  if (marks.some((m) => m.type === "bold")) {
    const id = chapterId.get(n.text?.trim());
    s = id ? `<a href="#${id}"><b>${s}</b></a>` : `<b>${s}</b>`; // 다른 장을 가리키는 굵은 글자는 그 장으로 가는 링크
  }
  const link = marks.find((m) => m.type === "link");
  if (link) s = `<a href="${esc(link.attrs.href)}" target="_blank" rel="noopener noreferrer">${s}</a>`;
  return s;
}
const inner = (n) => (n.content ?? []).map((c) => (c.type === "text" || c.type === "hardBreak" ? inline(c) : block(c))).join("");

function block(n) {
  switch (n.type) {
    case "paragraph": return `<p>${inner(n)}</p>`;
    case "heading": return n.attrs.level <= 2 ? `<h3>${inner(n)}</h3>` : `<h4 class="h4">${inner(n)}</h4>`;
    case "bulletList": return `<ul>${inner(n)}</ul>`;
    case "orderedList": return `<ol>${inner(n)}</ol>`;
    case "listItem": return `<li>${(n.content ?? []).map((c) => (c.type === "paragraph" ? inner(c) : block(c))).join("")}</li>`;
    case "blockquote": return `<blockquote>${inner(n)}</blockquote>`;
    case "codeBlock": return `<pre><code>${esc(plain(n))}</code></pre>`;
    case "horizontalRule": return "<hr>";
    case "table": return `<div class="scroll"><table class="tb">${inner(n)}</table></div>`;
    case "tableRow": return `<tr>${inner(n)}</tr>`;
    case "tableHeader": return `<th>${(n.content ?? []).map(inner).join("<br>")}</th>`;
    case "tableCell": return `<td>${(n.content ?? []).map(inner).join("<br>")}</td>`;
    case "image": return `<figure><img src="${dataUri.get(n.attrs.src)}" alt="${esc(n.attrs.alt)}"><figcaption>${esc(n.attrs.alt)}</figcaption></figure>`;
    case "callout": return `<div class="kbox ${KBOX[n.attrs.kind]}"><b>${KLABEL[n.attrs.kind]}</b> ${(n.content ?? []).map((c) => (c.type === "paragraph" ? inner(c) : block(c))).join("")}</div>`;
    case "childPages": return `<ol class="toc">${pages.slice(1).map((p, i) => `<li><a href="#s${i + 1}">${esc(p.title)}</a></li>`).join("")}</ol>`;
    default: return inner(n);
  }
}

const today = new Date().toLocaleDateString("sv-SE", { timeZone: "Asia/Seoul" });
const sections = pages.map((p, i) => {
  const m = /^(\d+)\.\s*(.+)$/.exec(p.title);
  const eyebrow = i === 0 ? L.intro : L.chapter(m ? m[1] : i);
  const title = i === 0 ? p.title : m ? m[2] : p.title;
  return `<section class="s" id="${i === 0 ? "s0" : `s${i}`}">
  <div class="eyebrow">${esc(eyebrow)}</div>
  <h2 class="t">${esc(title)}</h2>
  <div class="rule"></div>
  ${p.content.map(block).join("\n  ")}
  ${i ? `<p class="top"><a href="#s0">${L.top}</a></p>` : ""}
</section>`;
}).join("\n\n");

const template = readFileSync(new URL("./manual-template.html", import.meta.url), "utf8");
const T = L.tpl;
const html = template
  .replaceAll("{{LANG}}", T.LANG)
  .replaceAll("{{TITLE_SUFFIX}}", esc(T.TITLE_SUFFIX))
  .replaceAll("{{KICKER}}", esc(T.KICKER))
  .replaceAll("{{HEADLINE}}", T.HEADLINE) // 강조 태그(<em> · <br>)가 들어 있는 고정 문구라 그대로 넣는다
  .replaceAll("{{SUBTITLE}}", esc(T.SUBTITLE))
  .replaceAll("{{KW}}", T.KW(pages.length - 1).map((k) => `<span>${esc(k)}</span>`).join(""))
  .replaceAll("{{META}}", esc(T.META(today, top.title)))
  .replaceAll("{{TITLE}}", esc(top.title))
  .replaceAll("{{SECTIONS}}", sections);
const htmlPath = join(out, L.html);
writeFileSync(htmlPath, html);

process.stderr.write(`[manual] (${langArg}) 장 ${pages.length - 1}개 · 그림 ${usedImages.length}장\n`);
process.stderr.write(`[manual] 위키 가져오기: ${zipPath} (스페이스 이름 '${L.spaceName}')\n`);
process.stderr.write(`[manual] 배포용 HTML: ${htmlPath}\n`);
