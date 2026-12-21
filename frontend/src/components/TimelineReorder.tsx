"use client";

import { createContext, useContext, useState, type ReactNode } from "react";
import { DndContext, PointerSensor, useDraggable, useDroppable, useSensor, useSensors, type DragEndEvent, type DragMoveEvent } from "@dnd-kit/core";
import { GripVertical } from "lucide-react";

// 타임라인 일정 순서 바꾸기 (2026-12-21 요청자 지시) — 일정 목록 · 차트(WBS)가 함께 쓴다.
// 손잡이를 끌어 다른 줄의 위 · 아래에 놓거나, 손잡이에 초점을 두고 위 · 아래 화살표 키로 한 칸씩 옮긴다

// 옮긴 결과 — id 를 target 앞(before) 또는 뒤에 넣은 순서
export function moved(ids: number[], id: number, target: number, before: boolean): number[] {
  const rest = ids.filter((x) => x !== id);
  const at = rest.indexOf(target) + (before ? 0 : 1);
  return [...rest.slice(0, at), id, ...rest.slice(at)];
}

type Drop = { id: number; before: boolean } | null;
const Area = createContext<{ drop: Drop; step: (id: number, by: -1 | 1) => void }>({ drop: null, step: () => {} });

export function ReorderArea({ ids, onMove, children }: { ids: number[]; onMove?: (ids: number[]) => void; children: ReactNode }) {
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }));
  const [drop, setDrop] = useState<Drop>(null); // 놓일 자리 표시
  const zoneOf = (e: DragMoveEvent | DragEndEvent): Drop => {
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
  return (
    <DndContext sensors={sensors} onDragMove={(e) => setDrop(zoneOf(e))} onDragCancel={() => setDrop(null)} onDragEnd={onDragEnd}>
      <Area.Provider value={{ drop, step }}>{children}</Area.Provider>
    </DndContext>
  );
}

// 놓일 자리 선 — 줄 위 또는 아래에 파란 선
function useDropMark(id: number): string {
  const { drop } = useContext(Area);
  if (drop?.id !== id) return "";
  return drop.before ? "shadow-[inset_0_2px_0_#2563eb]" : "shadow-[inset_0_-2px_0_#2563eb]";
}

// 한 줄 — 줄 전체가 놓일 자리, 손잡이(handle)가 끄는 곳. movable 이 아니면 손잡이 없이 그린다
export function ReorderRow({ id, movable, as: Tag = "div", className, style, label, children }: {
  id: number; movable: boolean; as?: "div" | "tr"; className: string; style?: React.CSSProperties; label: string;
  children: (handle: ReactNode) => ReactNode;
}) {
  const { step } = useContext(Area);
  const drag = useDraggable({ id, disabled: !movable });
  const dropArea = useDroppable({ id, disabled: !movable });
  const mark = useDropMark(id);
  const handle = movable ? (
    <button type="button" ref={(el) => drag.setNodeRef(el)} {...drag.attributes} {...drag.listeners} aria-label={label}
      onKeyDown={(e) => {
        if (e.key === "ArrowUp" || e.key === "ArrowDown") {
          e.preventDefault();
          step(id, e.key === "ArrowUp" ? -1 : 1);
        }
      }}
      className="flex h-7 w-7 shrink-0 cursor-grab touch-none items-center justify-center rounded text-slate-400 hover:bg-slate-100 hover:text-slate-700 active:cursor-grabbing">
      <GripVertical size={16} aria-hidden />
    </button>
  ) : null;
  return (
    <Tag ref={(el: HTMLElement | null) => dropArea.setNodeRef(el)} style={style}
      className={`${className} ${mark} ${drag.isDragging ? "opacity-40" : ""}`}>
      {children(handle)}
    </Tag>
  );
}
