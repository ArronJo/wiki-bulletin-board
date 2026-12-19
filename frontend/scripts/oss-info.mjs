// 빌드 때마다 오픈소스 라이선스 정보 · SBOM 을 새로 만든다 (`npm run build` 의 prebuild).
// 수집은 검증된 도구가 한다 — 이 파일은 도구를 부르고 결과를 한 파일로 모을 뿐이다.
//   파이썬: pip-licenses (목록 · 라이선스 전문), cyclonedx-py (SBOM)      ← backend/.venv-build
//   npm   : license-checker-rseidelsohn (목록), @cyclonedx/cyclonedx-npm (SBOM) ← devDependencies
// 도구나 운영 가상환경이 없으면 빌드를 멈춘다. 비어 있는 목록으로 조용히 넘어가지 않는다.
//   동기화 서버(collab/)도 npm 과 같은 도구로 따로 모은다
//   CBOM: backend/app/crypto_inventory.py(선언 목록)를 backend/tools/make_cbom.py 가 CycloneDX 로 만든다 ← backend/.venv-build
// 결과: public/oss/licenses.json · sbom-backend.cdx.json · sbom-frontend.cdx.json · sbom-collab.cdx.json (도움말 화면이 읽는다)
// 설명: docs/design/08. 실행.md §1-1

import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import spdx from "spdx-license-list";
import spdxFull from "spdx-license-list/full.js";

const FRONT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const BACK = resolve(FRONT, "../backend");
const COLLAB = resolve(FRONT, "../collab");
const OUT = join(FRONT, "public/oss");
// 가상환경 위치는 OS 마다 다르다 — 같은 소스 폴더를 WSL 과 Windows 가 함께 쓸 수 있어 폴더 이름을 나눈다.
//   Linux · macOS : backend/.venv · .venv-build, 실행 파일은 bin/<이름>      (scripts/build.sh 가 만든다)
//   Windows       : backend/.venv-win · .venv-build-win, 실행 파일은 Scripts\<이름>.exe (scripts/build.bat 가 만든다)
const WIN = process.platform === "win32";
const RUNTIME_VENV = join(BACK, WIN ? ".venv-win" : ".venv");
const BUILD_VENV = join(BACK, WIN ? ".venv-build-win" : ".venv-build");
const venvExe = (venv, name) => (WIN ? join(venv, "Scripts", `${name}.exe`) : join(venv, "bin", name));
const RUNTIME_PY = venvExe(RUNTIME_VENV, "python");
const tool = (name) => venvExe(BUILD_VENV, name);
// npm 도구는 node 로 패키지의 bin 스크립트를 직접 부른다. node_modules/.bin 의 바로가기는 OS 마다 모양이 달라
// (Windows 는 .cmd — 셸 없이 실행할 수 없다) 어느 OS 에서나 같은 방법으로 부르려고 이렇게 한다
function npmBin(dir, pkg, bin) {
  const meta = JSON.parse(readFileSync(join(dir, "node_modules", pkg, "package.json"), "utf8"));
  const rel = typeof meta.bin === "string" ? meta.bin : meta.bin?.[bin];
  if (!rel) fail(`${pkg} 의 package.json 에 bin '${bin}' 이 없다`);
  return join(dir, "node_modules", pkg, rel);
}

function fail(msg) {
  console.error(`\n[oss-info] 실패: ${msg}\n`);
  process.exit(1);
}

function run(cmd, args, opts = {}) {
  try {
    return execFileSync(cmd, args, { cwd: FRONT, encoding: "utf8", maxBuffer: 64 * 1024 * 1024, stdio: ["ignore", "pipe", "pipe"], ...opts });
  } catch (e) {
    fail(`${cmd} ${args.join(" ")}\n${e.stderr || e.message}`);
  }
}

