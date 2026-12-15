import { HomeNav } from "./HomeNav";

// 첫 화면 묶음 — 왼쪽 메뉴(최근 · 스페이스, 열고 닫기) + 오른쪽 화면 (FR-136-1, docs/design/06 §4-15)
export default function HomeLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex h-full min-h-0">
      <HomeNav />
      <div className="min-w-0 flex-1 overflow-y-auto">{children}</div>
    </div>
  );
}
