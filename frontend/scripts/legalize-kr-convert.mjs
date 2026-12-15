// 대한민국 법령 저장소(legalize-kr) 폴더를 이 위키의 '스페이스 내보내기' 형식 폴더로 바꾼다.
// 넣는 일은 하지 않는다 — 결과 폴더를 backend 의 `python -m app.cli import-space` 가 화면 가져오기와 같은 검사로 넣는다.
// 순서 · 설명: scripts/legalize-kr.sh, docs/design/08. 실행.md §9
//
//   node scripts/legalize-kr-convert.mjs <저장소 폴더> <출력 폴더> <스페이스 이름> [--only <목록.md>]
//   --only: 목록 파일 §5-1 표의 법령만 (scripts/lib/legalize-kr-finance.md — 금융권). 폴더째(법률 · 시행령 · 시행규칙) 넣는다
//
// 변환은 검증된 패키지가 한다 — 머리말(YAML): js-yaml, 마크다운: @tiptap/markdown (화면 내보내기와 같은 패키지).
// 여기서 직접 하는 일은 패키지에 넘기기 전 · 후의 모양 맞추기뿐이다.
//   ① 줄마다 문단으로 — 법령 파일은 한 줄이 한 항목이다. 그대로 두면 이어진 줄이 한 문단으로 합쳐지고
//      네 칸 들여쓴 하위 항목(가. 나.)이 코드 블록이 된다. 들여쓰기는 줄바꿈 없는 공백(U+00A0)으로 남겨 보이게 한다
//   ② 줄 맞춤 텍스트 표(| 로 시작하는 줄들) → 코드 블록 (고정폭 글꼴로 줄이 맞는다)
//   ③ <img id="..."></img> → '(그림 생략 — 원문 참조)' 글자. 원문 서버의 그림이라 망분리 환경에서 불러오지 않는다
//   ④ 제목 단계 — 위키 본문은 1~3 단계만 받는다 (backend/app/content.py). 편 · 장 · 절 · 관은 나오는 순서대로 1 · 2 · 2…, 조(#####)는 3
//   ⑤ 본문이 위키 상한(backend/app/policy.py BODY_MAX_BYTES)을 넘는 법령은 제목 경계에서 잘라 하위 페이지 (1/N)… 로

import { createHash } from "node:crypto";
import { closeSync, existsSync, lstatSync, mkdirSync, openSync, readdirSync, readFileSync, realpathSync, statSync, writeFileSync, writeSync } from "node:fs";
import { join, sep } from "node:path";
import { execFileSync } from "node:child_process";
import yaml from "js-yaml";
import { MarkdownManager } from "@tiptap/markdown";
import StarterKit from "@tiptap/starter-kit";
import { TableKit } from "@tiptap/extension-table";

const FORMAT = "wiki-project"; // backend/app/project_io.py FORMAT · FORMAT_VERSION 과 같게
const FORMAT_VERSION = 1;
const TITLE_MAX = 200; // backend/app/policy.py TITLE_MAX_LENGTH
// 본문 한 페이지 목표 크기. 상한(BODY_MAX_BYTES 2MB)보다 작게 잡는다 — 서버 검사(clean_body)가 속성을 정리하며 크기가 조금 달라질 수 있다
const PART_TARGET_BYTES = 1_800_000;
const SOURCE_AUTHOR = "국가법령정보센터 (legalize-kr)";
const ADM_SOURCE_AUTHOR = "국가법령정보센터 (admrule-kr)"; // 행정규칙 페이지
const REPO_URL = "https://github.com/legalize-kr/legalize-kr";
const ADM_REPO_URL = "https://github.com/legalize-kr/admrule-kr"; // 행정규칙 (고시 · 훈령 · 세칙)
const NBSP = " ";
// 한 폴더 안 파일 순서 — 법률이 맨 위 페이지가 되고 나머지는 그 아래로
const FILE_ORDER = ["법률.md", "대통령령.md", "시행령.md", "시행규칙.md"];

function fail(msg, hint) {
  process.stderr.write(`[legalize-kr] 오류: ${msg}\n`);
  if (hint) process.stderr.write(`[legalize-kr] 대안: ${hint}\n`);
  process.exit(1);
}

