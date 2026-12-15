import { Extension } from "@tiptap/react";
import { TableView } from "@tiptap/extension-table";
import type { Node as PMNode } from "@tiptap/pm/model";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import { TableMap, cellAround, updateColumnsOnResize } from "@tiptap/pm/tables";
import type { EditorView } from "@tiptap/pm/view";
import { clientMessages } from "@/lib/api";

// 표 크기 조절 (FR-21-8, 편집 화면만). prosemirror-tables 의 columnResizing 은 끈 칸 하나만 바꿔서
// '마지막 칸이 대신 줄어드는' 동작과 '표 전체 크기' 바를 만들 수 없다. 표 구조 계산은 그 패키지의 TableMap 을 그대로 쓴다.
//   칸 사이 경계     : 그 칸이 바뀐 만큼 마지막 칸이 반대로 바뀐다 (표 전체 폭 유지)
//   마지막 칸 경계   : 마지막 칸만 바뀐다 (표 전체 폭도 그만큼 바뀐다)
//   맨 오른쪽 바     : 모든 칸을 같은 비율로 바꾼다 (표 전체 크기)
// 마지막 칸 경계 · 맨 오른쪽 바는 페이지 폭까지만 늘어난다 (FR-153)

export const TABLE_MIN_COL = 48; // px — docs/design/01 §7 표 열 최소 너비
const MAX_COL = 9999; // 서버 값(backend/app/content.py _colwidth)의 안내용 사본
const EDGE = 6; // 경계로 치는 범위 (px)

export type ResizeMode = "col" | "last" | "table";

/** 끈 거리(dx)만큼 바뀐 칸 너비들 */
export function resizedWidths(start: number[], mode: ResizeMode, col: number, dx: number, maxTotal = Infinity): number[] {
  const w = [...start];
  const last = w.length - 1;
  if (mode === "col" && col < last) {
    const d = Math.max(TABLE_MIN_COL - w[col], Math.min(w[last] - TABLE_MIN_COL, dx));
    w[col] += d;
    w[last] -= d;
    return w;
  }
  if (mode === "table" && w.length > 1) {
    const total = w.reduce((a, b) => a + b, 0);
    const target = Math.max(TABLE_MIN_COL * w.length, Math.min(maxTotal, total + dx));
    const out = w.map((x) => Math.min(MAX_COL, Math.max(TABLE_MIN_COL, Math.round((x * target) / total))));
    // 반올림 · 최소 너비로 생긴 차이는 줄일 수 있는 큰 칸부터 맞춘다
    let rest = target - out.reduce((a, b) => a + b, 0);
    for (const i of out.map((_, k) => k).sort((a, b) => out[b] - out[a])) {
      if (!rest) break;
      const next = Math.min(MAX_COL, Math.max(TABLE_MIN_COL, out[i] + rest));
      rest -= next - out[i];
      out[i] = next;
    }
    return out;
  }
  const others = w.reduce((a, b) => a + b, 0) - w[last];
  w[last] = Math.min(MAX_COL, Math.max(TABLE_MIN_COL, Math.min(maxTotal - others, w[last] + dx)));
  return w;
}

const frames = new WeakMap<Element, TableFrameView>();

/** 표 틀 — 맨 오른쪽 전체 크기 바와 경계 표시선을 더한다 */
export class TableFrameView extends TableView {
  readonly bar: HTMLDivElement;
  readonly guide: HTMLDivElement;
  private readonly editorView: EditorView;
  private readonly observer: ResizeObserver;

  constructor(node: PMNode, cellMinWidth: number, view: EditorView, attrs?: Record<string, unknown>) {
    super(node, cellMinWidth, view, attrs);
    this.editorView = view;
    this.bar = document.createElement("div");
    this.bar.className = "table-size-bar";
    this.bar.contentEditable = "false";
    this.bar.title = clientMessages().editor.tableResize.barTitle;
    this.guide = document.createElement("div");
    this.guide.className = "table-col-guide";
    this.guide.contentEditable = "false";
    this.guide.hidden = true;
    this.dom.append(this.bar, this.guide);
    frames.set(this.dom, this);
    this.bar.addEventListener("mousedown", (e) => {
      if (e.button !== 0 || !view.editable) return;
      e.preventDefault();
      const count = TableMap.get(this.node).width;
      startDrag(view, this, "table", count - 1, e.clientX);
    });
    this.observer = new ResizeObserver(() => this.placeBar());
    this.observer.observe(this.table);
    this.placeBar();
  }