for (const [path, why] of [
  [RUNTIME_PY, `운영 가상환경 ${RUNTIME_VENV} 가 없다 — scripts/build.sh (Windows: scripts\build.bat) 가 먼저 만든다`],
  [tool("pip-licenses"), `${BUILD_VENV} 에 pip-licenses 가 없다 — pip install -r backend/requirements-build.txt`],
  [tool("cyclonedx-py"), `${BUILD_VENV} 에 cyclonedx-bom 이 없다 — pip install -r backend/requirements-build.txt`],
  [join(COLLAB, "node_modules/@hocuspocus/server"), "collab/node_modules 가 없다 — (cd collab && npm ci)"],
]) {
  if (!existsSync(path)) fail(why);
}
mkdirSync(OUT, { recursive: true });

// ---------- 파이썬 ----------
const norm = (n) => n.toLowerCase().replace(/[-_.]+/g, "-");
// OS 별 의존성 — `; platform_system == "Windows"` 처럼 적힌 줄은 그 OS 에서만 기대한다 (pip 도 그 OS 에서만 설치한다).
// 예) pcodedmp 가 Windows 에서만 win-unicode-console 을 끌어온다 (2026-12-19 Windows build.bat 실측).
// platform_system 한 가지 비교만 읽는다 — 그 밖의 조건식은 판정을 틀리게 하지 않도록 멈춘다.
const PLATFORM = { win32: "Windows", darwin: "Darwin", linux: "Linux" }[process.platform];
const forThisOs = (line) => {
  const [, marker] = line.split(";");
  if (marker === undefined) return true;
  const m = marker.trim().match(/^platform_system\s*(==|!=)\s*["'](\w+)["']$/);
  if (!m) fail(`requirements.txt 의 조건식을 읽지 못한다: ${line}\n  platform_system == "Windows" 형태 한 가지만 쓴다.`);
  if (!PLATFORM) fail(`이 OS(${process.platform})는 platform_system 조건을 판정할 수 없다: ${line}`);
  return (m[2] === PLATFORM) === (m[1] === "==");
};
const wanted = new Set(
  readFileSync(join(BACK, "requirements.txt"), "utf8")
    .split("\n")
    .map((l) => l.replace(/#.*/, "").trim())
    .filter((l) => l && !l.startsWith("-"))
    .filter(forThisOs)
    .map((l) => norm(l.split(/[=<>!~;\[ ]/)[0])),
);
const py = JSON.parse(
  run(tool("pip-licenses"), [
    "--python", RUNTIME_PY, "--format=json", "--with-urls", "--with-license-file", "--with-notice-file", "--no-license-path",
  ]),
);
// 운영 가상환경 = requirements.txt 그대로여야 한다. 시험 도구(pytest 등)가 섞이면 목록 · SBOM 이 실제 배포와 달라진다
const found = new Set(py.map((p) => norm(p.Name)));
const extra = [...found].filter((n) => !wanted.has(n));
const missing = [...wanted].filter((n) => !found.has(n));
if (extra.length || missing.length) {
  fail(`${RUNTIME_VENV} 가 requirements.txt 와 다르다. 더 있음: [${extra.join(", ")}] 없음: [${missing.join(", ")}]
  시험 도구는 backend/.venv-test 에 설치한다 (docs/design/08 §4).`);
}
const unknown = (v) => (!v || v === "UNKNOWN" ? null : v);
const python = py
  .map((p) => ({
    name: p.Name,
    version: p.Version,
    license: unknown(p.License) ?? "UNKNOWN",
    url: unknown(p.URL),
    text: unknown(p.LicenseText),
    notice: unknown(p.NoticeText),
  }))
  .sort((a, b) => a.name.localeCompare(b.name));
run(tool("cyclonedx-py"), ["environment", RUNTIME_PY, "--of", "JSON", "-o", join(OUT, "sbom-backend.cdx.json")]);

// ---------- npm (실행에 들어가는 production 의존성만) ----------
function npmLicenses(dir) {
  const raw = JSON.parse(
    run(process.execPath, [
      npmBin(FRONT, "license-checker-rseidelsohn", "license-checker-rseidelsohn"), "--production", "--json", "--relativeLicensePath", "--excludePrivatePackages", "--start", dir,
    ]),
  );
  return Object.entries(raw)
  .map(([key, v]) => {
    const at = key.lastIndexOf("@");
    const file = v.licenseFile ? join(dir, v.licenseFile) : null;
    // 라이선스 파일이 없으면 도구가 README 를 가리킨다 — 그건 전문이 아니므로 싣지 않는다
    const isLicense = file && /licen[cs]e|copying|notice/i.test(file.split("/").pop());
    return {
      name: key.slice(0, at),
      version: key.slice(at + 1),
      license: Array.isArray(v.licenses) ? v.licenses.join(" OR ") : (v.licenses ?? "UNKNOWN"),
      url: v.repository ?? null,
      text: isLicense && existsSync(file) ? readFileSync(file, "utf8") : null,
      notice: null,
    };
  })
  .sort((a, b) => a.name.localeCompare(b.name));
}
const npm = npmLicenses(FRONT);
const collab = npmLicenses(COLLAB);
run(process.execPath, [npmBin(FRONT, "@cyclonedx/cyclonedx-npm", "cyclonedx-npm"), "--omit", "dev", "--output-file", join(OUT, "sbom-frontend.cdx.json")]);
run(process.execPath, [npmBin(FRONT, "@cyclonedx/cyclonedx-npm", "cyclonedx-npm"), "--omit", "dev", "--output-file", join(OUT, "sbom-collab.cdx.json")], { cwd: COLLAB });
run(tool("python"), ["-I", join(BACK, "tools/make_cbom.py"), join(OUT, "cbom.cdx.json")]);

// ---------- 라이선스 설명 (도움말 팝업). SPDX 공식 목록에서 가져온다 — 직접 쓰지 않는다 ----------
const licenses = {};
for (const expr of new Set([...python, ...npm, ...collab].map((p) => p.license))) {
  const ids = expr.split(/\s+(?:OR|AND|WITH)\s+|[()]/).map((s) => s.trim()).filter(Boolean);
  licenses[expr] = ids.map((id) => {
    const e = spdx[id];
    return e
      ? { id, name: e.name, osi: e.osiApproved, url: e.url, spdx: `https://spdx.org/licenses/${id}.html`, text: spdxFull[id]?.licenseText ?? null }
      : { id, name: null, osi: null, url: null, spdx: null, text: null }; // SPDX 식별자가 아닌 표기
  });
}

// ---------- 라이선스 분류 (ScanCode LicenseDB) · 빨간 표시 ----------
// 일반 회사가 쓸 때 문제가 될 수 있는 분류 — 도움말에서 빨간 배경으로 칠한다 (2026-11-18 요청자 결정, D-31).
// 분류 자체는 직접 정하지 않고 backend/tools/license_categories.py 가 ScanCode LicenseDB 에서 읽는다.
const RISKY_CATEGORIES = ["Copyleft", "Copyleft Limited", "Source-available", "Commercial", "Proprietary Free", "Free Restricted"];
const allIds = [...new Set(Object.values(licenses).flat().map((l) => l.id))];
const categories = JSON.parse(run(tool("python"), ["-I", join(BACK, "tools/license_categories.py")], { input: JSON.stringify(allIds), stdio: ["pipe", "pipe", "pipe"] }));
for (const list of Object.values(licenses)) for (const l of list) l.category = categories[l.id]?.category ?? null;
// 분류는 빨간 대상이지만 이 제품에서 쓰는 방식으로는 의무가 고지뿐인 라이선스 — 빨간 표시에서 뺀다. 이유는 도움말 팝업에 보인다
// ko · en 은 같은 뜻이다 — 한쪽을 고치면 다른 쪽도 고친다 (en 은 영어 화면용)
const NOT_RISKY = {
  "OFL-1.1": {
    ko: "폰트를 고치지 않고 쓰면 의무는 저작권 표시와 라이선스 전문을 함께 두는 것뿐이다 (OFL 1.1 조건 2). 고친 폰트만 OFL 로 배포 · 이름 변경 의무가 생긴다 (조건 3 · 5). 2026-11-19 요청자 결정",
    en: "When the font is used unmodified, the only obligation is to include the copyright notice and the full license text (OFL 1.1 condition 2). Only a modified font must be distributed under the OFL · renamed (conditions 3 · 5). Requester decision, 2026-11-19",
  },
};
for (const list of Object.values(licenses)) for (const l of list) {
  l.exempt = NOT_RISKY[l.id]?.ko ?? null;
  l.exempt_en = NOT_RISKY[l.id]?.en ?? null;
}
const risky = Object.fromEntries(Object.entries(licenses).map(([expr, list]) => [expr, list.some((l) => RISKY_CATEGORIES.includes(l.category) && !l.exempt)]));
const riskyIn = (pkgs) => pkgs.filter((p) => risky[p.license]).map(({ name, version, license }) => ({ name, version, license }));

// ---------- 내려받을 파일 목록 (도움말 팝업) ----------
function bomEntry(kind, [label, label_en], file, flagged = []) {
  const path = join(OUT, file);
  const doc = JSON.parse(readFileSync(path, "utf8"));
  return { kind, label, label_en, file, format: `CycloneDX ${doc.specVersion}`, components: (doc.components ?? []).length, bytes: statSync(path).size, flagged };
}
const boms = [
  bomEntry("SBOM", ["서버 (Python)", "Server (Python)"], "sbom-backend.cdx.json", riskyIn(python)),
  bomEntry("SBOM", ["화면 (npm)", "Web UI (npm)"], "sbom-frontend.cdx.json", riskyIn(npm)),
  bomEntry("SBOM", ["동기화 서버 (npm)", "Sync server (npm)"], "sbom-collab.cdx.json", riskyIn(collab)),
  bomEntry("CBOM", ["위키 전체 (선언 목록)", "Entire wiki (declared list)"], "cbom.cdx.json"),
];

// ---------- 암호 목록 (도움말 CBOM 섹션) — 만든 CBOM 파일에서 읽는다 ----------
const cbom = JSON.parse(readFileSync(join(OUT, "cbom.cdx.json"), "utf8"));
const crypto = cbom.components.map((c) => {
  const prop = Object.fromEntries((c.properties ?? []).map((p) => [p.name, p.value]));
  return {
    name: c.name,
    name_en: prop["wiki:name-en"] ?? null,
    purpose: c.description,
    purpose_en: prop["wiki:purpose-en"] ?? null,
    pqc: prop["wiki:pqc"],
    basis: prop["wiki:pqc-basis"],
    basis_en: prop["wiki:pqc-basis-en"] ?? null,
    implementation: prop["wiki:implementation"],
    implementation_en: prop["wiki:implementation-en"] ?? null,
    uses: (c.evidence?.occurrences ?? []).map((o) => `${o.location}:${o.line}`),
  };
});

// ---------- 기본 정보 ----------
const pkg = JSON.parse(readFileSync(join(FRONT, "package.json"), "utf8"));
const pyVersion = run(RUNTIME_PY, ["-I", "-c", "import platform;print(platform.python_version())"]).trim();
const info = {
  generated_at: new Date().toISOString(),
  product: { name: "위키", name_en: "Wiki", version: pkg.version },
  build: { node: process.versions.node, python: pyVersion },
  python,
  npm,
  collab,
  boms,
  licenses,
  risky,
  riskyCategories: RISKY_CATEGORIES,
  crypto,
};
writeFileSync(join(OUT, "licenses.json"), JSON.stringify(info));
console.log(`[oss-info] python ${python.length} · npm ${npm.length} · collab ${collab.length} · SBOM 3 · CBOM 1 → ${OUT}`);
