"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Modal } from "@/components/Modal";

// 세로 막대 차트 하나 (계열 하나) — 차트 패키지 없이 SVG 로 그린다. 받은 숫자가 바뀌면 다시 그린다.
// 표시 규칙: 막대 ≤ 24px · 위쪽 끝만 4px 둥글게 · 눈금선은 1px 옅은 실선 · 숫자는 가장 큰 막대 하나에만 ·
// 막대에 마우스를 올리면(또는 Tab 으로 가면) 설명(툴팁), 표로 보기는 팝업으로 (화면이 길어지지 않게) (dataviz 지침). 색은 위키 기본 파랑 #1d4ed8 (대비 · 색각 검사 통과)
// 폭은 차트가 놓인 칸의 실제 폭을 재서 그린다 — 그림을 줄이지 않으므로 좁은 칸(두 차트 나란히)에서도 글자 크기가 그대로다
export type ColumnDatum = { key: string; label: string; value: number; tipTitle: string; tipValue: string };

const H = 240; // 그림 높이 (px)
const PAD = { top: 20, right: 8, bottom: 26, left: 32 };
const BAR = "#1d4ed8";
const BAR_HOVER = "#1e3a8a";
const LABEL_GAP = 34; // 가로축 이름표 하나가 차지할 최소 폭 (px) — 좁으면 건너뛰며 적는다
const TIP_HALF = 80; // 툴팁 폭의 절반 (가장자리에서 잘리지 않게 맞출 때)

function niceMax(v: number): number {
  if (v <= 4) return 4;
  const step = Math.pow(10, Math.floor(Math.log10(v)));
  for (const m of [1, 2, 2.5, 5, 10]) if (m * step >= v) return m * step;
  return 10 * step;
}