  placeBar() {
    this.bar.style.left = `${this.table.offsetLeft + this.table.offsetWidth + 4}px`;
    this.bar.style.height = `${this.table.offsetHeight}px`;
  }

  /** 표의 문서 위치 */
  pos(): number {
    return this.editorView.posAtDOM(this.contentDOM, 0) - 1;
  }

  showGuide(clientX: number, label: string) {
    const left = clientX - this.dom.getBoundingClientRect().left + this.dom.scrollLeft;
    this.guide.style.left = `${left - 1.5}px`;
    this.guide.style.height = `${this.table.offsetHeight}px`;
    this.guide.dataset.label = label;
    this.guide.hidden = false;
  }

  hideGuide() {
    this.guide.hidden = true;
  }

  update(node: PMNode) {
    const ok = super.update(node);
    if (ok) this.placeBar();
    return ok;
  }

  stopEvent(event: Event) {
    return this.bar.contains(event.target as Node);
  }

  destroy() {
    this.observer.disconnect();
    frames.delete(this.dom);
  }
}

type Edge = { frame: TableFrameView; col: number; count: number; x: number };

/** 마우스가 칸 경계에 있으면 그 경계 */
function edgeAt(view: EditorView, event: MouseEvent): Edge | null {
  const target = event.target;
  if (!(target instanceof Element)) return null;
  const cell = target.closest("td, th");
  const wrapper = cell?.closest(".tableWrapper");
  const frame = wrapper ? frames.get(wrapper) : undefined;
  if (!cell || !frame || !view.dom.contains(cell)) return null;
  const r = cell.getBoundingClientRect();
  const nearRight = event.clientX >= r.right - EDGE && event.clientX <= r.right + 2;
  const nearLeft = event.clientX >= r.left - 2 && event.clientX <= r.left + EDGE;
  if (!nearRight && !nearLeft) return null;
  const $cell = cellAround(view.state.doc.resolve(view.posAtDOM(cell, 0)));
  if (!$cell?.nodeAfter) return null;
  const map = TableMap.get($cell.node(-1));
  const left = map.colCount($cell.pos - $cell.start(-1));
  if (nearRight) return { frame, col: left + ($cell.nodeAfter.attrs.colspan as number) - 1, count: map.width, x: r.right };
  return left > 0 ? { frame, col: left - 1, count: map.width, x: r.left } : null;
}

/** 지금 화면에 보이는 칸 너비들 */
function measure(view: EditorView, table: PMNode, tablePos: number, map: TableMap): number[] {
  const out: number[] = [];
  for (let col = 0; col < map.width; col++) {
    let width = 0;
    let fallback = 0;
    for (let row = 0; row < map.height && !width; row++) {
      const off = map.map[row * map.width + col];
      const span = table.nodeAt(off)?.attrs.colspan as number;
      const dom = view.nodeDOM(tablePos + 1 + off) as HTMLElement | null;
      const w = dom?.getBoundingClientRect().width ?? 0;
      if (span === 1) width = w;
      else if (!fallback) fallback = w / span;
    }
    out.push(Math.max(TABLE_MIN_COL, Math.round(width || fallback || TABLE_MIN_COL)));
  }
  // 반올림 오차를 마지막 칸에서 맞춘다. 겹친 바깥 테두리 1px 때문에 표는 칸 합계보다 1px 넓다
  const dom = view.nodeDOM(tablePos) as HTMLElement | null;
  const shown = dom?.querySelector("table")?.getBoundingClientRect().width;
  if (shown) {
    const others = out.reduce((a, b) => a + b, 0) - out[out.length - 1];
    out[out.length - 1] = Math.max(TABLE_MIN_COL, Math.round(shown) - 1 - others);
  }
  return out;
}

/** 끌 때 보이는 이름 — 지금 화면 언어로 (messages/{ko,en}/editor.json tableResize) */
const guideLabel = (mode: ResizeMode): string => clientMessages().editor.tableResize[mode];

let dragging = false;