const [repo, out, spaceName, ...rest] = process.argv.slice(2);
let onlyFile = null;
let admRepo = null; // 행정규칙 저장소(admrule-kr) — 목록 파일에 행정규칙이 있을 때
for (let i = 0; i < rest.length; i += 2) {
  if (rest[i] === "--only" && rest[i + 1]) onlyFile = rest[i + 1];
  else if (rest[i] === "--admrule" && rest[i + 1]) admRepo = rest[i + 1];
  else fail(`알 수 없는 인자: ${rest.join(" ")}`, "--only <목록.md> [--admrule <admrule-kr 폴더>]");
}
if (!repo || !out || !spaceName) {
  fail("인자가 모자랍니다", "node scripts/legalize-kr-convert.mjs <저장소 폴더> <출력 폴더> <스페이스 이름>");
}
const krDir = join(repo, "kr");
if (!existsSync(krDir) || !statSync(krDir).isDirectory()) {
  fail(`${krDir} 폴더가 없습니다`, "./scripts/legalize-kr.sh load 로 저장소를 받은 뒤 실행하세요");
}
if (existsSync(out) && readdirSync(out).length) fail(`출력 폴더가 비어 있지 않습니다: ${out}`, `rm -rf '${out}'  (이 변환기가 만든 폴더일 때만)`);
mkdirSync(out, { recursive: true });

const mm = new MarkdownManager({ extensions: [StarterKit, TableKit] });

// ---------- ① ~ ③ 마크다운 전처리 ----------

/** 줄 맨 앞에서 마크다운 문법으로 읽힐 글자를 글자 그대로 읽게 한다 (목록 번호 '1.' · '-' · '>' 등) */
function escapeLead(s) {
  return s.replace(/^(\d+)([.)])(\s)/, "$1\\$2$3").replace(/^([-+*>])(\s|$)/, "\\$1$2");
}

function preprocess(body) {
  const lines = body.replace(/\r\n?/g, "\n").split("\n");
  const blocks = [];
  let table = [];
  const flushTable = () => {
    if (!table.length) return;
    const fence = table.some((l) => l.includes("```")) ? "~~~~" : "```";
    blocks.push([fence, ...table, fence].join("\n"));
    table = [];
  };
  for (const raw of lines) {
    const line = raw.replace(/\t/g, "    ");
    if (/^\s*\|/.test(line)) {
      table.push(line.replace(/\s+$/, ""));
      continue;
    }
    flushTable();
    if (!line.trim()) continue;
    if (/^#{1,6} /.test(line)) {
      blocks.push(line.trim());
      continue;
    }
    const indent = line.length - line.trimStart().length;
    const text = line.trim().replace(/<img\s+id="[^"]*"\s*>\s*<\/img>|<img\s+id="[^"]*"\s*\/?>/g, "(그림 생략 — 원문 참조)");
    blocks.push(NBSP.repeat(Math.min(indent, 12)) + escapeLead(text));
  }
  flushTable();
  return blocks.join("\n\n");
}

// ---------- ④ 제목 단계 ----------

function headingText(node) {
  return (node.content ?? []).map((c) => c.text ?? "").join("").trim();
}

