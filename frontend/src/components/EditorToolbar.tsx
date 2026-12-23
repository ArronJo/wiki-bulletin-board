"use client";

import { useEditorState, type Editor } from "@tiptap/react";
import {
  AlignCenter,
  AlignLeft,
  AlignRight,
  BetweenHorizontalEnd,
  BetweenHorizontalStart,
  BetweenVerticalEnd,
  BetweenVerticalStart,
  Columns3,
  Baseline,
  Globe,
  Grid2x2X,
  Highlighter,
  ImagePlus,
  Link2,
  MapPin,
  MessageSquareWarning,
  PanelTop,
  Redo2,
  Rows3,
  Square,
  Table2,
  TableCellsMerge,
  TableCellsSplit,
  Trash2,
  Undo2,
} from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { isHeaderSelection, toggleHeaderSelection } from "@/lib/tableHeader";
import { IMAGE_BORDER_COLORS, IMAGE_BORDER_COLOR_LIST, IMAGE_BORDER_DEFAULT_WIDTH, IMAGE_BORDER_WIDTHS, borderColor, borderWidth } from "@/lib/imageBorder";
import { FONT_SIZES, HIGHLIGHT_COLORS, TEXT_COLORS } from "@/lib/textFormat";
import { CALLOUT_KINDS, CALLOUT_KIND_LIST, calloutKind, wrapInCallout } from "@/lib/callout";
import type { Messages } from "../../messages";

type ColorName = keyof Messages["editor"]["colors"];

// 편집 툴바 (FR-21, docs/design/06 §4-4)

function Btn({
  label,
  active,
  disabled,
  onClick,
  children,
}: {
  label: string;
  active?: boolean;
  disabled?: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      title={label}
      aria-label={label}
      aria-pressed={active}
      disabled={disabled}
      onMouseDown={(e) => e.preventDefault()}
      onClick={onClick}
      className={`flex h-8 min-w-8 items-center justify-center rounded px-1.5 text-sm ${
        active ? "bg-blue-100 text-blue-900" : "text-slate-700 hover:bg-slate-100"
      } disabled:opacity-30`}
    >
      {children}
    </button>
  );
}

const Sep = () => <span className="mx-1 h-5 w-px bg-slate-200" aria-hidden />;

/** 색 고르기 — 글자색 · 형광펜 공통. 누를 때 본문 선택이 풀리지 않게 mousedown 을 막는다 */
function SwatchMenu({ label, icon, current, colors, onPick, onClear, disabled }: {
  label: string;
  icon: ReactNode;
  current: string | null;
  colors: readonly { name: ColorName; value: string }[];
  onPick: (value: string) => void;
  onClear: () => void;
  disabled?: boolean;
}) {
  const t = useTranslations("editor");
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => {
      if (!box.current?.contains(e.target as Node)) setOpen(false);
    };
    const esc = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);
  return (
    <div ref={box} className="relative">
      <Btn label={label} active={!!current} disabled={disabled} onClick={() => setOpen((v) => !v)}>
        <span className="flex flex-col items-center">
          {icon}
          <span className="mt-0.5 h-0.5 w-4 rounded" style={{ background: current ?? "#cbd5e1" }} aria-hidden />
        </span>
      </Btn>
      {open && (
        <div role="menu" aria-label={label} className="absolute left-0 top-full z-30 mt-1 w-40 rounded-md border border-slate-200 bg-white p-2 shadow-lg" onMouseDown={(e) => e.preventDefault()}>
          <div className="grid grid-cols-6 gap-1">
            {colors.map((c) => (
              <button key={c.value} type="button" role="menuitem" title={t(`colors.${c.name}`)} aria-label={t("toolbar.swatch", { menu: label, color: t(`colors.${c.name}`) })}
                onClick={() => { onPick(c.value); setOpen(false); }}
                className={`h-5 w-5 rounded border ${current === c.value ? "border-slate-900 ring-1 ring-slate-900" : "border-slate-200"}`}
                style={{ background: c.value }} />
            ))}
          </div>
          <button type="button" role="menuitem" onClick={() => { onClear(); setOpen(false); }} className="mt-2 w-full rounded px-2 py-1 text-left text-xs text-slate-700 hover:bg-slate-100">
            {t("toolbar.resetColor")}
          </button>
        </div>
      )}
    </div>
  );
}

