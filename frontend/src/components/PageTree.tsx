"use client";

import { useCallback, useMemo, useState } from "react";
import { CreateMenu } from "@/components/CreateMenu";
import { useParams, usePathname } from "next/navigation";
import { Search, X } from "lucide-react";
import { useTranslations } from "next-intl";
import {
  DndContext,
  PointerSensor,
  useDraggable,
  useDroppable,
  useSensor,
  useSensors,
  type DragEndEvent,
  type DragMoveEvent,
} from "@dnd-kit/core";
import { api, ApiError } from "@/lib/api";
import type { TreeNode, TreeRow } from "@/lib/types";
import { useShell } from "@/components/WikiShell";

// 좌측 페이지 트리 (FR-01~07). 끌어놓기: 행의 위 1/4 = 앞, 아래 1/4 = 뒤, 가운데 = 하위로.

type Zone = "before" | "inside" | "after";
type DropTarget = { overId: number; zone: Zone } | null;

const EXPANDED_KEY = "wiki.tree.expanded";

function loadExpanded(): Set<number> {
  if (typeof window === "undefined") return new Set();
  try {
    return new Set(JSON.parse(localStorage.getItem(EXPANDED_KEY) ?? "[]") as number[]);
  } catch {
    return new Set();
  }
}

function saveExpanded(s: Set<number>) {
  try {
    localStorage.setItem(EXPANDED_KEY, JSON.stringify([...s]));
  } catch {}
}

function descendants(rows: TreeRow[], id: number): Set<number> {
  const out = new Set<number>();
  const stack = [id];
  while (stack.length) {
    const cur = stack.pop()!;
    for (const r of rows) {
      if (r.parent_id === cur && !out.has(r.id)) {
        out.add(r.id);
        stack.push(r.id);
      }
    }
  }
  return out;
}