export function ColumnChart({ data, labelEvery = 1, selectedKey, onSelect, unit, title, tableHead, tableToggle, locale }: {
  data: ColumnDatum[];
  labelEvery?: number; // 가로축 이름표를 최소 몇 개마다 하나씩 (좁으면 더 건너뛴다)
  selectedKey?: string; // 고른 막대 (배경을 칠한다)
  onSelect?: (key: string) => void; // 막대를 누르면
  unit: string;
  title: string; // 차트 이름 — 표 팝업 제목 · 스크린리더 이름
  tableHead: [string, string];
  tableToggle: string;
  locale: string;
}) {
  const wrap = useRef<HTMLDivElement>(null);
  const [W, setW] = useState(480);
  const [hover, setHover] = useState<number | null>(null);
  const [tableOpen, setTableOpen] = useState(false);

  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(240, Math.floor(e.contentRect.width))));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const max = useMemo(() => niceMax(Math.max(0, ...data.map((d) => d.value))), [data]);
  const ticks = [0, max / 4, max / 2, (max * 3) / 4, max].filter((v) => Number.isInteger(v));
  const plotW = W - PAD.left - PAD.right;
  const plotH = H - PAD.top - PAD.bottom;
  const band = plotW / Math.max(1, data.length);
  const barW = Math.min(24, Math.max(3, band - 2)); // 이웃 막대와 2px 이상 띄운다
  const every = Math.max(labelEvery, Math.ceil(LABEL_GAP / band));
  const y = (v: number) => PAD.top + plotH - (v / max) * plotH;
  const cxOf = (i: number) => PAD.left + band * i + band / 2;
  const peak = data.reduce((best, d, i) => (d.value > (data[best]?.value ?? -1) ? i : best), 0);
  const nf = (n: number) => n.toLocaleString(locale);

  const tip = hover !== null ? data[hover] : null;
  const tipLeft = hover !== null ? Math.min(Math.max(cxOf(hover), TIP_HALF), W - TIP_HALF) : 0;
  const tipTop = tip ? y(tip.value) : 0;
  const below = tipTop < 64; // 막대가 높아 위에 둘 자리가 없으면 막대 위쪽 안에 내려 둔다

  return (
    <div className="mt-3">
      <div ref={wrap} className="relative w-full">
        <svg width={W} height={H} className="block" role="img" aria-label={title} onMouseLeave={() => setHover(null)}>
          {ticks.map((v) => (
            <g key={v}>
              <line x1={PAD.left} x2={W - PAD.right} y1={y(v)} y2={y(v)} stroke="#e2e8f0" strokeWidth={1} />
              <text x={PAD.left - 6} y={y(v)} textAnchor="end" dominantBaseline="middle" fontSize={11} fill="#64748b">
                {nf(v)}
              </text>
            </g>
          ))}
          {data.map((d, i) => {
            const cx = cxOf(i);
            const top = y(d.value);
            const h = PAD.top + plotH - top;
            const r = Math.min(4, h / 2, barW / 2);
            const x0 = cx - barW / 2;
            const base = PAD.top + plotH;
            return (
              <g key={d.key}>
                {(d.key === selectedKey || hover === i) && (
                  <rect x={cx - band / 2} y={PAD.top} width={band} height={plotH} fill={hover === i ? "#e2e8f0" : "#f1f5f9"} />
                )}
                {d.value > 0 && (
                  <path
                    d={`M${x0},${base} V${top + r} Q${x0},${top} ${x0 + r},${top} H${x0 + barW - r} Q${x0 + barW},${top} ${x0 + barW},${top + r} V${base} Z`}
                    fill={hover === i ? BAR_HOVER : BAR}
                  />
                )}
                {i === peak && d.value > 0 && hover === null && (
                  <text x={cx} y={top - 6} textAnchor="middle" fontSize={11} fill="#334155" fontWeight={600}>
                    {nf(d.value)}
                  </text>
                )}
                {i % every === 0 && (
                  <text x={cx} y={H - 8} textAnchor="middle" fontSize={11} fill="#64748b">
                    {d.label}
                  </text>
                )}
                {/* 마우스 · 누름 · 키보드 영역 — 막대보다 넓게 (칸 전체) */}
                <rect
                  x={cx - band / 2}
                  y={PAD.top}
                  width={band}
                  height={plotH}
                  fill="transparent"
                  tabIndex={0}
                  aria-label={`${d.tipTitle} ${d.tipValue}`}
                  className={`outline-none ${onSelect ? "cursor-pointer" : ""}`}
                  onMouseEnter={() => setHover(i)}
                  onFocus={() => setHover(i)}
                  onBlur={() => setHover(null)}
                  onClick={onSelect ? () => onSelect(d.key) : undefined}
                  onKeyDown={onSelect ? (e) => (e.key === "Enter" || e.key === " ") && onSelect(d.key) : undefined}
                />
              </g>
            );
          })}
          <line x1={PAD.left} x2={W - PAD.right} y1={PAD.top + plotH} y2={PAD.top + plotH} stroke="#cbd5e1" strokeWidth={1} />
        </svg>
        {tip && (
          <div
            role="tooltip"
            className="pointer-events-none absolute z-10 w-max max-w-[160px] -translate-x-1/2 rounded-md bg-slate-900 px-3 py-2 text-white shadow-lg"
            style={{ left: tipLeft, top: below ? tipTop + 8 : tipTop - 8, transform: `translate(-50%, ${below ? "0" : "-100%"})` }}
          >
            <p className="text-xs text-slate-300">{tip.tipTitle}</p>
            <p className="text-sm font-semibold tabular-nums">{tip.tipValue}</p>
          </div>
        )}
      </div>
      <button type="button" onClick={() => setTableOpen(true)} className="mt-2 text-xs text-slate-500 hover:text-slate-700 hover:underline">
        {tableToggle}
      </button>
      {tableOpen && (
        <Modal title={title} onClose={() => setTableOpen(false)}>
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-white">
              <tr className="border-b border-slate-200 text-left text-slate-500">
                <th className="py-1.5 pr-4 font-medium">{tableHead[0]}</th>
                <th className="py-1.5 text-right font-medium">{tableHead[1]}</th>
              </tr>
            </thead>
            <tbody>
              {data.map((d) => (
                <tr key={d.key} className="border-b border-slate-100">
                  <td className="py-1.5 pr-4 text-slate-700">{d.tipTitle}</td>
                  <td className="py-1.5 text-right tabular-nums text-slate-800">
                    {nf(d.value)} {unit}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Modal>
      )}
    </div>
  );
}