function startDrag(view: EditorView, frame: TableFrameView, mode: ResizeMode, col: number, startX: number) {
  const tablePos = frame.pos();
  const table = view.state.doc.nodeAt(tablePos);
  if (!table || table.type.name !== "table") return;
  const map = TableMap.get(table);
  const start = measure(view, table, tablePos, map);
  const win = view.dom.ownerDocument.defaultView ?? window;
  // 페이지 폭을 넘겨 가로 스크롤이 생기지 않게 막는다. 이미 넘은 표는 지금 폭까지만 허용한다 (줄일 수는 있다)
  const box = getComputedStyle(frame.dom);
  const room = frame.dom.clientWidth - parseFloat(box.paddingLeft) - parseFloat(box.paddingRight) - 1;
  const maxTotal = Math.max(room, start.reduce((a, b) => a + b, 0));
  let widths = start;
  dragging = true;
  view.dom.setAttribute("data-table-resizing", "");
  frame.bar.classList.toggle("is-dragging", mode === "table");

  const paint = () => {
    const cols = frame.colgroup.children;
    widths.forEach((w, i) => {
      const c = cols[i] as HTMLElement | undefined;
      if (!c) return;
      c.style.removeProperty("min-width");
      c.style.width = `${w}px`;
    });
    frame.table.style.width = `${widths.reduce((a, b) => a + b, 0)}px`;
    frame.table.style.minWidth = "";
    frame.placeBar();
    if (mode === "table") return frame.hideGuide();
    const x = frame.table.getBoundingClientRect().left + widths.slice(0, col + 1).reduce((a, b) => a + b, 0);
    frame.showGuide(x, guideLabel(mode));
  };

  const move = (e: MouseEvent) => {
    if (!e.buttons) return finish();
    widths = resizedWidths(start, mode, col, e.clientX - startX, maxTotal);
    paint();
  };

  const finish = () => {
    win.removeEventListener("mousemove", move);
    win.removeEventListener("mouseup", finish);
    dragging = false;
    view.dom.removeAttribute("data-table-resizing");
    frame.bar.classList.remove("is-dragging");
    frame.hideGuide();
    if (!view.dom.isConnected) return;
    // 끄는 사이 다른 사람이 칸을 넣거나 뺐으면 적용하지 않고 문서 값으로 되돌린다
    const at = frame.dom.isConnected ? frame.pos() : -1;
    const now = at >= 0 ? view.state.doc.nodeAt(at) : null;
    const same = now?.type.name === "table" && TableMap.get(now).width === widths.length;
    const changed = widths.some((w, i) => w !== start[i]);
    if (!now || !same || !changed) {
      if (now?.type.name === "table") updateColumnsOnResize(now, frame.colgroup, frame.table, TABLE_MIN_COL);
      frame.placeBar();
      return;
    }
    const nowMap = TableMap.get(now);
    const tr = view.state.tr;
    for (const off of new Set(nowMap.map)) {
      const cell = now.nodeAt(off);
      if (!cell) continue;
      const left = nowMap.colCount(off);
      const colwidth = widths.slice(left, left + (cell.attrs.colspan as number));
      if (JSON.stringify(cell.attrs.colwidth) !== JSON.stringify(colwidth)) tr.setNodeMarkup(at + 1 + off, null, { ...cell.attrs, colwidth });
    }
    if (tr.docChanged) view.dispatch(tr);
  };

  win.addEventListener("mousemove", move);
  win.addEventListener("mouseup", finish);
}

let hovered: TableFrameView | null = null;

function setHover(view: EditorView, edge: Edge | null) {
  if (hovered && hovered !== edge?.frame) hovered.hideGuide();
  hovered = edge?.frame ?? null;
  if (edge) {
    edge.frame.showGuide(edge.x, guideLabel(edge.col === edge.count - 1 ? "last" : "col"));
    view.dom.setAttribute("data-table-edge", "");
  } else {
    view.dom.removeAttribute("data-table-edge");
  }
}

/** 편집 화면 전용 — 칸 경계를 찾아 끌기를 시작한다. 칸 선택(tableEditing)보다 먼저 받는다 */
export const TableResize = Extension.create({
  name: "tableResize",
  priority: 200,
  addProseMirrorPlugins() {
    return [
      new Plugin({
        key: new PluginKey("tableResize"),
        props: {
          handleDOMEvents: {
            mousemove: (view, event) => {
              if (!dragging && !event.buttons) setHover(view, view.editable ? edgeAt(view, event) : null);
              return false;
            },
            mouseleave: (view) => {
              if (!dragging) setHover(view, null);
              return false;
            },
            mousedown: (view, event) => {
              if (!view.editable || event.button !== 0) return false;
              const edge = edgeAt(view, event);
              if (!edge) return false;
              event.preventDefault();
              startDrag(view, edge.frame, edge.col === edge.count - 1 ? "last" : "col", edge.col, event.clientX);
              return true;
            },
          },
        },
      }),
    ];
  },
});
