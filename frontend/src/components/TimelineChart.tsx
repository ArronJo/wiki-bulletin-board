"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { CircleCheckBig, CircleDashed, CirclePause, CirclePlay, TriangleAlert, type LucideIcon } from "lucide-react";
import { ReorderArea, ReorderRow } from "@/components/TimelineReorder";

// 스페이스 타임라인의 WBS 차트 (2026-12-02 요청자 지시) — 차트 패키지 없이 HTML 로 그린다.
// - 줄 하나 = 일정 하나. 왼쪽에 작업 이름, 오른쪽에 기간 막대. 막대 뒤에 기간 글자(시작 ~ 끝 · 며칠)
// - 막대 색 = 상태 (색만으로 알리지 않는다 — 왼쪽에 상태 아이콘 · 이름이 함께 있다)
// - 세로 빨간 선 = 오늘 (서버가 한국 날짜로 준다)
// - 폭은 놓인 칸의 실제 폭을 재서 날짜 눈금을 정한다 (좁으면 월만, 넓으면 주 · 일)

export type TimelineStatus = "planned" | "in_progress" | "done" | "delayed" | "on_hold";
export type TimelineItem = {
  id: number;
  title: string;
  body: string;
  start_date: string;
  end_date: string;
  status: TimelineStatus;
  author: string | null;
  updated_at: string;
  can_edit: boolean;
  files: TimelineFile[];
};
export type TimelineFile = { id: number; name: string; size: number; uploaded_at: string; uploader: string };

/** 상태별 막대 색 · 아이콘 — 상태 색은 이 다섯 가지에만 쓴다 */
export const STATUS_STYLE: Record<TimelineStatus, { bar: string; text: string; icon: LucideIcon }> = {
  planned: { bar: "#94a3b8", text: "text-slate-600", icon: CircleDashed },
  in_progress: { bar: "#1d4ed8", text: "text-blue-700", icon: CirclePlay },
  done: { bar: "#15803d", text: "text-green-700", icon: CircleCheckBig },
  delayed: { bar: "#b91c1c", text: "text-red-700", icon: TriangleAlert },
  on_hold: { bar: "#d97706", text: "text-amber-700", icon: CirclePause },
};

const DAY = 86_400_000;
const LEFT = 240; // 작업 이름 칸 폭 (px)
const HANDLE_W = 32; // 순서 손잡이 자리 (pl-1 + 28px 버튼) — 이름 칸에서 뺀다. 막대 위치가 손잡이 유무로 밀리지 않게
const TAIL = 150; // 막대 뒤 기간 글자를 둘 자리 (px)
const ROW_H = 36;
const HEAD_H = 44;

/** 'YYYY-MM-DD' → UTC 자정 기준 날짜 번호 (시간대와 상관없이 하루 = 1) */
export function dayNo(iso: string): number {
  const [y, m, d] = iso.split("-").map(Number);
  return Math.round(Date.UTC(y, m - 1, d) / DAY);
}
export function spanDays(it: { start_date: string; end_date: string }): number {
  return dayNo(it.end_date) - dayNo(it.start_date) + 1;
}
export function shortDate(iso: string, withYear: boolean): string {
  const [y, m, d] = iso.split("-");
  return withYear ? `${y}.${Number(m)}.${Number(d)}` : `${Number(m)}/${Number(d)}`;
}

