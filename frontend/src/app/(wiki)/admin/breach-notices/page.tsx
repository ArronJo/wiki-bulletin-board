"use client";

import { useCallback, useEffect, useId, useRef, useState, useSyncExternalStore, type FormEvent } from "react";
import { useTranslations } from "next-intl";
import { api, ApiError } from "@/lib/api";
import { csvCell } from "@/lib/csv";
import { formatKst } from "@/lib/types";
import { BREACH_CHECK_PATH, BREACH_FIELDS, BREACH_NOTICE_PATH, BREACH_NOTICES_EVENT, BreachNoticeBody, type BreachField, type BreachKind, type BreachNoticeData } from "@/components/BreachNotice";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { Modal } from "@/components/Modal";
import { ErrorText, TextInput } from "@/components/ui";
import { MESSAGES } from "../../../../../messages";

// 관리 — 개인정보 유출 안내 (2026-12-07 요청자 지시, backend/app/breach_notice_api.py)
// 쓰기 · 게시 · 끝내기는 최고 관리자만 (서버가 판정 — can_edit). 다른 관리자는 보기만 한다.
// 필수 칸 · 글자 수 · 최소 게시 날수는 서버가 준 값을 쓴다 (여기에 사본을 두지 않는다)
type Status = "draft" | "published" | "closed";
type Notice = BreachNoticeData & { status: Status; created_at: string; created_by: string | null; closed_at: string | null; days_posted: number | null; subjects: number };
type Listing = {
  notices: Notice[];
  can_edit: boolean;
  min_days: number;
  title_max: number;
  field_max: number;
  required: Record<BreachKind, BreachField[]>;
  subject_upload_max: number;
  subject_max: number;
  subject_key_max: number;
  subject_items_max: number;
};
type Draft = { kind: BreachKind; title: string } & Record<BreachField, string>;

const noSubscribe = () => () => {}; // 바뀌지 않는 값(접속 주소)을 브라우저에서만 읽는다 — 서버 렌더 때는 빈 값
const EMPTY: Draft = { kind: "breach", title: "", items: "", occurred: "", protect: "", response: "", contact: "", rights: "", extra: "" };
const STATUS_STYLE: Record<Status, string> = {
  draft: "bg-slate-100 text-slate-700 ring-slate-200",
  published: "bg-red-50 text-red-800 ring-red-200",
  closed: "bg-emerald-50 text-emerald-800 ring-emerald-200",
};