/** 위키가 받지 않는 링크(http · https 가 아닌 것 — marked 가 이메일을 mailto: 로 바꾼다)는 글자만 남긴다 */
function dropOddLinks(node) {
  if (Array.isArray(node.marks)) {
    node.marks = node.marks.filter((m) => m.type !== "link" || /^https?:\/\//i.test(String(m.attrs?.href ?? "")));
    if (!node.marks.length) delete node.marks;
  }
  (node.content ?? []).forEach(dropOddLinks);
}

function mapHeadings(doc, title) {
  dropOddLinks(doc);
  const nodes = doc.content ?? [];
  // 맨 앞 제목이 페이지 제목과 같으면 뺀다 (페이지 제목으로 이미 보인다)
  if (nodes[0]?.type === "heading" && headingText(nodes[0]).replace(/\s/g, "") === title.replace(/\s/g, "")) nodes.shift();
  const outline = [...new Set(nodes.filter((n) => n.type === "heading" && n.attrs.level < 5).map((n) => n.attrs.level))].sort();
  for (const n of nodes) {
    if (n.type !== "heading") continue;
    const lv = n.attrs.level;
    n.attrs = { level: lv >= 5 ? 3 : Math.min(outline.indexOf(lv) + 1, 2) };
  }
  return nodes;
}

// ---------- 머리말 → 첫머리 안내 ----------

const text = (t, marks) => (marks ? { type: "text", text: t, marks } : { type: "text", text: t });
const link = (t, href) => text(t, [{ type: "link", attrs: { href } }]);
const para = (...content) => ({ type: "paragraph", content });

function str(v) {
  if (v === null || v === undefined) return "";
  return String(v).trim();
}

/** 외부 주소의 한글 · 공백을 퍼센트 인코딩 (위키는 공백이 든 주소를 받지 않는다) */
function href(u) {
  const s = str(u);
  if (!/^https?:\/\//i.test(s)) return null;
  try {
    return new URL(s).href;
  } catch {
    return null;
  }
}

function metaNodes(fm) {
  const parts = [];
  const add = (label, value) => value && parts.push(`${label} ${value}`);
  // 법령(legalize-kr)과 행정규칙(admrule-kr)은 머리말 칸 이름이 다르다
  const adm = fm["행정규칙명"] !== undefined;
  add(adm ? "종류" : "법령구분", str(adm ? fm["행정규칙종류"] : fm["법령구분"]));
  const mins = adm ? fm["소관부처명"] : fm["소관부처"];
  add("소관부처", (Array.isArray(mins) ? mins : [mins]).map(str).filter(Boolean).join(", "));
  const no = str(adm ? fm["발령번호"] : fm["공포번호"]);
  add(adm ? "발령" : "공포", str(adm ? fm["발령일자"] : fm["공포일자"]) + (no ? ` (제${no}호)` : ""));
  add("시행", str(fm["시행일자"]));
  add("상태", adm ? (str(fm["현행여부"]) === "Y" ? "현행" : str(fm["현행여부"])) : str(fm["상태"]));
  const nodes = [para(text(parts.join(" · ")))];
  const src = href(fm["출처"]);
  const links = [];
  if (src) links.push(link("국가법령정보센터 원문", src));
  if (src) links.push(text(" · "));
  links.push(adm ? link("admrule-kr 저장소", ADM_REPO_URL) : link("legalize-kr 저장소", REPO_URL));
  nodes.push(para(...links));
  const files = Array.isArray(fm["첨부파일"]) ? fm["첨부파일"] : [];
  const items = files
    .map((f) => {
      if (!f || typeof f !== "object") return null;
      const label = [str(f["별표구분"]), str(f["별표번호"]).replace(/^0+(?=\d)/, "")].join(" ").trim();
      const content = [text(`${label}${f["제목"] ? ` ${str(f["제목"]).replace(/\s+/g, " ")}` : ""}`)];
      const file = href(f["파일링크"]);
      const pdf = href(f["PDF링크"]);
      if (file) content.push(text(" · "), link("파일", file));
      if (pdf) content.push(text(" · "), link("PDF", pdf));
      return { type: "listItem", content: [para(...content)] };
    })
    .filter(Boolean);
  if (items.length) {
    nodes.push(para(text("별표 · 서식", [{ type: "bold" }])));
    nodes.push({ type: "bulletList", content: items });
  }
  nodes.push({ type: "horizontalRule" });
  return nodes;
}

// ---------- 파일 하나 읽기 ----------

/**
 * 받아 온 법령 저장소 안의 보통 파일만 읽는다 (2026-12-07 보안 점검 F27).
 * 저장소는 남이 만든 git 저장소라 바로가기(심볼릭 링크)가 들어 있을 수 있다 — 따라가면 이 계정이 읽을 수 있는
 * 아무 파일(키 · 설정)이나 모든 사람이 보는 위키 페이지가 된다. 링크 · 저장소 밖을 가리키는 파일은 멈춘다.
 */
function readInRepo(path) {
  const roots = [repo, admRepo].filter(Boolean).map((r) => realpathSync(r) + sep); // 법령 · 행정규칙 저장소
  if (!lstatSync(path).isFile() || !roots.some((r) => realpathSync(path).startsWith(r))) {
    fail(`법령 저장소 안의 보통 파일이 아닙니다 (바로가기 · 저장소 밖): ${path}`, `그 저장소 폴더를 지우고 ./scripts/legalize-kr.sh load 로 다시 받으세요`);
  }
  return readFileSync(path, "utf8");
}

function readLaw(path) {
  const raw = readInRepo(path).replace(/^﻿/, "");
  const m = /^---\n([\s\S]*?)\n---\n?/.exec(raw);
  let fm = {};
  if (m) {
    try {
      fm = yaml.load(m[1], { schema: yaml.CORE_SCHEMA }) ?? {}; // CORE: 날짜를 Date 로 바꾸지 않고 글자로 둔다
    } catch (e) {
      throw new Error(`머리말을 읽을 수 없습니다: ${e.message}`);
    }
  }
  const body = m ? raw.slice(m[0].length) : raw;
  const title = cleanTitle(str(fm["제목"] ?? fm["행정규칙명"]) || path.split("/").slice(-2, -1)[0]);
  const doc = mm.parse(preprocess(body));
  return { fm, title, nodes: mapHeadings(doc, title) };
}

function cleanTitle(t) {
  const s = t.normalize("NFC").split(/\s+/).filter(Boolean).join(" ");
  return s.length > TITLE_MAX ? s.slice(0, TITLE_MAX - 1) + "…" : s;
}

// ---------- ⑤ 큰 본문 나누기 ----------

const bytes = (o) => Buffer.byteLength(JSON.stringify(o));

/** 노드 목록을 목표 크기 이하 묶음으로. 가능하면 제목 앞에서 자른다 */
function splitNodes(nodes, budget) {
  const parts = [];
  let cur = [];
  let size = 0;
  let lastHeading = -1; // cur 안에서 마지막 제목 위치
  for (const n of nodes) {
    const b = bytes(n) + 1;
    if (size + b > budget && cur.length) {
      if (lastHeading > 0) {
        parts.push(cur.slice(0, lastHeading));
        cur = cur.slice(lastHeading);
      } else {
        parts.push(cur);
        cur = [];
      }
      size = cur.reduce((s, x) => s + bytes(x) + 1, 0);
      lastHeading = -1;
      cur.forEach((x, i) => { if (x.type === "heading" && i > 0) lastHeading = i; });
    }
    if (n.type === "heading" && cur.length) lastHeading = cur.length;
    cur.push(n);
    size += b;
  }
  if (cur.length) parts.push(cur);
  return parts;
}

// ---------- 페이지 만들기 ----------

// ---------- 내보내기 형식 파일 — 페이지를 만들 때마다 바로 쓴다 (본문 전체를 메모리에 들지 않는다) ----------

class Jsonl {
  constructor(name) {
    this.name = name;
    this.fd = openSync(join(out, name), "w");
    this.hash = createHash("sha256");
    this.bytes = 0;
    this.rows = 0;
  }
  write(row) {
    // JSONL 은 \n 에서만 자른다 — U+2028 · U+2029 · U+0085 는 project_io.py 처럼 \uXXXX 로
    const line = JSON.stringify(row).replace(/[\u2028\u2029\u0085]/g, (c) => `\\u${c.charCodeAt(0).toString(16).padStart(4, "0")}`) + "\n";
    const buf = Buffer.from(line, "utf8");
    this.hash.update(buf);
    this.bytes += buf.length;
    this.rows += 1;
    writeSync(this.fd, buf);
  }
  close() {
    closeSync(this.fd);
    return { sha256: this.hash.digest("hex"), bytes: this.bytes };
  }
}

const pagesOut = new Jsonl("pages.jsonl");
const versionsOut = new Jsonl("page_versions.jsonl");
const titles = new Set();
let nextId = 1;
const skipped = [];

function uniqueTitle(t, fm) {
  const tries = [t, `${t} (${str(fm["법령구분"] ?? fm["행정규칙종류"])})`, `${t} (MST ${str(fm["법령MST"] ?? fm["행정규칙ID"])})`];
  for (const x of tries) {
    const c = cleanTitle(x);
    if (!titles.has(c.toLowerCase())) {
      titles.add(c.toLowerCase());
      return c;
    }
  }
  for (let i = 2; ; i++) {
    const c = cleanTitle(`${t} (${i})`);
    if (!titles.has(c.toLowerCase())) {
      titles.add(c.toLowerCase());
      return c;
    }
  }
}

function addPage(parentId, position, title, nodes, author = SOURCE_AUTHOR) {
  const id = nextId++;
  pagesOut.write({ id, parent_id: parentId, position, author: null, created_at: null, updated_at: null,
    updated_by: null, current_version_no: 1, width_mode: "narrow", source_author: author });
  versionsOut.write({ page_id: id, version_no: 1, title, body: { type: "doc", content: nodes.length ? nodes : [{ type: "paragraph" }] },
    created_at: null, created_by: null, source_author: author, restored_from_version_no: null });
  return id;
}

/** 법령 하나 → 페이지 하나 (크면 그 아래 (1/N)…). 만든 페이지 번호를 돌려준다 */
function addLaw(parentId, position, law) {
  const title = uniqueTitle(law.title, law.fm);
  const meta = metaNodes(law.fm);
  const author = law.fm["행정규칙명"] !== undefined ? ADM_SOURCE_AUTHOR : SOURCE_AUTHOR;
  const whole = [...meta, ...law.nodes];
  if (bytes({ type: "doc", content: whole }) <= PART_TARGET_BYTES) return { id: addPage(parentId, position, title, whole, author), extra: 0 };
  const parts = splitNodes(law.nodes, PART_TARGET_BYTES - 2000);
  const note = para(text(`본문이 커서 ${parts.length}개 하위 페이지로 나눠 넣었습니다.`));
  const id = addPage(parentId, position, title, [...meta, note, { type: "childPages" }], author);
  parts.forEach((p, i) => addPage(id, i, uniqueTitle(`${title} (${i + 1}/${parts.length})`, law.fm), p, author));
  return { id, extra: parts.length };
}

const rank = (f) => (FILE_ORDER.includes(f) ? FILE_ORDER.indexOf(f) : FILE_ORDER.length);
let dirs = readdirSync(krDir, { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => d.name)
  .sort((a, b) => a.localeCompare(b, "ko"));

// --only: 목록 파일 §5-1(넣기) 표의 법령 이름과, 폴더 첫 파일(법률 → 대통령령 → …)의 제목을 띄어쓰기 없이 맞춰 고른다
const admWanted = [];
if (onlyFile) {
  if (!existsSync(onlyFile)) fail(`목록 파일이 없습니다: ${onlyFile}`, "scripts/lib/legalize-kr-finance.md 경로를 확인하세요");
  const md = readFileSync(onlyFile, "utf8");
  // 법령 표: '### 5-1.'(legalize-kr-finance.md) 또는 '## 1. 법령'(insurance-law.md). 행정규칙 표: '## 2. 행정규칙'
  const sec = (md.split(/^### 5-1\./m)[1] ?? md.split(/^## 1\. 법령/m)[1])?.split(/^#{2,3} /m)[0];
  if (!sec) fail(`목록 파일에 법령 표('### 5-1.' 또는 '## 1. 법령')가 없습니다: ${onlyFile}`, "목록 파일의 표 모양을 확인하세요");
  const admSec = md.split(/^## 2\. 행정규칙/m)[1]?.split(/^## /m)[0];
  if (admSec) {
    for (const m of admSec.matchAll(/^\| *\d+ *\| *(.+?) *\| *`([^`]+)` *\|/gm)) admWanted.push({ name: m[1], path: m[2] });
    if (admWanted.length && !admRepo) fail("목록에 행정규칙이 있는데 행정규칙 저장소를 정하지 않았습니다", "--admrule <admrule-kr 폴더>");
    const gone = admWanted.filter((a) => !existsSync(join(admRepo, a.path)));
    if (gone.length) fail(`목록의 행정규칙 파일이 없습니다: ${gone.map((g) => g.name).join(", ")}`, "admrule-kr 을 다시 받거나 목록 파일 §2 의 경로를 고치세요");
  }
  const key = (t) => t.normalize("NFC").replace(/\s+/g, "");
  const wanted = new Map();
  for (const m of sec.matchAll(/^\| *\d+ *\| *(.+?) *\|/gm)) wanted.set(key(m[1]), m[1]);
  if (!wanted.size) fail(`목록 파일 §5-1 에 법령이 없습니다: ${onlyFile}`, "");
  const found = new Set();
  dirs = dirs.filter((dir) => {
    const first = readdirSync(join(krDir, dir)).filter((f) => f.endsWith(".md")).sort((a, b) => rank(a) - rank(b) || a.localeCompare(b, "ko"))[0];
    if (!first) return false;
    const head = readInRepo(join(krDir, dir, first)).slice(0, 4000);
    const t = /^제목: *(.+)$/m.exec(head)?.[1]?.replace(/^['"]|['"]$/g, "");
    if (t && wanted.has(key(t))) {
      found.add(key(t));
      return true;
    }
    return false;
  });
  const missing = [...wanted].filter(([k]) => !found.has(k)).map(([, v]) => v);
  if (missing.length) fail(`목록의 법령을 저장소에서 찾지 못했습니다: ${missing.join(", ")}`, "이름이 바뀌었거나 폐지됐을 수 있습니다. 목록 파일 §5-1 을 고치세요");
  process.stderr.write(`[legalize-kr] 목록으로 고름: 법령 ${dirs.length}개 · 행정규칙 ${admWanted.length}개 (${onlyFile})\n`);
}
let done = 0;
let files = 0;
const started = Date.now();
// 행정규칙이 함께 있으면 '법령' · '행정규칙' 두 묶음 페이지 아래에 나눠 둔다
let lawParent = null;
let admParent = null;
if (admWanted.length) {
  const group = (title, desc, pos, author) => {
    titles.add(title.toLowerCase());
    return addPage(null, pos, title, [para(text(desc)), { type: "childPages" }], author);
  };
  lawParent = group("법령", "법률 · 시행령 · 시행규칙 (출처: legalize-kr, 국가법령정보센터)", 0);
  admParent = group("행정규칙", "금융위원회 고시 · 금융감독원 세칙 · 금융정보분석원 고시 등 (출처: admrule-kr, 국가법령정보센터)", 1, ADM_SOURCE_AUTHOR);
}
dirs.forEach((dir, dirPos) => {
  const mds = readdirSync(join(krDir, dir)).filter((f) => f.endsWith(".md"))
    .sort((a, b) => rank(a) - rank(b) || a.localeCompare(b, "ko"));
  const laws = [];
  for (const f of mds) {
    try {
      laws.push(readLaw(join(krDir, dir, f)));
    } catch (e) {
      skipped.push(`${dir}/${f}: ${e.message}`);
    }
  }
  files += mds.length;
  if (laws.length) {
    const top = addLaw(lawParent, dirPos, laws[0]);
    laws.slice(1).forEach((law, i) => addLaw(top.id, top.extra + i, law));
  }
  if (++done % 200 === 0) process.stderr.write(`[legalize-kr] 변환 ${done}/${dirs.length} 폴더\n`);
});

admWanted.forEach((a, i) => {
  try {
    addLaw(admParent, i, readLaw(join(admRepo, a.path)));
    files += 1;
  } catch (e) {
    skipped.push(`${a.path}: ${e.message}`);
  }
});

// ---------- manifest ----------

let commit = null;
try {
  commit = execFileSync("git", ["-C", repo, "rev-parse", "HEAD"], { encoding: "utf8" }).trim();
} catch {
  commit = null; // git 폴더가 아니어도 변환은 한다 (기록만 빠진다)
}
const now = new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
const fileMeta = {};
fileMeta["pages.jsonl"] = pagesOut.close();
fileMeta["page_versions.jsonl"] = versionsOut.close();
for (const t of ["images", "page_editors", "project_editors"]) fileMeta[`${t}.jsonl`] = new Jsonl(`${t}.jsonl`).close();
const nPages = nextId - 1;
const manifest = {
  format: FORMAT, format_version: FORMAT_VERSION, created_at: now, created_by: "legalize-kr",
  project: { name: spaceName, avatar: null, labels: ["법령"] },
  rows: { pages: nPages, page_versions: nPages, images: 0, page_editors: 0, project_editors: 0, page_comments: 0 },
  files: Object.fromEntries(Object.entries(fileMeta).sort()),
  source: { repo: REPO_URL, commit, laws: files - skipped.length, skipped: skipped.length },
};
writeFileSync(join(out, "manifest.json"), JSON.stringify(manifest, null, 2));

const total = Object.values(fileMeta).reduce((s, m) => s + m.bytes, 0);
process.stderr.write(`[legalize-kr] 변환 끝: 법령 파일 ${files - skipped.length}개 → 페이지 ${nPages}개, ` +
  `${(total / 1024 / 1024).toFixed(0)}MB, ${((Date.now() - started) / 1000).toFixed(0)}초${commit ? `, 저장소 ${commit.slice(0, 12)}` : ""}\n`);
for (const s of skipped) process.stderr.write(`[legalize-kr] 건너뜀: ${s}\n`);
