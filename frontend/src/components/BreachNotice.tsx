"use client";

import { ShieldAlert } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { formatKst } from "@/lib/types";
import { Modal } from "@/components/Modal";

// 개인정보 유출 안내 (2026-12-07 요청자 지시, backend/app/breach_notice_api.py).
// 게시 중인 안내가 있으면 로그인 화면(카드)과 로그인 뒤 모든 화면 위(띠)에 보인다. 누르면 전체 내용을 팝업으로.
// - 인증 없이 받는 주소라 로그인 화면에서도 읽는다. 받지 못하면 아무것도 그리지 않는다 (로그인을 막지 않는다)
// - 닫아서 숨기는 기능은 두지 않는다 — 게시를 끝낼 때까지 보이는 것이 이 기능의 목적이다
// - 내용은 글자 그대로 그린다 (줄바꿈만 살린다). 유출 항목만 한 건씩 색칠한 칸으로 나눠 보인다 (BreachItemChips)

export type BreachKind = "breach" | "possible";
export const BREACH_FIELDS = ["items", "occurred", "protect", "response", "contact", "rights", "extra"] as const;
export type BreachField = (typeof BREACH_FIELDS)[number];
export type BreachNoticeData = {
  id: number;
  kind: BreachKind;
  title: string;
  published_at: string | null;
  updated_at: string;
  /** 개인별 유출 항목 조회를 받는 안내 — 대상자를 올려 두었다 */
  has_lookup?: boolean;
} & Record<BreachField, string>;

/** 개인별 유출 항목 조회 화면 — 로그인 없이 열린다 (src/proxy.ts). ?notice=<번호> 면 그 안내를 골라 둔다 */
export const BREACH_CHECK_PATH = "/breach-check";
/** 게시 중인 안내 화면 — 로그인 없이 열린다 (src/proxy.ts). 안내 안의 단추로 조회 화면에 간다 */
export const BREACH_NOTICE_PATH = "/breach-notice";

const CACHE_KEY = "wiki:breach-notices";
const CACHE_MS = 60_000;

/**
 * 게시 중인 안내를 읽는다. 로그인하지 않은 주소는 서버가 1분에 몇 번만 받고 넘으면 그 주소를 막는다
 * (breach_notice_api.py PublicReadGuard) — 안내 화면 → 조회 화면 → 뒤로 가기만으로 막히지 않게, 받은 목록을 1분 동안
 * 이 탭(sessionStorage)에서 함께 쓴다. fresh 면 새로 받는다 (관리 화면이 바꾼 직후 — 로그인한 요청이라 세지 않는다)
 */
export async function loadPublishedNotices(fresh = false): Promise<BreachNoticeData[]> {
  if (!fresh) {
    try {
      const hit = JSON.parse(sessionStorage.getItem(CACHE_KEY) ?? "null") as { at: number; notices: BreachNoticeData[] } | null;
      if (hit && Date.now() - hit.at < CACHE_MS) return hit.notices;
    } catch {
      // 저장소를 못 쓰면 매번 받는다
    }
  }
  const r = await api<{ notices: BreachNoticeData[] }>("/api/breach-notices", { redirectOnAuth: false, fresh });
  try {
    sessionStorage.setItem(CACHE_KEY, JSON.stringify({ at: Date.now(), notices: r.notices }));
  } catch {
    // 저장소를 못 써도 화면은 그린다
  }
  return r.notices;
}

/** 관리 화면이 게시 · 고치기 · 끝내기를 한 뒤 알린다 — 위 띠가 다시 읽는다 */
export const BREACH_NOTICES_EVENT = "wiki:breach-notices";

// ---------- 유출 항목을 한 건씩 색칠해 보이기 (2026-12-07 요청자 지시 — 고객이 무엇이 새었는지 한눈에 알게) ----------

const ITEM_SEPARATORS = new Set([",", "，", "、", "·", ";", "\n"]); // 쉼표 · 전각 쉼표 · 、 · 가운뎃점 · 세미콜론 · 줄바꿈
const CHIP_MAX = 30; // 한 건이 이보다 길면 문장으로 본다 — 색칠하지 않고 글 그대로 둔다

type ItemPart = { label: string; note: string };

/**
 * '이름, 이메일 (비밀번호는 아님), 소속' → [{이름}, {이메일, note: 비밀번호는 아님}, {소속}].
 * 괄호 안의 쉼표 · 가운뎃점으로는 나누지 않는다. 한 건이라도 CHIP_MAX 를 넘으면 null (글 그대로 보인다)
 */