export default function BreachNotices() {
  const t = useTranslations("admin.breachNotices");
  const ta = useTranslations("admin");
  const tn = useTranslations("shell.breachNotice");
  const tc = useTranslations("common");
  const [data, setData] = useState<Listing | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<Notice | "new" | null>(null);
  const [viewing, setViewing] = useState<Notice | null>(null);
  const [subjectsOf, setSubjectsOf] = useState<Notice | null>(null); // 대상자별 유출 항목 올리기 (개인별 조회)
  const [confirm, setConfirm] = useState<{ what: "publish" | "close" | "delete"; notice: Notice } | null>(null);
  const [busy, setBusy] = useState(false);
  // 공개 화면 주소 — 이 서버에 브라우저가 접속한 주소 기준
  const origin = useSyncExternalStore(noSubscribe, () => window.location.origin, () => "");

  const load = useCallback(async () => {
    try {
      setData(await api<Listing>("/api/admin/breach-notices", { fresh: true }));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : ta("loadFailed"));
    }
  }, [ta]);

  useEffect(() => {
    api<Listing>("/api/admin/breach-notices")
      .then(setData)
      .catch((e) => setError(e instanceof ApiError ? e.message : ta("loadFailed")));
  }, [ta]);

  /** 서버가 알려 준 빈 필수 칸을 지금 언어의 이름표로 */
  const explain = useCallback(
    (e: unknown, kind: BreachKind, fallback: string) => {
      if (!(e instanceof ApiError)) return fallback;
      const missing = e.body.missing;
      if (e.code === "BREACH_NOTICE_INCOMPLETE" && Array.isArray(missing)) {
        return t("incomplete", { fields: (missing as BreachField[]).map((f) => tn(`field.${kind}.${f}`)).join(", ") });
      }
      return e.message;
    },
    [t, tn],
  );

  const changed = async () => {
    await load();
    window.dispatchEvent(new Event(BREACH_NOTICES_EVENT)); // 위 띠가 다시 읽는다
  };

  async function run() {
    if (!confirm || !data) return;
    const { what, notice } = confirm;
    setBusy(true);
    setError(null);
    try {
      if (what === "publish") await api(`/api/admin/breach-notices/${notice.id}/publish`, { method: "POST" });
      else if (what === "delete") await api(`/api/admin/breach-notices/${notice.id}`, { method: "DELETE" });
      else await api(`/api/admin/breach-notices/${notice.id}/close`, { method: "POST", body: { early: (notice.days_posted ?? 0) < data.min_days } });
      await changed();
    } catch (e) {
      setError(explain(e, notice.kind, ta("processFailed")));
    } finally {
      setBusy(false);
      setConfirm(null);
    }
  }

  const early = confirm?.what === "close" && data ? (confirm.notice.days_posted ?? 0) < data.min_days : false;

  return (
    <div className="mx-auto max-w-5xl px-10 py-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">{t("title")}</h1>
          <p className="mt-1 text-sm text-slate-600">{t("intro")}</p>
        </div>
        {data?.can_edit && (
          <button type="button" onClick={() => setEditing("new")} className="shrink-0 rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800">
            {t("new")}
          </button>
        )}
      </div>
      {data && <p className="mt-3 rounded bg-slate-50 px-3 py-2 text-xs leading-relaxed text-slate-600">{t("legal", { min: data.min_days })}</p>}
      {data && (
        <div className="mt-3 text-sm text-slate-700">
          <p>{t("publicUrls")}</p>
          <dl className="mt-1.5 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
            <dt className="text-slate-500">{t("publicUrlNotice")}</dt>
            <dd className="break-all font-mono text-xs leading-5 text-slate-900">{origin}{BREACH_NOTICE_PATH}</dd>
            <dt className="text-slate-500">{t("publicUrlLookup")}</dt>
            <dd className="break-all font-mono text-xs leading-5 text-slate-900">{origin}{BREACH_CHECK_PATH}</dd>
          </dl>
        </div>
      )}
      {data && !data.can_edit && <p className="mt-2 text-sm text-slate-500">{t("readOnly")}</p>}
      {error && <p role="alert" className="mt-3 rounded bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      {data === null && !error && <p className="mt-6 text-slate-400">{tc("loading")}</p>}
      {data?.notices.length === 0 && <p className="mt-6 text-slate-500">{t("empty")}</p>}
      {data && data.notices.length > 0 && (
        <div className="mt-6 overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-slate-200 text-left text-slate-500">
                <th className="whitespace-nowrap py-2 pr-4 font-medium">{t("col.status")}</th>
                <th className="whitespace-nowrap py-2 pr-4 font-medium">{t("col.kind")}</th>
                <th className="py-2 pr-4 font-medium">{t("col.title")}</th>
                <th className="whitespace-nowrap py-2 pr-4 font-medium">{t("col.published")}</th>
                <th className="whitespace-nowrap py-2 pr-4 font-medium">{t("col.days")}</th>
                <th className="whitespace-nowrap py-2 pr-4 font-medium">{t("col.subjects")}</th>
                <th className="whitespace-nowrap py-2 pr-4 font-medium">{t("col.by")}</th>
                <th className="py-2" />
              </tr>
            </thead>
            <tbody>
              {data.notices.map((n) => (
                <tr key={n.id} className="border-b border-slate-100 align-top">
                  <td className="whitespace-nowrap py-2 pr-4">
                    <span className={`inline-block rounded-full px-2 py-0.5 text-xs font-semibold ring-1 ${STATUS_STYLE[n.status]}`}>{t(`status.${n.status}`)}</span>
                  </td>
                  <td className="whitespace-nowrap py-2 pr-4 text-slate-700">{tn(`kind.${n.kind}`)}</td>
                  <td className="py-2 pr-4">
                    <button type="button" onClick={() => setViewing(n)} className="break-words text-left font-medium text-blue-700 hover:underline">
                      {n.title}
                    </button>
                  </td>
                  <td className="whitespace-nowrap py-2 pr-4 tabular-nums text-slate-600">{n.published_at ? formatKst(n.published_at) : "—"}</td>
                  <td className="whitespace-nowrap py-2 pr-4 tabular-nums text-slate-600">
                    {n.days_posted === null ? "—" : n.status === "published" ? t("daysOfMin", { days: n.days_posted, min: data.min_days }) : t("days", { days: n.days_posted })}
                  </td>
                  <td className="whitespace-nowrap py-2 pr-4 tabular-nums text-slate-600">{n.subjects > 0 ? t("subjectCount", { count: n.subjects }) : "—"}</td>
                  <td className="whitespace-nowrap py-2 pr-4 text-slate-700">{n.created_by ?? "—"}</td>
                  <td className="whitespace-nowrap py-2 text-right">
                    {data.can_edit && n.status !== "closed" && (
                      <button type="button" onClick={() => setEditing(n)} className="rounded border border-slate-300 px-3 py-1 text-sm hover:bg-slate-50">
                        {t("edit")}
                      </button>
                    )}
                    {data.can_edit && (
                      <button type="button" onClick={() => setSubjectsOf(n)} className="ml-2 rounded border border-slate-300 px-3 py-1 text-sm hover:bg-slate-50">
                        {t("subjects.open")}
                      </button>
                    )}
                    {data.can_edit && n.status === "draft" && (
                      <>
                        <button type="button" onClick={() => setConfirm({ what: "publish", notice: n })} className="ml-2 rounded bg-red-700 px-3 py-1 text-sm font-semibold text-white hover:bg-red-800">
                          {t("publish")}
                        </button>
                        <button type="button" onClick={() => setConfirm({ what: "delete", notice: n })} className="ml-2 rounded border border-red-300 px-3 py-1 text-sm text-red-700 hover:bg-red-50">
                          {t("delete")}
                        </button>
                      </>
                    )}
                    {data.can_edit && n.status === "published" && (
                      <button type="button" onClick={() => setConfirm({ what: "close", notice: n })} className="ml-2 rounded border border-slate-300 px-3 py-1 text-sm hover:bg-slate-50">
                        {t("close")}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {viewing && (
        <Modal title={t("previewTitle")} onClose={() => setViewing(null)} size="lg">
          <BreachNoticeBody notice={viewing} />
        </Modal>
      )}
      {subjectsOf && data && (
        <SubjectsDialog
          notice={data.notices.find((n) => n.id === subjectsOf.id) ?? subjectsOf}
          limits={{ chunk: data.subject_upload_max, total: data.subject_max, keyMax: data.subject_key_max, itemsMax: data.subject_items_max }}
          onChanged={changed}
          onClose={() => setSubjectsOf(null)}
        />
      )}
      {editing && data && (
        <Editor
          notice={editing === "new" ? null : editing}
          limits={data}
          explain={explain}
          onClose={() => setEditing(null)}
          onSaved={async () => {
            setEditing(null);
            await changed();
          }}
        />
      )}
      {confirm?.what === "publish" && (
        <ConfirmDialog title={t("publishTitle")} confirmLabel={t("publish")} danger busy={busy} onCancel={() => setConfirm(null)} onConfirm={run}>
          {t("publishBody", { title: confirm.notice.title })}
        </ConfirmDialog>
      )}
      {confirm?.what === "delete" && (
        <ConfirmDialog title={t("deleteTitle")} confirmLabel={t("delete")} danger busy={busy} onCancel={() => setConfirm(null)} onConfirm={run}>
          {t("deleteBody", { title: confirm.notice.title })}
        </ConfirmDialog>
      )}
      {confirm?.what === "close" && data && (
        <ConfirmDialog
          title={t("closeTitle")}
          confirmLabel={early ? t("closeEarlyConfirm", { min: data.min_days }) : t("close")}
          danger={early}
          busy={busy}
          onCancel={() => setConfirm(null)}
          onConfirm={run}
        >
          <p>{t("closeBody", { title: confirm.notice.title, days: confirm.notice.days_posted ?? 0 })}</p>
          {early && <p className="mt-3 rounded bg-red-50 px-3 py-2 text-red-800">{t("closeEarly", { days: confirm.notice.days_posted ?? 0, min: data.min_days })}</p>}
        </ConfirmDialog>
      )}
    </div>
  );
}

/** 쓰기 · 고치기 팝업. 초안은 제목만 있어도 저장한다 — 필수 칸은 게시할 때 서버가 본다 (게시 중인 안내는 저장할 때) */
function Editor({
  notice,
  limits,
  explain,
  onClose,
  onSaved,
}: {
  notice: Notice | null;
  limits: Listing;
  explain: (e: unknown, kind: BreachKind, fallback: string) => string;
  onClose: () => void;
  onSaved: () => void;
}) {
  const t = useTranslations("admin.breachNotices");
  const tn = useTranslations("shell.breachNotice");
  const tc = useTranslations("common");
  const [draft, setDraft] = useState<Draft>(() => {
    if (!notice) return EMPTY;
    const d: Draft = { ...EMPTY, kind: notice.kind, title: notice.title };
    for (const f of BREACH_FIELDS) d[f] = notice[f];
    return d;
  });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const published = notice?.status === "published";
  const required = limits.required[draft.kind];

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      if (notice) await api(`/api/admin/breach-notices/${notice.id}`, { method: "PUT", body: draft });
      else await api("/api/admin/breach-notices", { method: "POST", body: draft });
      onSaved();
    } catch (err) {
      setError(explain(err, draft.kind, t("saveFailed")));
      setBusy(false);
    }
  }

  return (
    <Modal title={notice ? t("editorEdit") : t("editorNew")} onClose={onClose} size="lg">
      <form onSubmit={submit} className="space-y-4">
        {published && <p className="rounded bg-amber-50 px-3 py-2 text-sm text-amber-900">{t("editingPublished")}</p>}
        <fieldset>
          <legend className="mb-1 text-sm font-medium text-slate-700">{t("kindLabel")}</legend>
          <div className="space-y-1">
            {(["breach", "possible"] as const).map((k) => (
              <label key={k} className="flex items-start gap-2 text-sm text-slate-800">
                <input type="radio" name="kind" className="mt-1" checked={draft.kind === k} onChange={() => setDraft({ ...draft, kind: k })} />
                <span>
                  <span className="font-medium">{tn(`kind.${k}`)}</span>
                  <span className="ml-2 text-xs text-slate-500">{k === "breach" ? t("kindBreachHint") : t("kindPossibleHint")}</span>
                </span>
              </label>
            ))}
          </div>
        </fieldset>
        <label className="block">
          <span className="mb-1 block text-sm font-medium text-slate-700">{t("titleLabel")}</span>
          <TextInput value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} maxLength={limits.title_max} placeholder={t("titlePlaceholder")} required autoFocus />
        </label>
        <p className="text-xs text-slate-500">{t("unknownHint")}</p>
        {BREACH_FIELDS.map((f) => {
          const must = required.includes(f);
          return (
            <label key={f} className="block">
              <span className="mb-1 flex items-baseline gap-2 text-sm font-medium text-slate-700">
                {tn(`field.${draft.kind}.${f}`)}
                <span className={`text-xs font-normal ${must ? "text-red-700" : "text-slate-400"}`}>{must ? t("required") : t("optional")}</span>
                <span className="ml-auto text-xs font-normal tabular-nums text-slate-400">
                  {draft[f].length} / {limits.field_max}
                </span>
              </span>
              <textarea
                value={draft[f]}
                onChange={(e) => setDraft({ ...draft, [f]: e.target.value })}
                maxLength={limits.field_max}
                rows={3}
                className="w-full rounded border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20"
              />
              {f === "items" && <span className="mt-1 block text-xs text-slate-500">{t("itemsHint")}</span>}
            </label>
          );
        })}
        <ErrorText>{error}</ErrorText>
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="rounded px-4 py-2 text-sm text-slate-700 hover:bg-slate-100">
            {tc("cancel")}
          </button>
          <button type="submit" disabled={busy || !draft.title.trim()} className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
            {published || notice?.status === "closed" ? tc("save") : t("saveDraft")}
          </button>
        </div>
      </form>
    </Modal>
  );
}

type Code = { key: string; code: string };
type Row = { key: string; items: string; line: number }; // line — 파일의 줄 번호 (오류 안내용)
type Limits = { chunk: number; total: number; keyMax: number; itemsMax: number };

const CSV_MAX_BYTES = 5 * 1024 * 1024;
const PREVIEW_ROWS = 5;
const SHOW_ERRORS = 10;

/** 서버(_norm_key)와 같은 규칙으로 맞춘 식별값 — 파일 안의 겹침을 올리기 전에 찾는다 (최종 판정은 서버) */
function normKey(v: string): string {
  return v.normalize("NFKC").split(/\s+/).filter(Boolean).join(" ").toLowerCase();
}

/** 엑셀이 저장한 CSV 는 UTF-8(BOM) 이거나 CP949 다. UTF-8 로 못 읽으면 CP949(euc-kr) 로 읽는다 */
function decodeCsv(buf: ArrayBuffer): string {
  let text: string;
  try {
    text = new TextDecoder("utf-8", { fatal: true }).decode(buf);
  } catch {
    text = new TextDecoder("euc-kr").decode(buf);
  }
  return text.replace(/^﻿/, "");
}

/** RFC 4180 CSV — 큰따옴표로 감싼 칸 안의 쉼표 · 줄바꿈 · "" 를 읽는다. 칸마다 시작한 줄 번호를 함께 준다 */
function parseCsv(text: string): { cells: string[]; line: number }[] {
  const out: { cells: string[]; line: number }[] = [];
  let cells: string[] = [];
  let cell = "";
  let quoted = false;
  let line = 1;
  let rowLine = 1;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (quoted) {
      if (ch === '"' && text[i + 1] === '"') {
        cell += '"';
        i++;
      } else if (ch === '"') quoted = false;
      else {
        if (ch === "\n") line++;
        cell += ch;
      }
    } else if (ch === '"' && cell === "") quoted = true;
    else if (ch === ",") {
      cells.push(cell);
      cell = "";
    } else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && text[i + 1] === "\n") i++;
      cells.push(cell);
      out.push({ cells, line: rowLine });
      cells = [];
      cell = "";
      line++;
      rowLine = line;
    } else cell += ch;
  }
  if (cell !== "" || cells.length) {
    cells.push(cell);
    out.push({ cells, line: rowLine });
  }
  return out;
}

/** 머리글 줄인가 — 양식의 머리글(모든 화면 언어) 또는 흔한 영문 머리글 */
const HEADER_WORDS = new Set([
  ...Object.values(MESSAGES).map((m) => normKey(m.admin.breachNotices.subjects.colKey)),
  "key", "id", "email", "identifier",
]);

type ErrKey = "errColumns" | "errEmpty" | "errLong" | "errDup";
type Parsed = { rows: Row[]; errors: { key: ErrKey; values: Record<string, string | number> }[] };

function readRows(text: string, limits: Limits): Parsed {
  const rows: Row[] = [];
  const errors: Parsed["errors"] = [];
  const seen = new Map<string, number>();
  const records = parseCsv(text);
  records.forEach(({ cells, line }, i) => {
    const trimmed = cells.map((c) => c.trim());
    while (trimmed.length && trimmed[trimmed.length - 1] === "") trimmed.pop(); // 엑셀이 붙이는 빈 칸
    if (trimmed.length === 0) return; // 빈 줄
    if (i === 0 && HEADER_WORDS.has(normKey(trimmed[0]))) return;
    if (trimmed.length > 2) return void errors.push({ key: "errColumns", values: { line } });
    const [key = "", items = ""] = trimmed;
    if (!key || !items) return void errors.push({ key: "errEmpty", values: { line } });
    const k = normKey(key);
    if (k.length > limits.keyMax || items.split(/\s+/).join(" ").length > limits.itemsMax) {
      return void errors.push({ key: "errLong", values: { line, keyMax: limits.keyMax, itemsMax: limits.itemsMax } });
    }
    const first = seen.get(k);
    if (first !== undefined) return void errors.push({ key: "errDup", values: { line, first } });
    seen.set(k, line);
    rows.push({ key, items, line });
  });
  return { rows, errors };
}

/** 칸은 csvCell(@/lib/csv) 로 — 표 계산 프로그램이 수식으로 읽지 않게 */
function saveCsv(name: string, table: string[][]) {
  // BOM — 표 계산 프로그램이 UTF-8 로 읽게
  const url = URL.createObjectURL(new Blob(["﻿" + table.map((r) => r.map(csvCell).join(",")).join("\r\n") + "\r\n"], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

/**
 * 대상자별 유출 항목 올리기 — CSV 파일 · 한 명씩 등록 (2026-12-07 요청자 지시).
 * 서버가 한 명마다 조회 코드를 만들어 그 응답에서만 준다 (식별값 · 코드는 저장하지 않는다).
 * 이 창에서 만든 코드는 창을 닫기 전까지 아래 표에 쌓이고, CSV 로 내려받는다. 닫으면 다시 볼 수 없다
 */
function SubjectsDialog({ notice, limits, onChanged, onClose }: { notice: Notice; limits: Limits; onChanged: () => Promise<void>; onClose: () => void }) {
  const t = useTranslations("admin.breachNotices.subjects");
  const tc = useTranslations("common");
  const [mode, setMode] = useState<"csv" | "one">("csv");
  const [codes, setCodes] = useState<Code[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [clearArmed, setClearArmed] = useState(false);
  const closed = notice.status === "closed";
  const checkUrl = typeof window === "undefined" ? BREACH_CHECK_PATH : `${window.location.origin}${BREACH_CHECK_PATH}`;

  // CSV
  const fileRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<{ name: string; parsed: Parsed } | null>(null);
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  // 한 명씩
  const keyId = useId();
  const [oneKey, setOneKey] = useState("");
  const [oneItems, setOneItems] = useState("");
  const [lastOne, setLastOne] = useState<Code | null>(null);

  const anyCodes = codes.length > 0;
  // 만든 코드가 있으면 닫기를 한 번 더 받는다 (브라우저 confirm() 은 쓰지 않는다 — docs/design/06 §1-5).
  // 코드를 내려받았으면 바로 닫는다
  const [downloaded, setDownloaded] = useState(0);
  const [closeArmed, setCloseArmed] = useState(false);
  const unsaved = codes.length > downloaded;
  const tryClose = () => {
    if (unsaved && !closeArmed) return setCloseArmed(true);
    onClose();
  };

  /** 서버가 준 오류 — 줄 번호를 파일의 줄로 바꿔 보인다 */
  function serverError(err: unknown, lineOf: (i: number) => number, fallback: string): string {
    if (!(err instanceof ApiError)) return fallback;
    const i = typeof err.body.line === "number" ? err.body.line : null;
    if (i !== null && err.code === "BREACH_SUBJECT_EXISTS") return t("errExists", { line: lineOf(i) });
    if (i !== null && err.code === "BREACH_SUBJECT_INVALID") return t("errLong", { line: lineOf(i), keyMax: limits.keyMax, itemsMax: limits.itemsMax });
    if (i !== null && err.code === "BREACH_SUBJECT_DUPLICATE") return t("errDupServer", { line: lineOf(i) });
    return err.message;
  }

  async function pick(f: File | undefined) {
    setError(null);
    setFile(null);
    if (!f) return;
    if (f.size > CSV_MAX_BYTES) return setError(t("csvTooBig", { maxMb: CSV_MAX_BYTES / 1024 / 1024 }));
    try {
      const parsed = readRows(decodeCsv(await f.arrayBuffer()), limits);
      if (parsed.rows.length === 0 && parsed.errors.length === 0) return setError(t("csvNone"));
      if (notice.subjects + parsed.rows.length > limits.total) return setError(t("csvTooMany", { max: limits.total, have: notice.subjects }));
      setFile({ name: f.name, parsed });
    } catch {
      setError(t("csvReadFailed"));
    } finally {
      if (fileRef.current) fileRef.current.value = ""; // 같은 파일을 고쳐 다시 고를 수 있게
    }
  }

  async function uploadCsv() {
    if (!file || busy || file.parsed.errors.length) return;
    const rows = file.parsed.rows;
    setBusy(true);
    setError(null);
    let done = 0;
    setProgress({ done, total: rows.length });
    try {
      // 서버는 한 번에 limits.chunk 명까지 받는다 — 나눠 보낸다. 겹침은 서버가 요청을 넘어 막는다
      for (let start = 0; start < rows.length; start += limits.chunk) {
        const part = rows.slice(start, start + limits.chunk);
        try {
          const r = await api<{ codes: Code[] }>(`/api/admin/breach-notices/${notice.id}/subjects`, {
            method: "POST",
            body: { rows: part.map(({ key, items }) => ({ key, items })) },
            fresh: true,
          });
          setCodes((c) => [...c, ...r.codes]);
          done += part.length;
          setProgress({ done, total: rows.length });
        } catch (err) {
          const msg = serverError(err, (i) => part[i - 1]?.line ?? 0, t("uploadFailed"));
          setError(done > 0 ? t("csvPartial", { done, total: rows.length, error: msg }) : msg);
          return;
        }
      }
      setFile(null);
    } finally {
      setBusy(false);
      setProgress(null);
      await onChanged();
    }
  }

  async function addOne(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    const key = oneKey.trim();
    const items = oneItems.trim();
    if (!key || !items) return setError(t("oneEmpty"));
    if (normKey(key).length > limits.keyMax || items.length > limits.itemsMax) return setError(t("oneLong", { keyMax: limits.keyMax, itemsMax: limits.itemsMax }));
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ codes: Code[] }>(`/api/admin/breach-notices/${notice.id}/subjects`, { method: "POST", body: { rows: [{ key, items }] }, fresh: true });
      setCodes((c) => [...c, ...r.codes]);
      setLastOne(r.codes[0] ?? null);
      setOneKey("");
      setOneItems("");
      await onChanged();
      document.getElementById(keyId)?.focus(); // 다음 사람을 바로 적게
    } catch (err) {
      setError(err instanceof ApiError && err.code === "BREACH_SUBJECT_EXISTS" ? t("oneExists") : serverError(err, () => 1, t("uploadFailed")));
    } finally {
      setBusy(false);
    }
  }

  async function clear() {
    if (!clearArmed) return setClearArmed(true);
    setBusy(true);
    setError(null);
    try {
      await api(`/api/admin/breach-notices/${notice.id}/subjects`, { method: "DELETE", fresh: true });
      setCodes([]);
      setLastOne(null);
      await onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("clearFailed"));
    } finally {
      setBusy(false);
      setClearArmed(false);
    }
  }

  const tabClass = (on: boolean) =>
    `rounded-t px-4 py-2 text-sm ${on ? "border border-b-white border-slate-300 bg-white font-semibold text-slate-900" : "text-slate-600 hover:text-slate-900"}`;

  return (
    <Modal title={t("title", { title: notice.title })} onClose={tryClose} size="lg">
      <div className="space-y-4">
        <p className="text-sm leading-relaxed text-slate-700">
          {t("intro")} <span className="break-all font-mono text-xs text-slate-900">{checkUrl}</span>
        </p>
        <p className="text-sm font-medium text-slate-800">{t("current", { count: notice.subjects })}</p>
        <p className="text-xs leading-relaxed text-slate-500">{t("stored")}</p>
        {closed && <p className="rounded bg-slate-100 px-3 py-2 text-sm text-slate-700">{t("closedNote")}</p>}

        {!closed && (
          <div>
            <div role="tablist" className="-mb-px flex gap-1 border-b border-slate-300">
              <button type="button" role="tab" aria-selected={mode === "csv"} onClick={() => (setMode("csv"), setError(null))} className={tabClass(mode === "csv")}>
                {t("tabCsv")}
              </button>
              <button type="button" role="tab" aria-selected={mode === "one"} onClick={() => (setMode("one"), setError(null))} className={tabClass(mode === "one")}>
                {t("tabOne")}
              </button>
            </div>
            <div role="tabpanel" className="space-y-3 rounded-b border border-t-0 border-slate-300 p-4">
              {mode === "csv" ? (
                <>
                  <p className="text-xs leading-relaxed text-slate-600">{t("csvHint", { maxMb: CSV_MAX_BYTES / 1024 / 1024, max: limits.total })}</p>
                  <div className="flex flex-wrap items-center gap-2">
                    <input ref={fileRef} type="file" accept=".csv,text/csv" hidden onChange={(e) => pick(e.target.files?.[0])} />
                    <button type="button" disabled={busy} onClick={() => fileRef.current?.click()} className="rounded border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-50 disabled:opacity-50">
                      {t("csvPick")}
                    </button>
                    <button
                      type="button"
                      onClick={() => saveCsv("breach-subjects-template.csv", [[t("colKey"), t("colItems")], [t("templateExampleKey"), t("templateExampleItems")]])}
                      className="text-sm text-blue-700 hover:underline"
                    >
                      {t("template")}
                    </button>
                  </div>
                  {file && (
                    <div className="space-y-2">
                      <p className="text-sm text-slate-800">{t("csvRead", { name: file.name, count: file.parsed.rows.length })}</p>
                      {file.parsed.errors.length > 0 ? (
                        <div role="alert" className="rounded bg-red-50 px-3 py-2 text-sm text-red-800">
                          <p className="font-semibold">{t("csvErrors", { count: file.parsed.errors.length })}</p>
                          <ul className="mt-1 list-disc pl-5">
                            {file.parsed.errors.slice(0, SHOW_ERRORS).map((e, i) => (
                              <li key={i}>{t(e.key, e.values)}</li>
                            ))}
                          </ul>
                          {file.parsed.errors.length > SHOW_ERRORS && <p className="mt-1 text-xs">{t("csvMoreErrors", { count: file.parsed.errors.length - SHOW_ERRORS })}</p>}
                        </div>
                      ) : (
                        <>
                          <p className="text-xs text-slate-500">{t("csvPreview", { n: Math.min(PREVIEW_ROWS, file.parsed.rows.length) })}</p>
                          <div className="overflow-x-auto rounded border border-slate-200">
                            <table className="w-full text-sm">
                              <thead>
                                <tr className="border-b border-slate-200 bg-slate-50 text-left text-slate-500">
                                  <th className="w-14 px-3 py-1.5 font-medium">{t("colLine")}</th>
                                  <th className="px-3 py-1.5 font-medium">{t("colKey")}</th>
                                  <th className="px-3 py-1.5 font-medium">{t("colItems")}</th>
                                </tr>
                              </thead>
                              <tbody>
                                {file.parsed.rows.slice(0, PREVIEW_ROWS).map((r) => (
                                  <tr key={r.line} className="border-b border-slate-100 last:border-0">
                                    <td className="px-3 py-1.5 tabular-nums text-slate-400">{r.line}</td>
                                    <td className="break-all px-3 py-1.5 text-slate-800">{r.key}</td>
                                    <td className="break-words px-3 py-1.5 text-slate-700">{r.items}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                          <div className="flex items-center justify-end gap-3">
                            {progress && <span className="text-sm tabular-nums text-slate-600">{t("csvProgress", progress)}</span>}
                            <button type="button" onClick={uploadCsv} disabled={busy} className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
                              {t("csvUpload", { count: file.parsed.rows.length })}
                            </button>
                          </div>
                        </>
                      )}
                    </div>
                  )}
                </>
              ) : (
                <form onSubmit={addOne} className="space-y-3">
                  <label className="block">
                    <span className="mb-1 block text-sm font-medium text-slate-700">{t("colKey")}</span>
                    <TextInput id={keyId} value={oneKey} onChange={(e) => setOneKey(e.target.value)} maxLength={limits.keyMax} placeholder={t("templateExampleKey")} autoComplete="off" spellCheck={false} autoFocus />
                  </label>
                  <label className="block">
                    <span className="mb-1 block text-sm font-medium text-slate-700">{t("colItems")}</span>
                    <TextInput value={oneItems} onChange={(e) => setOneItems(e.target.value)} maxLength={limits.itemsMax} placeholder={t("templateExampleItems")} autoComplete="off" />
                  </label>
                  {lastOne && (
                    <p role="status" className="rounded bg-emerald-50 px-3 py-2 text-sm text-emerald-900">
                      {t.rich("oneDone", { key: lastOne.key, code: lastOne.code, b: (c) => <b className="font-mono tracking-wider">{c}</b> })}
                    </p>
                  )}
                  <div className="flex justify-end">
                    <button type="submit" disabled={busy || !oneKey.trim() || !oneItems.trim()} className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
                      {t("oneSubmit")}
                    </button>
                  </div>
                </form>
              )}
              <ErrorText>{error}</ErrorText>
            </div>
          </div>
        )}
        {closed && <ErrorText>{error}</ErrorText>}

        {anyCodes && (
          <div className="rounded border border-amber-300 bg-amber-50 p-3">
            <p className="text-sm font-bold text-amber-900">{t("codesTitle", { count: codes.length })}</p>
            <p className="mt-1 text-xs leading-relaxed text-amber-900">{t("doneWarn")}</p>
            <div className="mt-2 max-h-56 overflow-auto rounded border border-amber-200 bg-white">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-slate-200 text-left text-slate-500">
                    <th className="px-3 py-1.5 font-medium">{t("colKey")}</th>
                    <th className="px-3 py-1.5 font-medium">{t("colCode")}</th>
                  </tr>
                </thead>
                <tbody>
                  {codes.map((c) => (
                    <tr key={c.key} className="border-b border-slate-100 last:border-0">
                      <td className="break-all px-3 py-1.5 text-slate-800">{c.key}</td>
                      <td className="whitespace-nowrap px-3 py-1.5 font-mono tracking-wider text-slate-900">{c.code}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <button
              type="button"
              onClick={() => {
                saveCsv(`breach-lookup-codes-${notice.id}.csv`, [[t("colKey"), t("colCode")], ...codes.map((c) => [c.key, c.code])]);
                setDownloaded(codes.length);
                setCloseArmed(false);
              }}
              className="mt-3 rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800"
            >
              {t("download")}
            </button>
          </div>
        )}

        {closeArmed && unsaved && (
          <p role="alert" className="rounded bg-red-50 px-3 py-2 text-sm text-red-800">
            {t("closeWithCodes")}
          </p>
        )}
        <div className="flex items-center justify-between gap-2 border-t border-slate-100 pt-4">
          {notice.subjects > 0 ? (
            <button type="button" onClick={clear} disabled={busy} className={`rounded px-3 py-1.5 text-sm disabled:opacity-50 ${clearArmed ? "bg-red-700 font-semibold text-white hover:bg-red-800" : "border border-red-300 text-red-700 hover:bg-red-50"}`}>
              {clearArmed ? t("clearConfirm", { count: notice.subjects }) : t("clear")}
            </button>
          ) : (
            <span />
          )}
          <button type="button" onClick={tryClose} className={`rounded px-4 py-2 text-sm ${closeArmed && unsaved ? "bg-red-700 font-semibold text-white hover:bg-red-800" : "text-slate-700 hover:bg-slate-100"}`}>
            {closeArmed && unsaved ? t("closeAnyway") : tc("close")}
          </button>
        </div>
      </div>
    </Modal>
  );
}