export function EditorToolbar({
  editor,
  onLink,
  onImage,
  onExternalImage,
  onMap,
}: {
  editor: Editor;
  onLink: () => void;
  onImage: () => void;
  /** 주소로 외부 이미지 넣기 (FR-150). 시스템 설정에서 꺼져 있으면 없다 */
  onExternalImage?: () => void;
  /** 구글 지도 넣기 · 고른 지도 바꾸기 */
  onMap: () => void;
}) {
  const sizeOption = (f: (typeof FONT_SIZES)[number]) => <option key={f.value} value={f.value}>{t(`fontSizes.${f.name}`)}</option>;
  const s = useEditorState({
    editor,
    selector: ({ editor: e }) => ({
      block: e.isActive("heading", { level: 1 })
        ? "h1"
        : e.isActive("heading", { level: 2 })
          ? "h2"
          : e.isActive("heading", { level: 3 })
            ? "h3"
            : "p",
      fontSize: (e.getAttributes("textStyle").fontSize as string | undefined) ?? "",
      textColor: (e.getAttributes("textStyle").color as string | undefined) ?? null,
      highlightColor: e.isActive("highlight") ? ((e.getAttributes("highlight").color as string | undefined) ?? null) : null,
      align: e.isActive({ textAlign: "center" }) ? "center" : e.isActive({ textAlign: "right" }) ? "right" : "left",
      bold: e.isActive("bold"),
      italic: e.isActive("italic"),
      underline: e.isActive("underline"),
      strike: e.isActive("strike"),
      bullet: e.isActive("bulletList"),
      ordered: e.isActive("orderedList"),
      quote: e.isActive("blockquote"),
      code: e.isActive("codeBlock"),
      inlineCode: e.isActive("code"),
      canInlineCode: e.can().toggleCode(), // 코드 블록 안에서는 쓸 수 없다
      link: e.isActive("link"),
      table: e.isActive("table"),
      canMerge: e.can().mergeCells(),
      canSplit: e.can().splitCell(),
      header: isHeaderSelection(e.state),
      borderless: e.getAttributes("table").borderless === true,
      map: e.isActive("googleMap"),
      image: e.isActive("image"),
      imageInRow: e.state.selection.$from.parent.type.name === "imageRow",
      imageAlign: (e.getAttributes("image").imageAlign as string | null | undefined) ?? "center",
      imageBorderColor: borderColor(e.getAttributes("image").borderColor),
      imageBorderWidth: borderWidth(e.getAttributes("image").borderWidth),
      callout: e.isActive("callout"),
      calloutKind: calloutKind(e.getAttributes("callout").kind),
      canUndo: e.can().undo(),
      canRedo: e.can().redo(),
    }),
  });
  const c = () => editor.chain().focus();
  const t = useTranslations("editor");

  return (
    <>
    <div role="toolbar" aria-label={t("toolbar.format")} className="flex flex-wrap items-center gap-0.5 border-b border-slate-200 bg-white px-2 py-1">
      <select
        aria-label={t("toolbar.blockType")}
        value={s.block}
        onChange={(e) => {
          const v = e.target.value;
          if (v === "p") c().setParagraph().run();
          else c().setHeading({ level: Number(v[1]) as 1 | 2 | 3 }).run();
        }}
        className="h-8 rounded border border-slate-200 bg-white px-2 text-sm text-slate-700"
      >
        <option value="p">{t("toolbar.paragraph")}</option>
        <option value="h1">{t("toolbar.heading1")}</option>
        <option value="h2">{t("toolbar.heading2")}</option>
        <option value="h3">{t("toolbar.heading3")}</option>
      </select>
      <Sep />
      <Btn label={t("toolbar.bold")} active={s.bold} onClick={() => c().toggleBold().run()}><b>B</b></Btn>
      <Btn label={t("toolbar.italic")} active={s.italic} onClick={() => c().toggleItalic().run()}>
        {/* 고딕체 I 는 세로 막대라 기울여도 티가 안 난다 — 세리프 이탤릭(Georgia 등)으로 보이게 한다 */}
        <i className="font-serif text-base font-semibold">I</i>
      </Btn>
      <Btn label={t("toolbar.underline")} active={s.underline} onClick={() => c().toggleUnderline().run()}><u>U</u></Btn>
      <Btn label={t("toolbar.strike")} active={s.strike} onClick={() => c().toggleStrike().run()}><s>S</s></Btn>
      <Sep />
      {/* 글자 크기 · 색 · 형광펜 · 문단 정렬 (FR-155). 코드 안에는 적용되지 않는다 */}
      <select
        aria-label={t("toolbar.fontSize")}
        value={s.fontSize}
        disabled={s.code}
        onChange={(e) => (e.target.value ? c().setFontSize(e.target.value).run() : c().unsetFontSize().run())}
        className="h-8 rounded border border-slate-200 bg-white px-1.5 text-sm text-slate-700 disabled:opacity-30"
      >
        {/* 작은 것부터 — 기본(16px)은 작게와 크게 사이 */}
        {FONT_SIZES.slice(0, 1).map(sizeOption)}
        <option value="">{t("toolbar.defaultSize")}</option>
        {FONT_SIZES.slice(1).map(sizeOption)}
      </select>
      <SwatchMenu label={t("toolbar.textColor")} icon={<Baseline size={16} strokeWidth={2.25} aria-hidden />} current={s.textColor} colors={TEXT_COLORS} disabled={s.code}
        onPick={(v) => c().setColor(v).run()} onClear={() => c().unsetColor().run()} />
      <SwatchMenu label={t("toolbar.highlight")} icon={<Highlighter size={16} strokeWidth={2.25} aria-hidden />} current={s.highlightColor} colors={HIGHLIGHT_COLORS} disabled={s.code}
        onPick={(v) => c().setHighlight({ color: v }).run()} onClear={() => c().unsetHighlight().run()} />
      <Sep />
      <Btn label={t("toolbar.alignLeft")} active={s.align === "left"} disabled={s.code} onClick={() => c().unsetTextAlign().run()}><AlignLeft size={17} aria-hidden /></Btn>
      <Btn label={t("toolbar.alignCenter")} active={s.align === "center"} disabled={s.code} onClick={() => c().setTextAlign("center").run()}><AlignCenter size={17} aria-hidden /></Btn>
      <Btn label={t("toolbar.alignRight")} active={s.align === "right"} disabled={s.code} onClick={() => c().setTextAlign("right").run()}><AlignRight size={17} aria-hidden /></Btn>
      <Sep />
      <Btn label={t("toolbar.bulletList")} active={s.bullet} onClick={() => c().toggleBulletList().run()}>•≡</Btn>
      <Btn label={t("toolbar.orderedList")} active={s.ordered} onClick={() => c().toggleOrderedList().run()}>1≡</Btn>
      <Btn label={t("toolbar.quote")} active={s.quote} onClick={() => c().toggleBlockquote().run()}>❝</Btn>
      <Btn label={t("toolbar.callout")} active={s.callout} disabled={s.callout} onClick={() => wrapInCallout(editor)}><MessageSquareWarning size={18} strokeWidth={2.25} aria-hidden /></Btn>
      {/* 글줄 안의 코드 (파일명 · 설정값 등). 여러 줄 코드는 바로 옆 '코드 블록' */}
      <Btn label={t("toolbar.inlineCode")} active={s.inlineCode} disabled={!s.canInlineCode} onClick={() => c().toggleCode().run()}>
        <span className="rounded border border-slate-300 bg-slate-100 px-1 font-mono text-xs leading-4">`a`</span>
      </Btn>
      <Btn label={t("toolbar.codeBlock")} active={s.code} onClick={() => c().toggleCodeBlock().run()}>{"</>"}</Btn>
      <Sep />
      <Btn label={t("toolbar.link")} active={s.link} onClick={onLink}><Link2 size={18} strokeWidth={2.25} aria-hidden /></Btn>
      {/* 이미지는 가로로 이어 붙는다 — 이미지를 고른 채 넣으면 그 옆, Enter 로 아래 줄. 설명은 이미지를 눌러 그 아래에 쓴다 */}
      <Btn label={t("toolbar.image")} onClick={onImage}><ImagePlus size={18} strokeWidth={2.25} aria-hidden /></Btn>
      {onExternalImage && <Btn label={t("toolbar.externalImage")} onClick={onExternalImage}><Globe size={18} strokeWidth={2.25} aria-hidden /></Btn>}
      <Btn label={s.map ? t("map.edit") : t("map.insert")} active={s.map} onClick={onMap}><MapPin size={18} strokeWidth={2.25} aria-hidden /></Btn>
      <Btn label={t("toolbar.table")} active={s.table} onClick={() => c().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run()}><Table2 size={18} strokeWidth={2.25} aria-hidden /></Btn>
      <Btn label={t("toolbar.horizontalRule")} onClick={() => c().setHorizontalRule().run()}>―</Btn>
      <Btn label={t("toolbar.childPages")} onClick={() => c().insertContent({ type: "childPages" }).run()}>{t("toolbar.childPagesShort")}</Btn>
      <Sep />
      <Btn label={t("toolbar.undo")} disabled={!s.canUndo} onClick={() => c().undo().run()}><Undo2 size={18} strokeWidth={2.75} className="text-slate-900" aria-hidden /></Btn>
      <Btn label={t("toolbar.redo")} disabled={!s.canRedo} onClick={() => c().redo().run()}><Redo2 size={18} strokeWidth={2.75} className="text-slate-900" aria-hidden /></Btn>
    </div>
    {/* 이미지 테두리 — 이미지를 골랐을 때만 (FR-152) */}
    {s.image && (
      <div role="toolbar" aria-label={t("imageBar.label")} className="flex flex-wrap items-center gap-0.5 border-b border-slate-200 bg-slate-50 px-2 py-1">
        <span className="flex items-center gap-1 px-1.5 text-xs font-semibold text-slate-500"><Square size={14} aria-hidden />{t("imageBar.border")}</span>
        <Sep />
        <TBtn label={t("imageBar.none")} active={!s.imageBorderColor} onClick={() => c().updateAttributes("image", { borderColor: null, borderWidth: null }).run()}>{t("imageBar.noneShort")}</TBtn>
        {IMAGE_BORDER_COLOR_LIST.map((k) => (
          <TBtn key={k} label={t("imageBar.colorBorder", { color: t(`colors.${IMAGE_BORDER_COLORS[k].name}`) })} active={s.imageBorderColor === k}
            onClick={() => c().updateAttributes("image", { borderColor: k, borderWidth: s.imageBorderColor ? s.imageBorderWidth : IMAGE_BORDER_DEFAULT_WIDTH }).run()}>
            <span aria-hidden className="h-3.5 w-3.5 rounded-sm" style={{ background: IMAGE_BORDER_COLORS[k].hex }} />{t(`colors.${IMAGE_BORDER_COLORS[k].name}`)}
          </TBtn>
        ))}
        <Sep />
        {IMAGE_BORDER_WIDTHS.map((w) => (
          <TBtn key={w.px} label={t("imageBar.width", { label: t(`borderWidths.${w.name}`), px: w.px })} active={!!s.imageBorderColor && s.imageBorderWidth === w.px} disabled={!s.imageBorderColor}
            onClick={() => c().updateAttributes("image", { borderWidth: w.px }).run()}>
            {t(`borderWidths.${w.name}`)}
          </TBtn>
        ))}
        {/* 정렬 (FR-154). 나란히 놓인 이미지는 줄 전체가 가운데에 놓인다 */}
        {!s.imageInRow && (
          <>
            <Sep />
            <TBtn label={t("imageBar.alignLeft")} active={s.imageAlign === "left"} onClick={() => c().updateAttributes("image", { imageAlign: "left" }).run()}><AlignLeft size={16} aria-hidden />{t("imageBar.left")}</TBtn>
            <TBtn label={t("imageBar.alignCenter")} active={s.imageAlign === "center"} onClick={() => c().updateAttributes("image", { imageAlign: null }).run()}><AlignCenter size={16} aria-hidden />{t("imageBar.center")}</TBtn>
            <TBtn label={t("imageBar.alignRight")} active={s.imageAlign === "right"} onClick={() => c().updateAttributes("image", { imageAlign: "right" }).run()}><AlignRight size={16} aria-hidden />{t("imageBar.right")}</TBtn>
          </>
        )}
      </div>
    )}
    {/* 메모 도구 — 커서가 메모 안에 있을 때만. 종류를 바꾸거나 메모만 벗긴다 (안의 내용은 남는다) */}
    {s.callout && (
      <div role="toolbar" aria-label={t("calloutBar.label")} className="flex flex-wrap items-center gap-0.5 border-b border-slate-200 bg-slate-50 px-2 py-1">
        <span className="flex items-center gap-1 px-1.5 text-xs font-semibold text-slate-500"><MessageSquareWarning size={14} aria-hidden />{t("calloutBar.label")}</span>
        <Sep />
        {CALLOUT_KIND_LIST.map((k) => (
          <TBtn key={k} label={t("calloutBar.changeTo", { kind: t(`callout.kinds.${k}`) })} active={s.calloutKind === k} onClick={() => c().updateAttributes("callout", { kind: k }).run()}>
            <span aria-hidden style={{ color: CALLOUT_KINDS[k].line }}>{CALLOUT_KINDS[k].mark}</span>{t(`callout.kinds.${k}`)}
          </TBtn>
        ))}
        <Sep />
        <TBtn label={t("calloutBar.remove")} danger onClick={() => c().lift("callout").run()}><Trash2 size={16} aria-hidden />{t("calloutBar.removeShort")}</TBtn>
      </div>
    )}
    {/* 표 도구 — 커서가 표 안에 있을 때만 툴바 아래 둘째 줄. 툴바와 함께 위에 붙어 있다 */}
    {s.table && (
      <div role="toolbar" aria-label={t("tableBar.label")} className="flex flex-wrap items-center gap-0.5 border-b border-slate-200 bg-slate-50 px-2 py-1">
        <span className="flex items-center gap-1 px-1.5 text-xs font-semibold text-slate-500"><Table2 size={14} aria-hidden />{t("tableBar.label")}</span>
        <Sep />
        <TBtn label={t("tableBar.rowAbove")} onClick={() => c().addRowBefore().run()}><BetweenHorizontalStart size={16} aria-hidden />{t("tableBar.rowAboveShort")}</TBtn>
        <TBtn label={t("tableBar.rowBelow")} onClick={() => c().addRowAfter().run()}><BetweenHorizontalEnd size={16} aria-hidden />{t("tableBar.rowBelowShort")}</TBtn>
        <TBtn label={t("tableBar.colLeft")} onClick={() => c().addColumnBefore().run()}><BetweenVerticalStart size={16} aria-hidden />{t("tableBar.colLeftShort")}</TBtn>
        <TBtn label={t("tableBar.colRight")} onClick={() => c().addColumnAfter().run()}><BetweenVerticalEnd size={16} aria-hidden />{t("tableBar.colRightShort")}</TBtn>
        <Sep />
        <TBtn label={t("tableBar.deleteRow")} onClick={() => c().deleteRow().run()}><Rows3 size={16} aria-hidden />{t("tableBar.deleteRowShort")}</TBtn>
        <TBtn label={t("tableBar.deleteCol")} onClick={() => c().deleteColumn().run()}><Columns3 size={16} aria-hidden />{t("tableBar.deleteColShort")}</TBtn>
        <Sep />
        <TBtn label={s.canMerge ? t("tableBar.merge") : t("tableBar.mergeHint")} disabled={!s.canMerge} onClick={() => c().mergeCells().run()}>
          <TableCellsMerge size={16} aria-hidden />{t("tableBar.mergeShort")}
        </TBtn>
        <TBtn label={s.canSplit ? t("tableBar.split") : t("tableBar.splitHint")} disabled={!s.canSplit} onClick={() => c().splitCell().run()}>
          <TableCellsSplit size={16} aria-hidden />{t("tableBar.splitShort")}
        </TBtn>
        <Sep />
        {/* 고른 칸(안 골랐으면 커서 칸)을 머리글로 켜고 끈다 — 원하는 행 · 열 어디든. 위 + 왼쪽 머리글도 된다 */}
        <TBtn label={t("tableBar.header")} active={s.header} onClick={() => toggleHeaderSelection(editor)}><PanelTop size={16} aria-hidden />{t("tableBar.headerShort")}</TBtn>
        <TBtn label={t("tableBar.borderless")} active={s.borderless} onClick={() => c().updateAttributes("table", { borderless: s.borderless ? null : true }).run()}><Grid2x2X size={16} aria-hidden />{t("tableBar.borderlessShort")}</TBtn>
        <TBtn label={t("tableBar.deleteTable")} danger onClick={() => c().deleteTable().run()}><Trash2 size={16} aria-hidden />{t("tableBar.deleteTable")}</TBtn>
      </div>
    )}
    </>
  );
}

/** 표 도구 단추 — 아이콘 + 짧은 글자 */
function TBtn({
  label,
  active,
  disabled,
  danger,
  onClick,
  children,
}: {
  label: string;
  active?: boolean;
  disabled?: boolean;
  danger?: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      title={label}
      aria-label={label}
      aria-pressed={active}
      disabled={disabled}
      onMouseDown={(e) => e.preventDefault()}
      onClick={onClick}
      className={`flex h-7 items-center gap-1 rounded px-2 text-xs ${
        active ? "bg-blue-100 text-blue-900" : danger ? "text-red-700 hover:bg-red-50" : "text-slate-700 hover:bg-white"
      } disabled:opacity-30 disabled:hover:bg-transparent`}
    >
      {children}
    </button>
  );
}