export function PageTree() {
  // 드래그 계산은 지금 프로젝트 안에서만 한다 (최상위 순서가 프로젝트마다 따로다)
  const t = useTranslations("shell");
  const { tree, projectRows: rows, projectId, reloadTree, navigate, openNewPage, openMdImport, readOnlySpace } = useShell();
  const params = useParams<{ id?: string }>();
  const pathname = usePathname();
  const currentId = params.id ? Number(params.id) : null;
  const [expanded, setExpanded] = useState<Set<number>>(loadExpanded);
  const [drop, setDrop] = useState<DropTarget>(null);
  const [error, setError] = useState<string | null>(null);
  // 페이지 이름 찾기 (FR-157) — 스페이스를 옮기면 검색어를 비운다
  const [filter, setFilter] = useState<{ projectId: number | null; text: string }>({ projectId: null, text: "" });
  const filterText = filter.projectId === projectId ? filter.text : "";
  const needle = filterText.replace(/\s+/g, "").toLowerCase();
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }));

  // 보는 페이지가 바뀌면 그 페이지와 상위를 펼친다 (렌더 중 상태 조정 — 이펙트 없이).
  // 트리 · 하위 목록 블록 · 경로 · 검색 어디서 들어와도 하위가 바로 보이게. 화살표로 접은 것은 다음 이동 전까지 그대로 둔다

  const revealKey = `${currentId}:${rows.length}`;
  const [revealed, setRevealed] = useState("");
  if (currentId !== null && revealed !== revealKey) {
    setRevealed(revealKey);
    const byId = new Map(rows.map((r) => [r.id, r]));
    const next = new Set(expanded);
    if (rows.some((r) => r.parent_id === currentId)) next.add(currentId);
    let p = byId.get(currentId)?.parent_id ?? null;
    while (p !== null) {
      next.add(p);
      p = byId.get(p)?.parent_id ?? null;
    }
    if (next.size !== expanded.size) {
      setExpanded(next);
      saveExpanded(next);
    }
  }

  const toggle = useCallback((id: number) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      saveExpanded(next);
      return next;
    });
  }, []);

  // 다른 페이지의 제목을 누르면 닫혀 있던 노드를 연다. 보고 있는 페이지의 제목을 다시 누르면 toggle (FR-02-1)
  const expand = useCallback((id: number) => {
    setExpanded((prev) => {
      if (prev.has(id)) return prev;
      const next = new Set(prev).add(id);
      saveExpanded(next);
      return next;
    });
  }, []);

  const zoneOf = (e: DragMoveEvent | DragEndEvent): DropTarget => {
    const over = e.over;
    const rect = e.active.rect.current.translated;
    if (!over || !rect) return null;
    const overId = Number(over.id);
    if (overId === Number(e.active.id) || descendants(rows, Number(e.active.id)).has(overId)) return null;
    const y = rect.top + rect.height / 2;
    const r = over.rect;
    const rel = (y - r.top) / r.height;
    return { overId, zone: rel < 0.25 ? "before" : rel > 0.75 ? "after" : "inside" };
  };

  async function onDragEnd(e: DragEndEvent) {
    const target = zoneOf(e);
    setDrop(null);
    if (!target) return;
    const activeId = Number(e.active.id);
    const over = rows.find((r) => r.id === target.overId)!;
    let newParent: number | null;
    let newPos: number;
    if (target.zone === "inside") {
      newParent = over.id;
      newPos = rows.filter((r) => r.parent_id === over.id && r.id !== activeId).length;
    } else {
      newParent = over.parent_id;
      const siblings = rows
        .filter((r) => r.parent_id === over.parent_id && r.id !== activeId)
        .sort((a, b) => a.position - b.position || a.id - b.id);
      const idx = siblings.findIndex((s) => s.id === over.id);
      newPos = target.zone === "before" ? idx : idx + 1;
    }
    setError(null);
    try {
      await api(`/api/pages/${activeId}/move`, { method: "POST", body: { new_parent_id: newParent, new_project_id: projectId, new_position: newPos } });
      if (target.zone === "inside") {
        setExpanded((prev) => {
          const next = new Set(prev).add(over.id);
          saveExpanded(next);
          return next;
        });
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("pageTree.moveFailed"));
    }
    await reloadTree();
  }

  const ctx = useMemo(
    () => ({ expanded, toggle, expand, currentId, pathname, drop, navigate, openNewPage, openMdImport, readOnlySpace }),
    [expanded, toggle, expand, currentId, pathname, drop, navigate, openNewPage, openMdImport, readOnlySpace],
  );

  // 트리 순서대로 이름이 맞는 페이지와 그 경로. 띄어쓰기는 본문 검색처럼 무시한다
  const matches = useMemo(() => {
    if (!needle) return [];
    const out: { id: number; title: string; path: string[] }[] = [];
    const walk = (nodes: TreeNode[], path: string[]) => {
      for (const n of nodes) {
        if (n.title.replace(/\s+/g, "").toLowerCase().includes(needle)) out.push({ id: n.id, title: n.title, path });
        walk(n.children, [...path, n.title]);
      }
    };
    walk(tree, []);
    return out;
  }, [tree, needle]);

  if (tree.length === 0) return <p className="px-4 text-sm text-slate-500">{t("pageTree.empty")}</p>;

  return (
    <>
      <div className="sticky top-0 z-10 bg-white px-3 pb-2">
        <div className="relative">
          <Search size={14} strokeWidth={2.25} aria-hidden className="pointer-events-none absolute left-2 top-1/2 -translate-y-1/2 text-slate-400" />
          <input
            type="text"
            value={filterText}
            onChange={(e) => setFilter({ projectId, text: e.target.value })}
            onKeyDown={(e) => {
              if (e.key === "Escape" && filterText) {
                e.preventDefault();
                setFilter({ projectId, text: "" });
              }
            }}
            maxLength={100}
            placeholder={t("pageTree.filterPlaceholder")}
            aria-label={t("pageTree.filterLabel")}
            className="h-8 w-full rounded border border-slate-300 bg-white pl-7 pr-7 text-sm text-slate-800 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
          />
          {filterText && (
            <button
              type="button"
              onClick={() => setFilter({ projectId, text: "" })}
              aria-label={t("pageTree.clearFilter")}
              className="absolute right-1 top-1/2 flex h-6 w-6 -translate-y-1/2 items-center justify-center rounded text-slate-500 hover:bg-slate-100"
            >
              <X size={14} strokeWidth={2.25} aria-hidden />
            </button>
          )}
        </div>
      </div>
      {needle ? (
        matches.length ? (
          <ul aria-label={t("pageTree.matches")} className="px-2">
            {matches.map((m) => (
              <li key={m.id}>
                <a
                  href={`/pages/${m.id}`}
                  title={[...m.path, m.title].join(" › ")}
                  aria-current={m.id === currentId ? "page" : undefined}
                  onClick={(e) => {
                    e.preventDefault();
                    navigate(`/pages/${m.id}`);
                  }}
                  className={`block rounded px-2 py-1 text-sm ${m.id === currentId ? "bg-blue-100 font-semibold text-blue-900" : "text-slate-800 hover:bg-slate-100"}`}
                >
                  <span className="block truncate">{m.title}</span>
                  {m.path.length > 0 && <span className="block truncate text-xs font-normal text-slate-500">{m.path.join(" › ")}</span>}
                </a>
              </li>
            ))}
          </ul>
        ) : (
          <p role="status" className="px-4 py-2 text-sm text-slate-500">{t("pageTree.noMatches")}</p>
        )
      ) : (
        <DndContext sensors={sensors} onDragMove={(e) => setDrop(zoneOf(e))} onDragCancel={() => setDrop(null)} onDragEnd={onDragEnd}>
          {error && <p role="alert" className="mx-3 mb-2 rounded bg-red-50 px-2 py-1 text-xs text-red-800">{error}</p>}
          <ul role="tree" aria-label={t("pageTree.tree")} className="px-2">
            {tree.map((n) => (
              <TreeItem key={n.id} node={n} depth={0} ctx={ctx} />
            ))}
          </ul>
        </DndContext>
      )}
    </>
  );
}

