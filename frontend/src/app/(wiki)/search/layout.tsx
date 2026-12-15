"use client";

import { useShell } from "@/components/WikiShell";
import { HomeNav } from "@/app/(wiki)/(home)/HomeNav";

// 검색 결과에서도 왼쪽 메뉴를 유지한다. 스페이스에서 왔으면 WikiShell 이 그 스페이스 메뉴를 두므로,
// 고른 스페이스가 없을 때(첫 화면에서 검색 · 검색 주소를 바로 열기)만 첫 화면 메뉴를 둔다
export default function SearchLayout({ children }: { children: React.ReactNode }) {
  const { projectId } = useShell();
  return (
    <div className="flex h-full min-h-0">
      {projectId === null && <HomeNav />}
      <div className="min-w-0 flex-1 overflow-y-auto">{children}</div>
    </div>
  );
}
