"use client";

import { useTranslations } from "next-intl";
import { useEffect, useId, useRef, type ReactNode } from "react";

// 모든 팝업의 공통 틀 (docs/design/06 §1-5). 팝업마다 따로 짜면 한쪽만 규칙을 어긴다.
// - 우측 상단 닫기(X) 버튼
// - Esc 로 닫힌다 (맨 위 팝업만)
// - 배경(딤)을 눌러도 닫히지 않는다 — 입력 중이던 내용이 실수 한 번에 사라지지 않게
// - 열려 있는 동안 뒤 배경이 스크롤되지 않는다 (html.pop-open). 어떤 길로 닫혀도 사라질 때 풀린다
// - 배경은 딤 처리
// - closable=false 동안은 닫히지 않는다 (X 비활성 · Esc 무시) — 끝나기를 기다려야 하는 진행 팝업용. closeHint 가 X 의 설명

const stack: symbol[] = []; // 겹쳐 뜬 팝업 — Esc 는 맨 위 것만 닫는다

export function Modal({
  title,
  onClose,
  children,
  size = "md",
  closable = true,
  closeHint,
}: {
  title: ReactNode;
  onClose: () => void;
  children: ReactNode;
  size?: "md" | "lg";
  closable?: boolean;
  closeHint?: string;
}) {
  const tc = useTranslations("common");
  const t = useTranslations("shell");
  const titleId = useId();
  const me = useRef(Symbol("modal"));
  const closeRef = useRef(onClose);
  const closableRef = useRef(closable);
  useEffect(() => {
    closeRef.current = onClose;
    closableRef.current = closable;
  }, [onClose, closable]);

  useEffect(() => {
    const id = me.current;
    stack.push(id);
    document.documentElement.classList.add("pop-open");
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && stack[stack.length - 1] === id) {
        e.preventDefault(); // 닫을 수 없는 동안에도 아래 팝업에 넘기지 않는다
        if (closableRef.current) closeRef.current();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      // 사라질 때 풀린다 — 닫기 버튼 · Esc · 저장 뒤 닫힘 모두 여기를 거친다
      document.removeEventListener("keydown", onKey);
      stack.splice(stack.indexOf(id), 1);
      if (stack.length === 0) document.documentElement.classList.remove("pop-open");
    };
  }, []);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 px-4" role="dialog" aria-modal="true" aria-labelledby={titleId}>
      <div className={`relative flex max-h-[90vh] w-full flex-col rounded-lg bg-white shadow-xl ${size === "lg" ? "max-w-2xl" : "max-w-md"}`}>
        <div className="flex items-start gap-3 px-6 pb-2 pt-5">
          <h2 id={titleId} className="min-w-0 flex-1 break-words text-base font-bold text-slate-900">
            {title}
          </h2>
          <button
            type="button"
            onClick={onClose}
            disabled={!closable}
            aria-label={tc("close")}
            title={closable ? t("modal.closeEsc") : closeHint}
            className="-mr-2 -mt-1 flex h-8 w-8 shrink-0 items-center justify-center rounded text-lg leading-none text-slate-500 hover:bg-slate-100 hover:text-slate-800 disabled:cursor-not-allowed disabled:opacity-30 disabled:hover:bg-transparent"
          >
            ✕
          </button>
        </div>
        <div className="min-h-0 overflow-auto overscroll-contain px-6 pb-6">{children}</div>
      </div>
    </div>
  );
}