export function splitBreachItems(text: string): ItemPart[] | null {
  const tokens: string[] = [];
  let depth = 0;
  let cur = "";
  for (const ch of text) {
    if ("([{（".includes(ch)) depth++;
    else if (")]}）".includes(ch)) depth = Math.max(0, depth - 1);
    if (depth === 0 && ITEM_SEPARATORS.has(ch)) {
      tokens.push(cur);
      cur = "";
    } else cur += ch;
  }
  tokens.push(cur);
  const parts: ItemPart[] = [];
  for (const raw of tokens) {
    const token = raw.trim();
    if (!token) continue;
    const m = /^([^]*?)\s*[(（]([^]*)[)）]\s*$/.exec(token); // 끝의 괄호는 덧붙임 말로 ([^] — 줄바꿈까지)
    const label = (m ? m[1] : token).trim();
    const note = m ? m[2].trim() : "";
    if (!label || label.length > CHIP_MAX) return null;
    parts.push({ label, note });
  }
  return parts.length ? parts : null;
}

/** 유출 항목 — 한 건마다 색칠한 칸으로. 나눌 수 없는 글이면 글 그대로 */
export function BreachItemChips({ text, size = "md" }: { text: string; size?: "md" | "lg" }) {
  const parts = splitBreachItems(text);
  if (!parts) return <span className="whitespace-pre-wrap break-words">{text}</span>;
  const chip = size === "lg" ? "px-3 py-1.5 text-base" : "px-2.5 py-1 text-sm";
  const withNotes = parts.filter((p) => p.note);
  return (
    <div>
      <ul className="flex flex-wrap gap-2">
        {parts.map((p, i) => (
          <li key={i} className={`inline-flex items-center rounded-md bg-red-100 font-semibold text-red-900 ring-1 ring-inset ring-red-200 ${chip}`}>
            {p.label}
            {p.note && <sup className="ml-0.5 text-[10px] font-bold text-red-700">{withNotes.indexOf(p) + 1}</sup>}
          </li>
        ))}
      </ul>
      {/* 괄호 속 덧붙임 말은 칸 밖에 번호를 달아 적는다 — 칸이 길어지지 않게 */}
      {withNotes.length > 0 && (
        <ol className="mt-2 space-y-0.5 text-xs leading-relaxed text-slate-600">
          {withNotes.map((p, i) => (
            <li key={i}>
              <sup className="mr-1 font-bold text-red-700">{i + 1}</sup>
              {p.label} — {p.note}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

/**
 * 개인별 유출 항목 조회로 보내는가 — 유출이 확인된 안내(kind=breach)이고 대상자를 올려 두었을 때만 (2026-12-07 요청자 지시).
 * 유출 '가능성' 안내는 아직 확정이 아니라 보내지 않는다
 */
export function offersLookup(n: BreachNoticeData): boolean {
  return n.kind === "breach" && !!n.has_lookup;
}

/**
 * 개인별 유출 항목 조회 화면으로 가는 단추. newTab — 로그인 뒤 화면의 팝업에서는 새 탭 (쓰던 글을 잃지 않게),
 * 공개 안내 화면에서는 같은 탭 (안내 → 조회로 넘어가는 한 흐름)
 */
export function BreachLookupLink({ noticeId, newTab = true, className = "" }: { noticeId?: number; newTab?: boolean; className?: string }) {
  const t = useTranslations("shell.breachNotice");
  const href = noticeId === undefined ? BREACH_CHECK_PATH : `${BREACH_CHECK_PATH}?notice=${noticeId}`;
  return (
    <a href={href} {...(newTab ? { target: "_blank", rel: "noopener" } : {})} className={`inline-flex items-center gap-1 rounded bg-red-700 px-3 py-1.5 text-sm font-semibold text-white hover:bg-red-800 ${className}`}>
      {t("lookupCta")}
      <span aria-hidden>→</span>
    </a>
  );
}

/**
 * 안내 하나의 본문 — 팝업과 관리 화면의 '게시되는 모습' 이 함께 쓴다.
 * lookupLink: 유출 항목 칸 아래에 조회 화면으로 가는 단추 (offersLookup 일 때만) — 새 탭 · 같은 탭 · 두지 않음
 */
export function BreachNoticeBody({ notice, lookupLink = "newTab" }: { notice: BreachNoticeData; lookupLink?: "newTab" | "sameTab" | false }) {
  const t = useTranslations("shell.breachNotice");
  const edited = notice.published_at && notice.updated_at !== notice.published_at;
  return (
    <article>
      <h3 className="break-words text-base font-bold text-slate-900">
        <span className="mr-2 inline-block rounded bg-red-100 px-1.5 py-0.5 align-middle text-xs font-semibold text-red-800">{t(`kind.${notice.kind}`)}</span>
        {notice.title}
      </h3>
      {notice.published_at && (
        <p className="mt-1 text-xs tabular-nums text-slate-500">
          {t("publishedAt", { at: formatKst(notice.published_at) })}
          {edited && <> · {t("updatedAt", { at: formatKst(notice.updated_at) })}</>}
        </p>
      )}
      <dl className="mt-4 space-y-6">
        {BREACH_FIELDS.filter((f) => notice[f]).map((f) => (
          <div key={f}>
            <dt className="text-sm font-semibold text-slate-800">{t(`field.${notice.kind}.${f}`)}</dt>
            {f === "items" ? (
              <dd className="mt-2 text-sm leading-relaxed text-slate-700">
                <BreachItemChips text={notice[f]} />
                {lookupLink && offersLookup(notice) && (
                  <div className="mt-3 rounded border border-red-200 bg-red-50 px-3 py-2.5">
                    <p className="text-sm text-red-900">{t("lookupIntro")}</p>
                    <BreachLookupLink noticeId={notice.id} newTab={lookupLink === "newTab"} className="mt-2" />
                  </div>
                )}
              </dd>
            ) : (
              <dd className="mt-1.5 whitespace-pre-wrap break-words text-sm leading-relaxed text-slate-700">{notice[f]}</dd>
            )}
          </div>
        ))}
      </dl>
      {notice.kind === "possible" && <p className="mt-3 rounded bg-slate-50 px-3 py-2 text-sm text-slate-700">{t("followUp")}</p>}
    </article>
  );
}

export function BreachNoticeBanner({ variant }: { variant: "login" | "shell" }) {
  const t = useTranslations("shell.breachNotice");
  const [notices, setNotices] = useState<BreachNoticeData[]>([]);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    let alive = true;
    // 로그인하지 않은 주소는 서버가 1분에 몇 번만 받는다 (넘으면 그 주소를 막는다 — breach_notice_api.py PublicReadGuard).
    // 화면을 열 때 한 번만 읽는다: fresh 를 주지 않아 같은 때의 요청(개발 모드의 두 번 실행 포함)은 하나로 합쳐진다
    const load = (fresh: boolean) =>
      loadPublishedNotices(fresh)
        .then((n) => alive && setNotices(n))
        .catch(() => {});
    load(false);
    const reload = () => load(true); // 관리 화면이 바꾼 직후 — 로그인한 요청이라 세지 않는다
    window.addEventListener(BREACH_NOTICES_EVENT, reload);
    return () => {
      alive = false;
      window.removeEventListener(BREACH_NOTICES_EVENT, reload);
    };
  }, []);

  if (notices.length === 0) return null;
  const first = notices[0];
  const summary = (
    <>
      <ShieldAlert size={18} strokeWidth={2.25} aria-hidden className="shrink-0 text-red-700" />
      <span className="shrink-0 font-bold text-red-900">{t("label")}</span>
      <span className="min-w-0 flex-1 truncate text-red-900">
        {first.title}
        {notices.length > 1 && <span className="ml-1 text-red-700">{t("more", { count: notices.length - 1 })}</span>}
      </span>
    </>
  );
  const button = (
    <>
      {/* 개인별 조회를 받는 안내가 있으면 조회 화면으로 가는 길을 함께 둔다. 로그인 뒤 화면은 새 탭 (쓰던 글을 잃지 않게) */}
      {notices.some(offersLookup) && (
        <a
          href={BREACH_CHECK_PATH}
          {...(variant === "shell" ? { target: "_blank", rel: "noopener" } : {})}
          className="shrink-0 rounded bg-red-700 px-3 py-1 text-sm font-semibold text-white hover:bg-red-800"
        >
          {t("lookupLink")}
        </a>
      )}
      {/* 로그인 화면은 공개 안내 화면으로 (안내 → 조회 한 흐름). 로그인 뒤 화면은 팝업 */}
      {variant === "login" ? (
        <a href={BREACH_NOTICE_PATH} className="shrink-0 rounded border border-red-300 bg-white px-3 py-1 text-sm font-semibold text-red-800 hover:bg-red-100">
          {t("open")}
        </a>
      ) : (
        <button type="button" onClick={() => setOpen(true)} className="shrink-0 rounded border border-red-300 bg-white px-3 py-1 text-sm font-semibold text-red-800 hover:bg-red-100">
          {t("open")}
        </button>
      )}
    </>
  );
  return (
    <>
      {variant === "shell" ? (
        <div role="region" aria-label={t("label")} className="flex shrink-0 items-center gap-2 border-b border-red-200 bg-red-50 px-4 py-1.5 text-sm">
          {summary}
          {button}
        </div>
      ) : (
        <div role="region" aria-label={t("label")} className="w-full max-w-sm rounded-lg border border-red-200 bg-red-50 p-4 text-sm">
          <div className="flex items-center gap-2">{summary}</div>
          <div className="mt-3 flex justify-end gap-2">{button}</div>
        </div>
      )}
      {open && (
        <Modal title={t("modalTitle")} onClose={() => setOpen(false)} size="lg">
          <div className="divide-y divide-slate-200">
            {notices.map((n) => (
              <div key={n.id} className="py-4 first:pt-1 last:pb-0">
                <BreachNoticeBody notice={n} />
              </div>
            ))}
          </div>
        </Modal>
      )}
    </>
  );
}
