"use client";

import { useEffect, useId, useRef, useState } from "react";
import { FilePlus2, FileUp, Plus, type LucideIcon } from "lucide-react";
import { useTranslations } from "next-intl";

// 만들기 메뉴 (FR-160 · 162) — '콘텐츠' 오른쪽 '+' 와 페이지 트리 줄의 '+' 가 같이 쓴다.
// '타임라인' 묶음의 '+' 도 같은 틀(MenuButton)을 쓴다 (2026-12-03 요청자 지시 — 콘텐츠 '+' 처럼 메뉴로).
// 고르는 메뉴라 바깥을 누르거나 Esc 를 누르거나 하나를 고르면 닫힌다 (입력을 받는 팝업이 아니다).
// 트리 안쪽의 스크롤 영역에 잘리지 않게 화면 기준(fixed) 위치에 띄운다.

type Props = {
  /** 버튼의 스크린리더 이름 */
  label: string;
  /** 'X 아래에' 처럼 어디에 만드는지 — 메뉴 설명에 쓴다 (영어는 'Creates a blank page {where}' 에 들어가는 'under X' 꼴) */
  where: string;
  onNewPage: () => void;
  onMdUpload: () => void;
  /** 버튼 모양 (트리 줄은 마우스를 올릴 때만 보인다 — 메뉴가 열려 있으면 계속 보인다) */
  className: (open: boolean) => string;
  size?: number;
  /** below: 버튼 아래(오른쪽 끝 맞춤) · right: 버튼 오른쪽으로 펼친다 (트리 줄 — 트리를 가리지 않게) */
  placement?: "below" | "right";
};

const MENU_WIDTH = 240; // 화면 표시용
const ITEM_HEIGHT = 60; // 화면 아래 끝에서 당길 때 쓰는 항목 하나의 대략의 높이

export type MenuItem = { icon: LucideIcon; label: string; desc: string; onSelect: () => void };

/** 페이지 만들기 메뉴 — 새 페이지 · Markdown 올리기 */
export function CreateMenu({ label, where, onNewPage, onMdUpload, className, size = 16, placement = "below" }: Props) {
  const t = useTranslations("shell");
  const items: MenuItem[] = [
    { icon: FilePlus2, label: t("createMenu.newPage"), desc: t("createMenu.newPageDesc", { where }), onSelect: onNewPage },
    { icon: FileUp, label: t("createMenu.mdUpload"), desc: t("createMenu.mdUploadDesc", { where }), onSelect: onMdUpload },
  ];
  return <MenuButton label={label} items={items} className={className} size={size} placement={placement} />;
}

/** '+' 버튼과 그 아래(또는 오른쪽)에 뜨는 고르는 메뉴 — 바깥 누르기 · Esc · 고르기로 닫힌다 */
export function MenuButton({ label, items, className, size = 16, placement = "below" }: {
  label: string;
  items: MenuItem[];
  className: (open: boolean) => string;
  size?: number;
  placement?: "below" | "right";
}) {
  const t = useTranslations("shell");
  const MENU_HEIGHT = items.length * ITEM_HEIGHT + 10;
  const [at, setAt] = useState<{ top: number; left: number } | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const menuId = useId();
  const open = at !== null;

  useEffect(() => {
    if (!open) return;
    const close = () => setAt(null);
    const onDown = (e: PointerEvent) => {
      const t = e.target as Node;
      if (!menu.current?.contains(t) && !button.current?.contains(t)) close();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        close();
        button.current?.focus();
      }
    };
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey);
    window.addEventListener("resize", close);
    window.addEventListener("scroll", close, true); // 스크롤하면 버튼에서 떨어지므로 닫는다
    return () => {
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey);
      window.removeEventListener("resize", close);
      window.removeEventListener("scroll", close, true);
    };
  }, [open]);

  function toggle() {
    if (open) {
      setAt(null);
      return;
    }
    const r = button.current?.getBoundingClientRect();
    if (!r) return;
    if (placement === "right") {
      // 버튼 오른쪽 · 버튼 윗줄에 맞춘다. 화면 아래 · 오른쪽 끝을 넘으면 안쪽으로 당긴다
      const top = Math.max(8, Math.min(r.top - 4, window.innerHeight - MENU_HEIGHT - 8));
      setAt({ top, left: Math.max(8, Math.min(r.right + 8, window.innerWidth - MENU_WIDTH - 8)) });
      return;
    }
    setAt({ top: r.bottom + 4, left: Math.max(8, Math.min(r.right - MENU_WIDTH, window.innerWidth - MENU_WIDTH - 8)) });
  }

  const pick = (fn: () => void) => () => {
    setAt(null);
    fn();
  };
  const item = "flex w-full items-start gap-2.5 rounded-md px-2 py-2 text-left hover:bg-slate-100";
  return (
    <>
      <button
        ref={button}
        type="button"
        onClick={toggle}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        aria-label={label}
        title={t("createMenu.create")}
        className={className(open)}
      >
        <Plus size={size} strokeWidth={2.5} aria-hidden />
      </button>
      {at && (
        <div
          ref={menu}
          id={menuId}
          role="menu"
          aria-label={label}
          style={{ position: "fixed", top: at.top, left: at.left, width: MENU_WIDTH }}
          className="z-50 overflow-hidden rounded-lg border border-slate-200 bg-white p-1 shadow-xl"
        >
          {items.map((it) => (
            <button key={it.label} type="button" role="menuitem" onClick={pick(it.onSelect)} className={item}>
              <it.icon size={16} strokeWidth={2.25} aria-hidden className="mt-0.5 shrink-0 text-slate-500" />
              <span>
                <span className="block text-sm font-medium text-slate-900">{it.label}</span>
                <span className="block text-xs text-slate-500">{it.desc}</span>
              </span>
            </button>
          ))}
        </div>
      )}
    </>
  );
}
