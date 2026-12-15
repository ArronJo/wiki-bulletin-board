// 다국어 검사 — 사람이 실행한다: node scripts/i18n-check.mjs (frontend 폴더에서)
// 1) messages/ko 와 messages/en 의 열쇠가 같은가
// 2) src 의 코드(주석 제외)에 한글이 남아 있지 않은가 — 남아야 하는 줄은 끝에 // i18n-ok 를 붙인다
// 3) 문구에 작은따옴표 바로 뒤 자리표시('{이름}')가 없는가 — ICU 형식에서 ' 는 뒤를 글자 그대로 두라는 표시라
//    {이름} 이 값으로 바뀌지 않고 그대로 보인다 (2026-12-04 휴지통 완전 삭제 팝업에서 실제로 일어남). 따옴표를 보이려면 “ ” 나 '' 를 쓴다
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

let bad = 0;
const keys = (o, p = "") => Object.entries(o).flatMap(([k, v]) => (v && typeof v === "object" ? keys(v, `${p}${k}.`) : [`${p}${k}`]));
for (const f of readdirSync("messages/ko").filter((n) => n.endsWith(".json"))) {
  const ko = new Set(keys(JSON.parse(readFileSync(`messages/ko/${f}`, "utf8"))));
  const en = new Set(keys(JSON.parse(readFileSync(`messages/en/${f}`, "utf8"))));
  for (const k of ko) if (!en.has(k)) { console.error(`[i18n] 오류: en/${f} 에 없음: ${k}`); bad++; }
  for (const k of en) if (!ko.has(k)) { console.error(`[i18n] 오류: ko/${f} 에 없음: ${k}`); bad++; }
  for (const lang of ["ko", "en"]) {
    const flat = (o, p = "") => Object.entries(o).flatMap(([k, v]) => (v && typeof v === "object" ? flat(v, `${p}${k}.`) : [[`${p}${k}`, v]]));
    for (const [k, v] of flat(JSON.parse(readFileSync(`messages/${lang}/${f}`, "utf8")))) {
      // '' 는 따옴표 글자 하나라 괜찮다. 앞에 ' 가 하나뿐인 '{ 만 잡는다
      if (typeof v === "string" && /(^|[^'])'\{/.test(v)) {
        console.error(`[i18n] 오류: ${lang}/${f} ${k} — '{ 는 자리표시가 바뀌지 않는다. “{…}” 나 ''{…}'' 로 쓴다: ${v.slice(0, 80)}`);
        bad++;
      }
    }
  }
}

// 주석은 TypeScript 구문 분석기로 거른다 — 문자열 · 템플릿 · JSX 글자만 본다 (주석 속 '/*' 같은 글자에 속지 않게)
const ts = (await import("typescript")).default;
const walk = (d) => readdirSync(d).flatMap((n) => (statSync(join(d, n)).isDirectory() ? walk(join(d, n)) : [join(d, n)]));
const TEXT = new Set([ts.SyntaxKind.StringLiteral, ts.SyntaxKind.NoSubstitutionTemplateLiteral, ts.SyntaxKind.TemplateHead,
  ts.SyntaxKind.TemplateMiddle, ts.SyntaxKind.TemplateTail, ts.SyntaxKind.JsxText]);
for (const f of walk("src").filter((n) => /\.(tsx?|mjs)$/.test(n))) {
  const text = readFileSync(f, "utf8");
  const lines = text.split("\n");
  const src = ts.createSourceFile(f, text, ts.ScriptTarget.Latest, true, f.endsWith(".tsx") ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
  const seen = new Set();
  const visit = (node) => {
    if (TEXT.has(node.kind) && /[가-힣]/.test(node.getText(src))) {
      // 여러 줄 템플릿이면 한글이 실제로 있는 줄을 가리킨다
      const t = node.getText(src);
      const line = src.getLineAndCharacterOfPosition(node.getStart(src) + t.search(/[가-힣]/)).line;
      if (!seen.has(line) && !lines[line].includes("i18n-ok")) {
        seen.add(line);
        console.error(`[i18n] 한글: ${f}:${line + 1}: ${lines[line].trim().slice(0, 100)}`);
        bad++;
      }
    }
    ts.forEachChild(node, visit);
  };
  visit(src);
}
if (bad) {
  console.error(`[i18n] 오류 ${bad}건`);
  console.error("[i18n] 대안: 문구를 messages/{ko,en}/<영역>.json 에 옮기고 useTranslations · getTranslations 로 읽는다. 일부러 남기는 줄은 끝에 // i18n-ok");
  process.exit(1);
}
console.log("[i18n] 통과 — 열쇠 일치 · 코드에 한글 없음");