// onMove 가 있으면(편집 모드 · 일정을 넣을 수 있는 사람) 줄 왼쪽 손잡이로 순서를 바꾼다 — 일정 목록과 같다 (2026-12-21 요청자 지시)
export function TimelineChart({ items, today, name, onOpen, onMove }: {
  items: TimelineItem[]; today: string; name: string; onOpen: (it: TimelineItem) => void; onMove?: (ids: number[]) => void;
}) {
  const t = useTranslations("pages.timeline");
  const wrap = useRef<HTMLDivElement>(null);
  const [W, setW] = useState(900);
  const [hover, setHover] = useState<number | null>(null);

  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(480, Math.floor(e.contentRect.width) - 2)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const todayNo = dayNo(today);
  // 보이는 범위 — 일정 전체 + 오늘. 앞뒤로 조금 띄우고, 최소 4주
  const [from, to] = useMemo(() => {
    let a = todayNo, b = todayNo;
    for (const it of items) {
      a = Math.min(a, dayNo(it.start_date));
      b = Math.max(b, dayNo(it.end_date));
    }
    a -= 3;
    b += 3;
    if (b - a < 28) b = a + 28;
    return [a, b];
  }, [items, todayNo]);

  const plotW = W - LEFT - TAIL;
  const dayW = plotW / (to - from + 1);
  const x = (n: number) => (n - from) * dayW;
  const multiYear = new Date(from * DAY).getUTCFullYear() !== new Date(to * DAY).getUTCFullYear();

  // 눈금 — 월 시작은 늘 · 주(월요일)는 하루가 4px 이상일 때 · 날마다는 18px 이상일 때
  const ticks = useMemo(() => {
    const out: { n: number; label: string; major: boolean }[] = [];
    for (let n = from; n <= to; n++) {
      const d = new Date(n * DAY);
      const first = d.getUTCDate() === 1;
      if (first) out.push({ n, label: `${d.getUTCFullYear()}.${d.getUTCMonth() + 1}`, major: true });
      else if (dayW >= 18) out.push({ n, label: String(d.getUTCDate()), major: false });
      else if (dayW >= 4 && d.getUTCDay() === 1) out.push({ n, label: `${d.getUTCMonth() + 1}/${d.getUTCDate()}`, major: false });
    }
    return out;
  }, [from, to, dayW]);

  const tip = hover !== null ? items.find((i) => i.id === hover) : undefined;
  const tipRow = tip ? items.indexOf(tip) : 0;
  const tipAbove = tip !== undefined && items.length > 3 && tipRow >= items.length - 2; // 아래쪽 줄이면 위에 띄운다 (틀 밖으로 잘리지 않게)

  const chart = (
    // 바깥 틀은 잘라 내지 않는다 — 툴팁이 차트 밖으로 나가도 보이게. 가로 스크롤은 안쪽 틀만
    <div ref={wrap} className="relative w-full" role="group" aria-label={t("chartLabel", { name, count: items.length })}>
      <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
      {/* 머리 — 왼쪽 '작업', 오른쪽 날짜 눈금 · 오늘 */}
      <div className="relative flex border-b border-slate-200 bg-slate-50" style={{ height: HEAD_H }}>
        <div className="flex shrink-0 items-end border-r border-slate-200 px-3 pb-1.5 text-xs font-semibold text-slate-600" style={{ width: LEFT }}>
          {t("colTitle")}
        </div>
        <div className="relative" style={{ width: plotW + TAIL }}>
          {ticks.filter((k) => k.major || Math.abs(x(k.n) - x(todayNo)) > 30).map((k) => ( // '오늘' 표시와 겹치는 작은 눈금 글자는 뺀다
            <span
              key={k.n}
              className={`absolute whitespace-nowrap text-[11px] tabular-nums ${k.major ? "top-1 font-semibold text-slate-700" : "bottom-1.5 text-slate-500"}`}
              style={{ left: x(k.n) + 3 }}
            >
              {k.label}
            </span>
          ))}
          <span className="absolute -translate-x-1/2 whitespace-nowrap rounded bg-red-600 px-1.5 py-px text-[10px] font-semibold text-white" style={{ left: x(todayNo) + dayW / 2, top: HEAD_H - 18 }}>
            {t("todayShort")}
          </span>
        </div>
      </div>

      {/* 몸통 — 눈금선 · 오늘 선은 줄 뒤에 깐다 */}
      <div className="relative">
        <div className="pointer-events-none absolute inset-y-0" style={{ left: LEFT, width: plotW + TAIL }} aria-hidden>
          {ticks.map((k) => (
            <span key={k.n} className={`absolute inset-y-0 w-px ${k.major ? "bg-slate-200" : "bg-slate-100"}`} style={{ left: x(k.n) }} />
          ))}
          <span className="absolute inset-y-0 w-0.5 bg-red-500/80" style={{ left: x(todayNo) + dayW / 2 - 1 }} />
        </div>
        {items.map((it) => {
          const s = STATUS_STYLE[it.status];
          const Icon = s.icon;
          const left = x(dayNo(it.start_date));
          const width = Math.max(4, spanDays(it) * dayW - 2); // 이웃 날과 2px 띄운다
          const days = t("days", { n: spanDays(it) });
          const range = t("range", { start: shortDate(it.start_date, multiYear), end: shortDate(it.end_date, multiYear) });
          const statusName = t(`status.${it.status}`);
          return (
            <ReorderRow key={it.id} id={it.id} movable={!!onMove} label={t("list.move", { title: it.title })}
              className={`flex w-full items-center border-b border-slate-100 ${hover === it.id ? "bg-slate-50" : ""}`} style={{ height: ROW_H }}>
            {(handle) => (<>
            {handle && <span className="flex h-full items-center pl-1">{handle}</span>}
            <button
              type="button"
              onClick={() => onOpen(it)}
              onMouseEnter={() => setHover(it.id)}
              onMouseLeave={() => setHover(null)}
              onFocus={() => setHover(it.id)}
              onBlur={() => setHover(null)}
              aria-label={t("rowLabel", { title: it.title, status: statusName, start: it.start_date, end: it.end_date, days })}
              className="relative flex h-full min-w-0 flex-1 items-center text-left outline-none focus-visible:bg-blue-50"
            >
              <span className="flex h-full shrink-0 items-center gap-2 border-r border-slate-200 px-3" style={{ width: handle ? LEFT - HANDLE_W : LEFT }}>
                <Icon size={15} strokeWidth={2.25} aria-hidden className={`shrink-0 ${s.text}`} />
                <span className="min-w-0 flex-1 truncate text-sm text-slate-800" title={it.title}>{it.title}</span>
                <span className={`shrink-0 text-[11px] font-medium ${s.text}`}>{statusName}</span>
              </span>
              <span className="relative h-full" style={{ width: plotW + TAIL }} aria-hidden>
                <span className="absolute top-1/2 h-3.5 -translate-y-1/2 rounded" style={{ left: left + 1, width, background: s.bar }} />
                <span className="absolute top-1/2 -translate-y-1/2 whitespace-nowrap rounded bg-white/85 px-1 text-xs tabular-nums text-slate-600" style={{ left: left + width + 5 }}>
                  {range} · {days}
                </span>
              </span>
            </button>
            </>)}
            </ReorderRow>
          );
        })}
      </div>

      </div>
      {tip && (
        <div
          role="tooltip"
          className="pointer-events-none absolute z-10 w-max max-w-xs rounded-md bg-slate-900 px-3 py-2 text-white shadow-lg"
          style={{
            left: Math.min(LEFT + x(dayNo(tip.start_date)), W - 300),
            top: tipAbove ? HEAD_H + tipRow * ROW_H - 4 : HEAD_H + (tipRow + 1) * ROW_H + 4,
            transform: tipAbove ? "translateY(-100%)" : undefined,
          }}
        >
          <p className="text-sm font-semibold">{tip.title}</p>
          <p className="text-xs text-slate-300">
            {t(`status.${tip.status}`)} · {tip.start_date} ~ {tip.end_date} · {t("days", { n: spanDays(tip) })}
          </p>
          {tip.body && <p className="mt-1 line-clamp-4 whitespace-pre-line text-xs text-slate-100">{tip.body}</p>}
        </div>
      )}
    </div>
  );
  // 늘 감싼다 — 편집 · 보기를 오갈 때 바깥 틀이 새로 만들어지지 않게 (차트는 틀 폭을 재는 감시기가 옛 틀에 붙어 폭이 480px 로 떨어졌다)
  return <ReorderArea ids={items.map((i) => i.id)} onMove={onMove}>{chart}</ReorderArea>;
}
