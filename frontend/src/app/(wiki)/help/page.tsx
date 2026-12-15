"use client";

import { useEffect, useMemo, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { api } from "@/lib/api";
import { formatKst } from "@/lib/types";
import { useShell } from "@/components/WikiShell";
import { Modal } from "@/components/Modal";
import { RolesGuide } from "@/components/RolesGuide";

// 도움말 — 기본 정보 · 오픈소스 라이선스 · SBOM · CBOM (docs/design/06 §4-10).
// 내용은 빌드 때마다 scripts/oss-info.mjs 가 public/oss/ 에 새로 만든다 — 이 화면은 읽기만 한다.

type Pkg = { name: string; version: string; license: string; url: string | null; text: string | null; notice: string | null };
type Flagged = { name: string; version: string; license: string };
type Bom = { kind: "SBOM" | "CBOM"; label: string; label_en?: string | null; file: string; format: string; components: number; bytes: number; flagged: Flagged[] };
type LicenseInfo = { id: string; name: string | null; osi: boolean | null; url: string | null; spdx: string | null; text: string | null; category: string | null; exempt?: string | null; exempt_en?: string | null };
type CryptoAsset = {
  name: string;
  name_en?: string | null;
  purpose: string;
  purpose_en?: string | null;
  pqc: "vulnerable" | "ok" | "out-of-scope";
  basis: string;
  basis_en?: string | null;
  implementation: string;
  implementation_en?: string | null;
  uses: string[];
};
type OssInfo = {
  generated_at: string;
  product: { name: string; name_en?: string | null; version: string };
  build: { node: string; python: string };
  python: Pkg[];
  npm: Pkg[];
  collab: Pkg[];
  boms: Bom[];
  licenses: Record<string, LicenseInfo[]>;
  risky: Record<string, boolean>;
  riskyCategories: string[];
  crypto: CryptoAsset[];
};
type Health = { checks: Record<string, string> };

// licenses.json 의 한글 문구 옆에 있는 영어 문구(<이름>_en, 빌드 때 scripts/oss-info.mjs 가 넣는다).
// 화면 언어가 en 이면 영어를, 영어가 없으면(예전 빌드의 licenses.json) 한글을 보인다
function useLocalized() {
  const en = useLocale() === "en";
  return (ko: string, enText?: string | null) => (en && enText ? enText : ko);
}

// 위키 안의 페이지 제목으로 찾는다 — 저장된 제목 그대로 (docs/manual/src · src-en 의 맨 위 페이지 제목).
// 영어 화면은 영어판을 먼저 찾고, 없으면 한글판으로
const GUIDE_TITLE = "위키 사용 안내"; // i18n-ok
const GUIDE_TITLE_EN = "Wiki User Guide";
// 묶음 이름은 messages/*/shell.json help.groups.<key>
const GROUPS = ["python", "npm", "collab"] as const;

const ext = { target: "_blank", rel: "noopener noreferrer" } as const;
const SCANCODE_HELP = "https://scancode-licensedb.aboutcode.org/help.html";
const NIST_IR_8547 = "https://nvlpubs.nist.gov/nistpubs/ir/2026/NIST.IR.8547.pdf";

// ScanCode LicenseDB 분류의 뜻 (원문: SCANCODE_HELP 의 정의를 옮긴 것). 분류 이름(왼쪽)은 ScanCode 값 그대로, 뜻은 messages/*/shell.json help.categories.<key>
const CATEGORY_KEY = {
  Copyleft: "copyleft",
  "Copyleft Limited": "copyleftLimited",
  "Source-available": "sourceAvailable",
  Commercial: "commercial",
  "Proprietary Free": "proprietaryFree",
  "Free Restricted": "freeRestricted",
  Permissive: "permissive",
  "Public Domain": "publicDomain",
} as const;
type Category = keyof typeof CATEGORY_KEY;
const isCategory = (c: string | null): c is Category => c !== null && Object.hasOwn(CATEGORY_KEY, c);
const RED = "border-red-300 bg-red-100 text-red-900";

// 제목 옆 개수 배지
function Count({ n, unit }: { n: number; unit: string }) {
  return (
    <span className="inline-flex items-baseline gap-0.5 rounded-full bg-blue-700 px-2.5 py-0.5 text-sm font-bold text-white">
      {n}
      <span className="text-xs font-medium text-blue-100">{unit}</span>
    </span>
  );
}

// 목록은 처음에 닫혀 있다. 제목 줄을 누르면 연다
function LicenseTable({ title, items, risky }: { title: string; items: Pkg[]; risky: Record<string, boolean> }) {
  const t = useTranslations("shell");
  return (
    <details className="group mt-3 rounded border border-slate-200">
      <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2.5 hover:bg-slate-50 [&::-webkit-details-marker]:hidden">
        <span className="inline-block w-3 text-[10px] text-slate-500 transition-transform group-open:rotate-90" aria-hidden>▶</span>
        <h3 className="text-base font-semibold text-slate-900">
          {title} <span className="ml-1 inline-flex min-w-6 items-center justify-center rounded-full bg-slate-700 px-2 text-xs font-bold leading-5 text-white">{items.length}</span>
        </h3>
      </summary>
      <ul className="divide-y divide-slate-100 border-t border-slate-200">
        {items.map((p) => (
          <li key={`${p.name}@${p.version}`} className={`px-3 py-2 text-sm ${risky[p.license] ? "bg-red-100" : ""}`}>
            <details>
              <summary className="flex cursor-pointer items-baseline gap-3">
                <span className="min-w-0 flex-1 truncate font-medium text-slate-800">
                  {p.name} <span className="font-normal text-slate-500">{p.version}</span>
                </span>
                <span className={`shrink-0 rounded px-1.5 py-0.5 text-xs ${risky[p.license] ? "bg-red-200 text-red-900" : "bg-slate-100 text-slate-700"}`}>{p.license}</span>
              </summary>
              <div className="mt-2 space-y-2">
                {p.url && (
                  <a href={p.url} {...ext} className="text-xs text-blue-700 hover:underline">
                    {p.url}
                  </a>
                )}
                {p.text ? (
                  <pre className="max-h-64 overflow-auto overscroll-contain whitespace-pre-wrap rounded bg-slate-50 p-3 text-xs text-slate-700">{p.text}</pre>
                ) : (
                  <p className="text-xs text-slate-500">{t("help.noLicenseFile")}</p>
                )}
                {p.notice && <pre className="max-h-48 overflow-auto overscroll-contain whitespace-pre-wrap rounded bg-slate-50 p-3 text-xs text-slate-700">{p.notice}</pre>}
              </div>
            </details>
          </li>
        ))}
      </ul>
    </details>
  );
}

// 라이선스 하나의 설명 — SPDX 공식 목록의 이름 · OSI 승인 · 원문, 그리고 이 위키에서 그 라이선스를 쓰는 패키지
function LicenseDialog({ expr, info, packages, risky, onClose }: { expr: string; info: LicenseInfo[]; packages: { group: string; pkg: Pkg }[]; risky: boolean; onClose: () => void }) {
  const t = useTranslations("shell");
  const pick = useLocalized();
  const known = info.filter((l) => l.name);
  return (
    <Modal title={known.length === 1 && info.length === 1 ? `${known[0].name}` : expr} onClose={onClose} size="lg">
      <div className="space-y-4 text-sm">
        {risky && (
          <p className={`rounded border px-3 py-2 ${RED}`}>
            {t("help.riskyNotice")}
          </p>
        )}
        {info.map((l) =>
          l.name ? (
            <table key={l.id} className="w-full">
              <tbody>
                <tr className="border-b border-slate-100">
                  <th className="w-32 py-1.5 text-left font-medium text-slate-600">{t("help.spdxId")}</th>
                  <td className="py-1.5 font-mono text-slate-800">{l.id}</td>
                </tr>
                <tr className="border-b border-slate-100">
                  <th className="py-1.5 text-left font-medium text-slate-600">{t("help.officialName")}</th>
                  <td className="py-1.5 text-slate-800">{l.name}</td>
                </tr>
                <tr className="border-b border-slate-100">
                  <th className="py-1.5 text-left font-medium text-slate-600">{t("help.category")}</th>
                  <td className="py-1.5 text-slate-800">
                    {l.category ?? t("help.notInScancode")}
                    {isCategory(l.category) && <span className="mt-0.5 block text-xs text-slate-500">{t(`help.categories.${CATEGORY_KEY[l.category]}`)}</span>}
                    {l.exempt && <span className="mt-1 block rounded border border-slate-200 bg-slate-50 px-2 py-1 text-xs text-slate-700">{t("help.exempt", { reason: pick(l.exempt, l.exempt_en) })}</span>}
                  </td>
                </tr>
                <tr className="border-b border-slate-100">
                  <th className="py-1.5 text-left font-medium text-slate-600">{t("help.osiApproved")}</th>
                  <td className="py-1.5 text-slate-800">
                    {l.osi ? t("help.yes") : t("help.no")}
                    <span className="ml-2 text-xs text-slate-500">{t("help.osiHint")}</span>
                  </td>
                </tr>
                <tr className="border-b border-slate-100">
                  <th className="py-1.5 text-left font-medium text-slate-600">{t("help.original")}</th>
                  <td className="space-x-3 py-1.5">
                    {l.spdx && (
                      <a href={l.spdx} {...ext} className="text-blue-700 hover:underline">
                        {t("help.spdxPage")}
                      </a>
                    )}
                    {l.url && (
                      <a href={l.url} {...ext} className="break-all text-blue-700 hover:underline">
                        {l.url}
                      </a>
                    )}
                  </td>
                </tr>
              </tbody>
            </table>
          ) : (
            <p key={l.id} className="rounded bg-amber-50 px-3 py-2 text-amber-900">
              {t("help.nonSpdx", { id: l.id })}
            </p>
          ),
        )}
        <p className="text-xs text-slate-500">
          {t.rich("help.sources", {
            link: (c) => (
              <a href={SCANCODE_HELP} {...ext} className="text-blue-700 hover:underline">
                {c}
              </a>
            ),
          })}
        </p>

        <section>
          <h3 className="font-semibold text-slate-900">{t("help.packagesUsing", { count: packages.length })}</h3>
          <ul className="mt-1 max-h-48 divide-y divide-slate-100 overflow-auto overscroll-contain rounded border border-slate-200">
            {packages.map(({ group, pkg }) => (
              <li key={`${group}-${pkg.name}@${pkg.version}`} className="flex gap-2 px-3 py-1.5">
                <span className="min-w-0 flex-1 truncate text-slate-800">
                  {pkg.name} <span className="text-slate-500">{pkg.version}</span>
                </span>
                <span className="shrink-0 text-xs text-slate-500">{group}</span>
              </li>
            ))}
          </ul>
        </section>

        {known.map(
          (l) =>
            l.text && (
              <details key={`text-${l.id}`}>
                <summary className="cursor-pointer font-semibold text-slate-900">{t("help.viewFullText", { id: l.id })}</summary>
                <pre className="mt-2 max-h-72 overflow-auto overscroll-contain whitespace-pre-wrap rounded bg-slate-50 p-3 text-xs text-slate-700">{l.text}</pre>
              </details>
            ),
        )}
      </div>
    </Modal>
  );
}

function formatBytes(n: number): string {
  return n >= 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)}MB` : `${Math.max(1, Math.round(n / 1024))}KB`;
}

// SBOM · CBOM 설명 문구는 messages/*/shell.json help.bom.<kind>

// 파일 내려받기 — 화면이 fetch 로 받아 브라우저 안에서 저장한다.
// <a download> 는 Chrome 다운로드 관리자가 요청을 따로 보내는데, 자체 서명 인증서 서버에서 그 요청이
// HTTP 에 닿기 전에 "실패 - 네트워크 오류" 로 끝났다 (nginx 기록에 요청 없음, 2026-11-18). fetch 는 화면과 같은 연결을 쓴다.
function DownloadButton({ file }: { file: string }) {
  const t = useTranslations("shell");
  const [state, setState] = useState<"idle" | "busy" | "error">("idle");
  async function download() {
    setState("busy");
    try {
      const res = await fetch(`/oss/${file}`, { credentials: "same-origin" });
      if (!res.ok) throw new Error(String(res.status));
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = file;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 10_000);
      setState("idle");
    } catch {
      setState("error");
    }
  }
  return (
    <span className="flex shrink-0 flex-col items-end">
      <button
        type="button"
        onClick={download}
        disabled={state === "busy"}
        className="rounded bg-blue-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-800 disabled:opacity-50"
      >
        {state === "busy" ? t("help.downloading") : t("help.download")}
      </button>
      {state === "error" && <span className="mt-0.5 text-xs text-red-700">{t("help.downloadFailed")}</span>}
    </span>
  );
}

// SBOM · CBOM 내려받기 팝업
function BomDialog({ kind, items, onClose }: { kind: Bom["kind"]; items: Bom[]; onClose: () => void }) {
  const t = useTranslations("shell");
  const pick = useLocalized();
  return (
    <Modal title={t("help.bomDialogTitle", { kind })} onClose={onClose}>
      <div className="space-y-4">
        <p className="text-sm text-slate-600">{t(`help.bom.${kind}`)}</p>
        <ul className="divide-y divide-slate-100 rounded border border-slate-200">
          {items.map((b) => (
            <li key={b.file} className={`flex items-center gap-3 px-3 py-2 text-sm ${b.flagged?.length ? "bg-red-100" : ""}`}>
              <div className="min-w-0 flex-1">
                <p className="font-medium text-slate-800">{pick(b.label, b.label_en)}</p>
                <p className="text-xs text-slate-500">
                  {b.format} · {t("help.components", { count: b.components })} · {formatBytes(b.bytes)}
                </p>
                {b.flagged?.length > 0 && (
                  <p className="mt-0.5 text-xs text-red-900">
                    {t("help.flagged", { count: b.flagged.length, list: b.flagged.map((f) => `${f.name} (${f.license})`).join(", ") })}
                  </p>
                )}
              </div>
              <DownloadButton file={b.file} />
            </li>
          ))}
        </ul>
      </div>
    </Modal>
  );
}

function BomSection({ kind, items, onOpen }: { kind: Bom["kind"]; items: Bom[]; onOpen: () => void }) {
  const t = useTranslations("shell");
  return (
    <section>
      <h2 className="mt-15 text-xl font-bold text-slate-900">{kind}</h2>
      <p className="mt-2 text-sm text-slate-600">{t(`help.bom.${kind}`)}</p>
      {items.length > 0 ? (
        <button type="button" onClick={onOpen} className="mt-3 rounded border border-slate-300 px-3 py-1.5 text-sm text-slate-700 hover:bg-slate-100">
          {t("help.bomOpen", { kind, count: items.length })}
        </button>
      ) : (
        <p className="mt-3 text-sm text-slate-500">{t("help.bomNone", { kind })}</p>
      )}
    </section>
  );
}

// 양자내성 판정 이름은 messages/*/shell.json help.pqc.<값>

// CBOM 항목 — 양자 공격에 취약한 것은 빨간 배경 (NIST IR 8547)
function CryptoTable({ items }: { items: CryptoAsset[] }) {
  const t = useTranslations("shell");
  const pick = useLocalized();
  return (
    <div className="mt-4">
      <p className="text-xs text-slate-600">
        <span className={`mr-1 inline-block rounded border px-1.5 ${RED}`}>{t("help.redBackground")}</span>
        {t.rich("help.pqcLegend", {
          link: (c) => (
            <a href={NIST_IR_8547} {...ext} className="text-blue-700 hover:underline">
              {c}
            </a>
          ),
        })}
      </p>
      <table className="mt-2 w-full text-sm">
        <thead>
          <tr className="border-b border-slate-200 text-left text-xs text-slate-500">
            <th className="py-1.5 pr-2 font-medium">{t("help.colCrypto")}</th>
            <th className="py-1.5 pr-2 font-medium">{t("help.colUsage")}</th>
            <th className="w-24 py-1.5 font-medium">{t("help.colPqc")}</th>
          </tr>
        </thead>
        <tbody>
          {items.map((c) => (
            <tr key={c.name} className={`border-b border-slate-100 align-top ${c.pqc === "vulnerable" ? "bg-red-100" : ""}`}>
              <td className="py-2 pr-2 font-medium text-slate-800">{pick(c.name, c.name_en)}</td>
              <td className="py-2 pr-2 text-slate-700">
                {pick(c.purpose, c.purpose_en)}
                <span className="mt-0.5 block text-xs text-slate-500">{pick(c.implementation, c.implementation_en)} · {c.uses.join(", ")}</span>
                <span className="mt-0.5 block text-xs text-slate-500">{t("help.basis", { basis: pick(c.basis, c.basis_en) })}</span>
              </td>
              <td className={`py-2 text-xs font-semibold ${c.pqc === "vulnerable" ? "text-red-800" : "text-slate-600"}`}>{t(`help.pqc.${c.pqc}`)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function HelpPage() {
  const t = useTranslations("shell");
  const pick = useLocalized();
  const locale = useLocale();
  const { rows, navigate, me } = useShell();
  const [info, setInfo] = useState<OssInfo | null>(null);
  const [infoError, setInfoError] = useState(false);
  const [health, setHealth] = useState<Health | null>(null);
  const [bomOpen, setBomOpen] = useState<Bom["kind"] | null>(null);
  const [licenseOpen, setLicenseOpen] = useState<string | null>(null);

  useEffect(() => {
    fetch("/oss/licenses.json", { credentials: "same-origin" })
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then(setInfo)
      .catch(() => setInfoError(true));
    api<Health>("/api/health/details").then(setHealth).catch(() => {});
  }, []);

  const guideTitles = locale === "en" ? [GUIDE_TITLE_EN, GUIDE_TITLE] : [GUIDE_TITLE];
  const guide = guideTitles.map((title) => rows.find((r) => r.title === title)).find((r) => r !== undefined);
  const all = useMemo(
    () => (info ? GROUPS.flatMap((g) => info[g].map((pkg) => ({ group: t(`help.groups.${g}`), pkg }))) : []),
    [info, t],
  );
  const summary = useMemo(() => {
    const count = new Map<string, number>();
    for (const { pkg } of all) count.set(pkg.license, (count.get(pkg.license) ?? 0) + 1);
    return [...count.entries()].sort((a, b) => b[1] - a[1]);
  }, [all]);
  const boms = (kind: Bom["kind"]) => (info?.boms ?? []).filter((b) => b.kind === kind);

  const basics: [string, string][] = [
    [t("help.basics.product"), info ? `${pick(info.product.name, info.product.name_en)} ${info.product.version}` : "—"],
    [t("help.basics.builtAt"), info ? formatKst(info.generated_at) : "—"],
    [t("help.basics.buildEnv"), info ? `Node.js ${info.build.node} · Python ${info.build.python}` : "—"],
    [t("help.basics.storage"), health?.checks.sqlite ? `SQLite ${health.checks.sqlite}` : "—"],
    [t("help.basics.passwordHash"), health?.checks.password_hash ?? "—"],
    [t("help.basics.imageCheck"), health?.checks.image_check ?? "—"],
  ];

  return (
    <article className="mx-auto max-w-4xl px-10 py-6">
      <h1 className="text-3xl font-bold text-slate-900">{t("header.help")}</h1>

      <section>
        <h2 className="mt-8 text-xl font-bold text-slate-900">{t("help.basicInfo")}</h2>
        <table className="mt-3 w-full text-sm">
          <tbody>
            {basics.map(([k, v]) => (
              <tr key={k} className="border-b border-slate-100">
                <th className="w-40 py-2 text-left font-medium text-slate-600">{k}</th>
                <td className="py-2 text-slate-800">{v}</td>
              </tr>
            ))}
            <tr className="border-b border-slate-100">
              <th className="py-2 text-left font-medium text-slate-600">{t("help.usage")}</th>
              <td className="py-2">
                {guide ? (
                  <a
                    href={`/pages/${guide.id}`}
                    onClick={(e) => {
                      e.preventDefault();
                      navigate(`/pages/${guide.id}`);
                    }}
                    className="text-blue-700 hover:underline"
                  >
                    {guide.title}
                  </a>
                ) : (
                  <span className="text-slate-500">{t("help.guideMissing", { title: guideTitles[0] })}</span>
                )}
              </td>
            </tr>
          </tbody>
        </table>
      </section>

      {/* 역할과 권한 — 관리자(owner 이상)에게만. 내용도 서버가 관리자에게만 준다 */}
      {me.role !== "member" && <RolesGuide />}

      {infoError && <p className="mt-15 text-sm text-red-700">{t("help.infoMissing")}</p>}
      {info && (
        <>
          <section>
            <h2 className="mt-15 flex items-center gap-2 text-xl font-bold text-slate-900">
              {t("help.ossTitle")}
              <Count n={all.length} unit={t("help.unitPackages", { count: all.length })} />
              <Count n={summary.length} unit={t("help.unitLicenses", { count: summary.length })} />
            </h2>
            <p className="mt-2 text-sm text-slate-600">
              {t("help.ossDesc")}
            </p>
            <div className="mt-3 flex flex-wrap gap-1.5">
              {summary.map(([lic, n]) => (
                <button
                  key={lic}
                  type="button"
                  onClick={() => setLicenseOpen(lic)}
                  className={`rounded border px-2 py-0.5 text-xs hover:border-blue-300 ${info.risky?.[lic] ? RED : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-blue-50"}`}
                >
                  {lic}
                  <span className={`ml-1.5 inline-flex min-w-5 items-center justify-center rounded-full px-1.5 text-[11px] font-bold leading-5 ${info.risky?.[lic] ? "bg-red-700 text-white" : "bg-slate-700 text-white"}`}>{n}</span>
                </button>
              ))}
            </div>
            <p className="mt-3 text-xs text-slate-600">
              <span className={`mr-1 inline-block rounded border px-1.5 ${RED}`}>{t("help.redBackground")}</span>
              {t.rich("help.riskyLegend", {
                categories: (info.riskyCategories ?? []).join(" · "),
                link: (c) => (
                  <a href={SCANCODE_HELP} {...ext} className="text-blue-700 hover:underline">
                    {c}
                  </a>
                ),
              })}
            </p>
            <details className="mt-1 text-xs text-slate-600">
              <summary className="cursor-pointer text-blue-700">{t("help.viewCategories")}</summary>
              <dl className="mt-2 space-y-1.5 rounded border border-slate-200 p-3">
                {(Object.entries(CATEGORY_KEY) as [Category, (typeof CATEGORY_KEY)[Category]][]).map(([k, key]) => (
                  <div key={k} className={info.riskyCategories?.includes(k) ? "text-red-900" : ""}>
                    <dt className="inline font-semibold">{k}</dt> — <dd className="inline">{t(`help.categories.${key}`)}</dd>
                  </div>
                ))}
              </dl>
            </details>
          </section>

          <BomSection kind="SBOM" items={boms("SBOM")} onOpen={() => setBomOpen("SBOM")} />
          {/* 패키지 목록은 길어서 요약(라이선스 · SBOM) 아래에 둔다 (2026-11-19 요청자 지시) */}
          <section className="mt-6">
            {GROUPS.map((g) => (
              <LicenseTable key={g} title={t(`help.groups.${g}`)} items={info[g]} risky={info.risky ?? {}} />
            ))}
          </section>
          <BomSection kind="CBOM" items={boms("CBOM")} onOpen={() => setBomOpen("CBOM")} />
          {info.crypto?.length > 0 && <CryptoTable items={info.crypto} />}
        </>
      )}

      {info && bomOpen && <BomDialog kind={bomOpen} items={boms(bomOpen)} onClose={() => setBomOpen(null)} />}
      {info && licenseOpen && (
        <LicenseDialog
          expr={licenseOpen}
          info={info.licenses?.[licenseOpen] ?? [{ id: licenseOpen, name: null, osi: null, url: null, spdx: null, text: null }]}
          packages={all.filter(({ pkg }) => pkg.license === licenseOpen)}
          risky={!!info.risky?.[licenseOpen]}
          onClose={() => setLicenseOpen(null)}
        />
      )}
    </article>
  );
}
