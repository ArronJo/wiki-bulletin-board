"use client";

import { useTranslations } from "next-intl";
import { FileText } from "lucide-react";
import { ReorderArea, ReorderRow } from "@/components/TimelineReorder";
import { STATUS_STYLE, spanDays, type TimelineItem } from "@/components/TimelineChart";
import { fileUrl } from "@/components/TimelineFiles";

// 타임라인 아래의 일정 목록 (2026-12-02 요청자 지시) — 차트와 같은 순서(서버가 준 순서). 작업 이름을 누르면 차트 막대와 같은 팝업.
// onMove 가 있으면(편집 모드 · 일정을 넣을 수 있는 사람) 맨 왼쪽 손잡이를 끌어 순서를 바꾼다 (2026-12-21 요청자 지시).
// 끌기 · 키보드 처리는 TimelineReorder.tsx (차트와 같다)
export function TimelineList({ base, items, name, onOpen, onMove }: {
  base: string; items: TimelineItem[]; name: string; onOpen: (it: TimelineItem) => void; onMove?: (ids: number[]) => void;
}) {
  const t = useTranslations("pages.timeline");
  const th = "whitespace-nowrap px-3 py-2 text-left text-xs font-semibold text-slate-600";
  const table = (
    <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
      <table className="w-full min-w-[760px] text-sm">
        <caption className="sr-only">{t("list.caption", { name, count: items.length })}</caption>
        <thead className="border-b border-slate-200 bg-slate-50">
          <tr>
            {onMove && <th scope="col" className={`${th} w-10`}><span className="sr-only">{t("list.colMove")}</span></th>}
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
              <ReorderRow key={it.id} id={it.id} movable={!!onMove} as="tr" className="border-b border-slate-100 align-top last:border-b-0"
                label={t("list.move", { title: it.title })}>
                {(handle) => (<>
                {handle && <td className="px-2 py-2">{handle}</td>}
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
                </>)}
              </ReorderRow>
            );
          })}
        </tbody>
      </table>
    </div>
  );
  // 늘 감싼다 — 편집 · 보기를 오갈 때 바깥 틀이 새로 만들어지지 않게 (차트는 틀 폭을 재는 감시기가 옛 틀에 붙어 폭이 480px 로 떨어졌다)
  return <ReorderArea ids={items.map((i) => i.id)} onMove={onMove}>{table}</ReorderArea>;
}
