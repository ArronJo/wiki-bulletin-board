import type { ProjectAvatarValue } from "@/lib/projectAvatar";
import type { JSONContent } from "@tiptap/react";

export type TreeRow = {
  id: number;
  project_id: number;
  parent_id: number | null;
  position: number;
  title: string;
  author_id: number;
  author_deleted: boolean;
  can_move: boolean;
  /** 한 번도 저장하지 않은 새 페이지 (FR-160-2) — 트리에서 흐리게 · '저장 전' 표시 */
  unsaved: boolean;
};

export type TreeNode = TreeRow & { children: TreeNode[] };

export type ProjectSummary = {
  id: number;
  name: string;
  /** 고른 색 · 아이콘. null 이면 기본값 (FR-132) */
  avatar: ProjectAvatarValue;
  created_at: string;
  page_count: number;
  timeline_count?: number; // 타임라인 수 (데이터 관리에서 고르는 내용, 2026-12-03)
  trashed_count: number;
  last_updated_at: string | null;
  is_editor: boolean;
  /** 내가 별표(즐겨찾기)했는가 — 사람마다 따로 (FR-138) */
  starred: boolean;
  /** 레이블 · 소유자(만든 사람) (FR-139) */
  labels: string[];
  owner: { id: number; name: string; deleted: boolean } | null;
  /** 내가 마지막으로 들어간 때 — 스페이스 팝업의 최근 스페이스 (FR-142) */
  visited_at: string | null;
  /** 내보내기 · 가져오기 작업으로 잠김 — 열 수 없다 (FR-127) */
  locked: "export" | "import" | null;
  /** 개인 스페이스 (FR-145). mine=false 는 남의 것 — primary-owner 에게만 온다 (읽기 전용) */
  personal: { mine: boolean } | null;
  /** 이 스페이스를 관리(이름 · 아바타 · 레이블 · 삭제)할 수 있는가 — 개인 스페이스는 주인만 */
  can_admin: boolean;
};

/** 페이지 가로 폭 (FR-153). 보기 · 편집이 같은 값을 쓴다 */
export type PageWidthMode = "narrow" | "wide";

export type PageDetail = {
  id: number;
  project: { id: number; name: string; personal: boolean };
  parent_id: number | null;
  title: string;
  width_mode: PageWidthMode;
  body: JSONContent;
  version_no: number;
  /** 아직 한 번도 저장하지 않은 새 페이지 (FR-160-2) */
  unsaved: boolean;
  author: { id: number; name: string; deleted: boolean };
  updated_by: { id: number; name: string };
  /** 가져온 파일에 적힌 원본 작성자 — 표시용, 검증되지 않았다 (D-67) */
  source_author: string | null;
  created_at: string;
  updated_at: string;
  ancestors: { id: number; title: string }[];
  has_children: boolean;
  read_only: boolean;
  can_edit: boolean;
  can_delete: boolean;
  can_move: boolean;
  can_grant: boolean;
  can_duplicate: boolean;
  has_draft: boolean;
  /** 내가 별표했는가 (FR-156) */
  starred: boolean;
  /** 남의 개인 스페이스 페이지는 별표할 수 없다 */
  can_star: boolean;
};

/** 이력 화면이 받는 페이지 요약 */
export type HistoryPage = { id: number; title: string; ancestors: { id: number; title: string }[]; version_no: number; can_restore: boolean };

export function buildTree(rows: TreeRow[]): TreeNode[] {
  const byId = new Map<number, TreeNode>();
  rows.forEach((r) => byId.set(r.id, { ...r, children: [] }));
  const roots: TreeNode[] = [];
  for (const n of byId.values()) {
    const parent = n.parent_id === null ? undefined : byId.get(n.parent_id);
    (parent ? parent.children : roots).push(n);
  }
  const sort = (list: TreeNode[]) => {
    list.sort((a, b) => a.position - b.position || a.id - b.id);
    list.forEach((c) => sort(c.children));
  };
  sort(roots);
  return roots;
}

/** 한국 시간 YYYY-MM-DD HH:mm (docs/design/06 §1-4) */
export function formatKst(iso: string): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Seoul",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).formatToParts(new Date(iso));
  const get = (t: string) => parts.find((p) => p.type === t)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")} ${get("hour")}:${get("minute")}`;
}
