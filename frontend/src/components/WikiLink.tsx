"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { useShell } from "@/components/WikiShell";

// 위키 안 이동 링크 — 저장 안 한 편집이 있으면 확인을 받는다 (FR-25)
export function WikiLink({ href, className, title, current, children }: { href: string; className?: string; title?: string; current?: boolean; children: ReactNode }) {
  const { navigate } = useShell();
  return (
    <Link
      href={href}
      prefetch={false}
      className={className}
      title={title}
      aria-current={current ? "page" : undefined}
      onClick={(e) => {
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return; // 새 탭 열기는 그대로
        e.preventDefault();
        navigate(href);
      }}
    >
      {children}
    </Link>
  );
}
