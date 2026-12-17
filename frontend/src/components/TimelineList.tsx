"use client";

import { useTranslations } from "next-intl";
import { FileText } from "lucide-react";
import { STATUS_STYLE, spanDays, type TimelineItem } from "@/components/TimelineChart";
import { fileUrl } from "@/components/TimelineFiles";

// 타임라인 아래의 일정 목록 (2026-12-02 요청자 지시) — 차트와 같은 순서(시작일 순). 작업 이름을 누르면 차트 막대와 같은 팝업
export function TimelineList({ base, items, name, onOpen }: { base: string; items: TimelineItem[]; name: string; onOpen: (it: TimelineItem) => void }) {
  const t = useTranslations("pages.timeline");
  // 머리글은 줄바꿈하지 않는다 — 칸이 좁으면 '문서' 가 '문 / 서' 두 줄로 나왔다 (2026-12-17)
  const th = "whitespace-nowrap px-3 py-2 text-left text-xs font-semibold text-slate-600";
  return (
    <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
      <table className="w-full min-w-[760px] text-sm">
        <caption className="sr-only">{t("list.caption", { name, count: items.length })}</caption>
        <thead className="border-b border-slate-200 bg-slate-50">
          <tr>
            <th scope="col" className={th}>{t("list.colTitle")}</th>
            <th scope="col" className={th}>{t("list.colStatus")}</th>
            <th scope="col" className={th}>{t("list.colStart")}</th>
            <th scope="col" className={th}>{t("list.colEnd")}</th>
            <th scope="col" className={`${th} text-right`}>{t("list.colDays")}</th>
            <th scope="col" className={th}>{t("list.colBody")}</th>
            {/* 문서 칸은 파일 이름(최대 14rem)이 들어갈 자리를 둔다 — 내용 칸이 길면 이 칸이 밀려 좁아졌다 */}
            <th scope="col" className={`${th} min-w-[10rem]`}>{t("list.colFiles")}</th>
          </tr>
        </thead>
        <tbody>
          {items.map((it) => {
            const s = STATUS_STYLE[it.status];
            const Icon = s.icon;
            return (
              <tr key={it.id} className="border-b border-slate-100 align-top last:border-b-0">
                <td className="px-3 py-2.5">
                  <button type="button" onClick={() => onOpen(it)} aria-label={t("list.open", { title: it.title })} className="text-left font-medium text-slate-900 hover:text-blue-700 hover:underline">
                    {it.title}
                  </button>
                </td>
                <td className="whitespace-nowrap px-3 py-2.5">
                  <span className={`flex items-center gap-1.5 ${s.text}`}>
                    <span className="h-2.5 w-2.5 rounded-sm" style={{ background: s.bar }} aria-hidden />
                    <Icon size={14} strokeWidth={2.25} aria-hidden />
                    {t(`status.${it.status}`)}
                  </span>
                </td>
                <td className="whitespace-nowrap px-3 py-2.5 tabular-nums text-slate-700">{it.start_date}</td>
                <td className="whitespace-nowrap px-3 py-2.5 tabular-nums text-slate-700">{it.end_date}</td>
                <td className="whitespace-nowrap px-3 py-2.5 text-right tabular-nums text-slate-700">{t("days", { n: spanDays(it) })}</td>
                <td className="max-w-md px-3 py-2.5 text-slate-700">
                  <p className="line-clamp-3 whitespace-pre-line">{it.body}</p>
                </td>
                <td className="px-3 py-2.5">
                  <ul className="space-y-0.5">
                    {it.files.map((f) => (
                      <li key={f.id} className="flex max-w-[14rem] items-center gap-1">
                        <FileText size={13} aria-hidden className="shrink-0 text-slate-400" />
                        <a href={fileUrl(base, it.id, f.id)} download={f.name} title={f.name} className="truncate text-xs text-blue-700 hover:underline">
                          {f.name}
                        </a>
                      </li>
                    ))}
                  </ul>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