type Ctx = {
  expanded: Set<number>;
  toggle: (id: number) => void;
  expand: (id: number) => void;
  currentId: number | null;
  pathname: string;
  drop: DropTarget;
  navigate: (href: string) => void;
  openNewPage: (p: { id: number; title: string }) => void;
  openMdImport: (p: { id: number; title: string }) => void;
  /** 남의 개인 스페이스 — 하위 만들기 단추를 숨긴다 (FR-145) */
  readOnlySpace: boolean;
};

function TreeItem({ node, depth, ctx }: { node: TreeNode; depth: number; ctx: Ctx }) {
  const t = useTranslations("shell");
  const open = ctx.expanded.has(node.id);
  const hasChildren = node.children.length > 0;
  const active = ctx.currentId === node.id;
  const drag = useDraggable({ id: node.id, disabled: !node.can_move });
  const dropArea = useDroppable({ id: node.id });
  const zone = ctx.drop?.overId === node.id ? ctx.drop.zone : null;

  return (
    <li role="treeitem" aria-expanded={hasChildren ? open : undefined} aria-selected={active}>
      <div
        ref={(el) => {
          drag.setNodeRef(el);
          dropArea.setNodeRef(el);
        }}
        {...drag.attributes}
        {...drag.listeners}
        role="none"
        tabIndex={-1}
        style={{ paddingLeft: depth ? depth * 16 - 4 : 4, opacity: drag.isDragging ? 0.4 : 1 }}
        className={`group relative flex h-8 items-center rounded text-sm ${
          active ? "bg-blue-100 font-semibold text-blue-900" : "text-slate-800 hover:bg-slate-100"
        } ${zone === "inside" ? "ring-2 ring-blue-500" : ""}`}
      >
        {zone === "before" && <span className="pointer-events-none absolute inset-x-1 top-0 h-0.5 bg-blue-600" />}
        {zone === "after" && <span className="pointer-events-none absolute inset-x-1 bottom-0 h-0.5 bg-blue-600" />}
        <button
          type="button"
          onClick={() => ctx.toggle(node.id)}
          aria-label={open ? t("pageTree.collapse") : t("pageTree.expand")}
          className={`flex h-6 w-6 shrink-0 items-center justify-center rounded text-slate-500 hover:bg-slate-300/60 ${hasChildren ? "" : "invisible"}`}
        >
          <span className={`inline-block text-[10px] transition-transform ${open ? "rotate-90" : ""}`}>▶</span>
        </button>
        <a
          href={`/pages/${node.id}`}
          title={node.unsaved ? t("pageTree.unsavedTitle", { title: node.title }) : node.title}
          onClick={(e) => {
            e.preventDefault();
            // 지금 보고 있는 페이지를 다시 누르면 이동하지 않고 하위만 접고 편다 (편집 · 이력 화면에서는 페이지로 돌아간다)
            if (hasChildren && ctx.pathname === `/pages/${node.id}`) {
              ctx.toggle(node.id);
              return;
            }
            if (hasChildren) ctx.expand(node.id);
            ctx.navigate(`/pages/${node.id}`);
          }}
          className={`flex min-w-0 flex-1 items-center gap-1.5 px-1 py-1 ${node.unsaved ? "text-slate-400" : ""}`}
        >
          <span className={`min-w-0 truncate ${node.unsaved ? "italic" : ""}`}>{node.title}</span>
          {/* 한 번도 저장하지 않은 새 페이지 (FR-160-2) */}
          {node.unsaved && (
            <span className="shrink-0 rounded border border-slate-300 px-1 text-[10px] font-medium not-italic leading-4 text-slate-400">{t("pageTree.unsaved")}</span>
          )}
        </a>
        {!ctx.readOnlySpace && (
        <CreateMenu
          label={t("pageTree.createUnder", { title: node.title })}
          where={t("pageTree.under", { title: node.title })}
          onNewPage={() => ctx.openNewPage({ id: node.id, title: node.title })}
          onMdUpload={() => ctx.openMdImport({ id: node.id, title: node.title })}
          size={15}
          placement="right"
          className={(o) => `mr-1 h-6 w-6 shrink-0 items-center justify-center rounded text-slate-500 hover:bg-slate-300/60 group-hover:flex ${o ? "flex bg-slate-300/60" : "hidden"}`}
        />
        )}
      </div>
      {hasChildren && open && (
        <ul role="group">
          {node.children.map((c) => (
            <TreeItem key={c.id} node={c} depth={depth + 1} ctx={ctx} />
          ))}
        </ul>
      )}
    </li>
  );
}
