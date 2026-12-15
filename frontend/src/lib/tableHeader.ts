import type { Editor } from "@tiptap/core";
import type { EditorState } from "@tiptap/pm/state";
import { isInTable, selectedRect } from "@tiptap/pm/tables";

// 표 머리글 — 고른 칸들을 머리글 칸 ↔ 보통 칸으로 바꾼다 (2026-11-21 요청자 지시).
// 끌어서 고른 칸들(안 골랐으면 커서가 있는 칸)이 대상이다. 열이든 행이든 원하는 곳만 골라 켜고 끈다 —
// 위 머리글 + 왼쪽 머리글을 함께 가진 표도 만든다. (Tiptap 의 toggleHeaderRow · Column 은 첫 행 · 첫 열에만 적용된다)
// 대상 칸이 모두 머리글이면 끄고, 아니면 켠다.

/** 대상 칸들의 표 안 상대 위치 (병합 칸은 한 번만) */
function targetCells(state: EditorState) {
  const rect = selectedRect(state);
  return { rect, cells: rect.map.cellsInRect(rect) };
}

/** 고른 칸이 모두 머리글인가 — 툴바 단추의 켜짐 표시 */
export function isHeaderSelection(state: EditorState): boolean {
  if (!isInTable(state)) return false;
  const { rect, cells } = targetCells(state);
  return cells.length > 0 && cells.every((pos) => rect.table.nodeAt(pos)?.type.name === "tableHeader");
}

export function toggleHeaderSelection(editor: Editor): boolean {
  const { state } = editor;
  if (!isInTable(state)) return false;
  const { rect, cells } = targetCells(state);
  const { tableHeader, tableCell } = state.schema.nodes;
  const to = isHeaderSelection(state) ? tableCell : tableHeader;
  const tr = state.tr;
  for (const pos of cells) {
    const cell = rect.table.nodeAt(pos);
    // 칸 종류만 바꾼다 — 크기가 같아 뒤 칸들의 위치가 밀리지 않는다
    if (cell && cell.type !== to) tr.setNodeMarkup(rect.tableStart + pos, to, cell.attrs, cell.marks);
  }
  if (!tr.docChanged) return false;
  editor.view.dispatch(tr);
  editor.commands.focus();
  return true;
}
