"use client";

import { useState, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { DndContext, PointerSensor, useDraggable, useDroppable, useSensor, useSensors, type DragEndEvent, type DragMoveEvent } from "@dnd-kit/core";
import { FileText, GripVertical } from "lucide-react";
import { STATUS_STYLE, spanDays, type TimelineItem } from "@/components/TimelineChart";
import { fileUrl } from "@/components/TimelineFiles";

// 옮긴 결과 — id 를 target 앞(before) 또는 뒤에 넣은 순서
export function moved(ids: number[], id: number, target: number, before: boolean): number[] {
  const rest = ids.filter((x) => x !== id);
  const at = rest.indexOf(target) + (before ? 0 : 1);
  return [...rest.slice(0, at), id, ...rest.slice(at)];
}

// 타임라인 아래의 일정 목록 (2026-12-02 요청자 지시) — 차트와 같은 순서(서버가 준 순서). 작업 이름을 누르면 차트 막대와 같은 팝업.
// onMove 가 있으면(편집 모드 · 일정을 넣을 수 있는 사람) 맨 왼쪽 손잡이를 끌어 순서를 바꾼다 (2026-12-21 요청자 지시).
// 손잡이에 초점을 두고 위 · 아래 화살표 키로도 한 칸씩 옮긴다 — 마우스를 못 쓰는 사람도 바꿀 수 있게
export function TimelineList({ base, items, name, onOpen, onMove }: {
  base: string; items: TimelineItem[]; name: string; onOpen: (it: TimelineItem) => void; onMove?: (ids: number[]) => void;
}) {
  const t = useTranslations("pages.timeline");
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }));
  const [drop, setDrop] = useState<{ id: number; before: boolean } | null>(null); // 놓일 자리 표시
  const ids = items.map((i) => i.id);
  const zoneOf = (e: DragMoveEvent | DragEndEvent) => {
    const rect = e.active.rect.current.translated;
    if (!e.over || !rect || e.over.id === e.active.id) return null;
    return { id: Number(e.over.id), before: rect.top + rect.height / 2 < e.over.rect.top + e.over.rect.height / 2 };
  };
  function onDragEnd(e: DragEndEvent) {
    const z = zoneOf(e);
    setDrop(null);
    if (!z || !onMove) return;
    const next = moved(ids, Number(e.active.id), z.id, z.before);
    if (next.some((x, n) => x !== ids[n])) onMove(next);
  }
  function step(id: number, by: -1 | 1) {
    const n = ids.indexOf(id) + by;
    if (onMove && n >= 0 && n < ids.length) onMove(moved(ids, id, ids[n], by < 0));
  }
  // 머리글은 줄바꿈하지 않는다 — 칸이 좁으면 '문서' 가 '문 / 서' 두 줄로 나왔다 (2026-12-17)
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
            const mark = drop?.id === it.id ? (drop.before ? "shadow-[inset_0_2px_0_#2563eb]" : "shadow-[inset_0_-2px_0_#2563eb]") : "";
            return (
              <Row key={it.id} id={it.id} movable={!!onMove} className={`border-b border-slate-100 align-top last:border-b-0 ${mark}`}
                label={t("list.move", { title: it.title })} onStep={(by) => step(it.id, by)}>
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
              </Row>
            );
          })}
        </tbody>
      </table>
    </div>
  );
  if (!onMove) return table;
  return (
    <DndContext sensors={sensors} onDragMove={(e) => setDrop(zoneOf(e))} onDragCancel={() => setDrop(null)} onDragEnd={onDragEnd}>
      {table}
    </DndContext>
  );
}

// 한 줄 — 끌 수 있으면 손잡이 칸을 붙이고, 줄 전체가 놓일 자리다
function Row({ id, movable, className, label, onStep, children }: {
  id: number; movable: boolean; className: string; label: string; onStep: (by: -1 | 1) => void; children: ReactNode;
}) {
  const drag = useDraggable({ id, disabled: !movable });
  const dropArea = useDroppable({ id, disabled: !movable });
  return (
    <tr ref={(el) => dropArea.setNodeRef(el)} className={`${className} ${drag.isDragging ? "opacity-40" : ""}`}>
      {movable && (
        <td className="px-2 py-2">
          <button type="button" ref={(el) => drag.setNodeRef(el)} {...drag.attributes} {...drag.listeners} aria-label={label}
            onKeyDown={(e) => {
              if (e.key === "ArrowUp" || e.key === "ArrowDown") {
                e.preventDefault();
                onStep(e.key === "ArrowUp" ? -1 : 1);
              }
            }}
            className="flex h-7 w-7 cursor-grab touch-none items-center justify-center rounded text-slate-400 hover:bg-slate-100 hover:text-slate-700 active:cursor-grabbing">
            <GripVertical size={16} aria-hidden />
          </button>
        </td>
      )}
      {children}
    </tr>
  );
}
