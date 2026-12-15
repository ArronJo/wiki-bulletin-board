import Image from "@tiptap/extension-image";
import type { NodeViewRendererProps } from "@tiptap/core";
import type { Node as PMNode } from "@tiptap/pm/model";
import { NodeSelection, Plugin, PluginKey } from "@tiptap/pm/state";
import type { EditorView } from "@tiptap/pm/view";
import { borderColor, borderWidth, imageBorder } from "@/lib/imageBorder";
import { isExternalImageUrl } from "@/lib/imageRow";
import { clientMessages } from "@/lib/api";

// 이미지 + 아래 설명글 (FR-143). 설명글은 이미지 노드의 caption 속성(평문)이다 — 서식 없음, 서버가 글자 수를 다시 거른다.
// 화면은 <figure><이미지/><figcaption/></figure>. 편집 화면의 크기 조절(Tiptap ResizableNodeView)은 그대로 안에 넣는다.
// 편집 화면: 이미지를 누르면 바로 아래에 설명 입력란이 열린다. Enter · 바깥 클릭이면 넣고, Esc 면 되돌린다.

/** 설명글 글자 수 — 서버 값(backend/app/policy.py IMAGE_CAPTION_MAX_CHARS)의 안내용 사본. 판정은 서버가 한다 */
export const CAPTION_MAX = 300;

// 마우스를 누르고 있는 동안에는 설명 입력란을 닫지 않는다. 닫으면 아래 내용이 위로 밀려 누른 자리가 다른 이미지가 된다
let pressed = false;
const afterPress = new Set<() => void>();
function release() {
  if (!pressed) return;
  pressed = false;
  // 편집기가 mouseup 을 다 처리한 뒤에 닫는다
  setTimeout(() => {
    const waiting = [...afterPress];
    afterPress.clear();
    waiting.forEach((paint) => paint());
  });
}
function hold() {
  pressed = true;
  window.addEventListener("mouseup", release, { capture: true, once: true });
  window.addEventListener("dragend", release, { capture: true, once: true });
  window.addEventListener("blur", release, { once: true });
}

/** 누른 이미지를 그 순간 고른다. 편집기 기본 동작은 뗄 때 고르는데, 누르는 사이 4px 넘게 움직이면 클릭으로 치지 않아 선택이 빠진다 */
function selectPressedImage(view: EditorView, event: MouseEvent) {
  if (!view.editable || event.button !== 0) return false;
  hold();
  if (event.shiftKey || event.ctrlKey || event.metaKey || event.altKey) return false;
  const target = event.target;
  if (!(target instanceof HTMLImageElement)) return false;
  const figure = target.closest("figure.wiki-figure");
  if (!figure || !view.dom.contains(figure)) return false;
  view.focus(); // 다른 이미지의 설명 입력 중이면 여기서 그 내용이 먼저 들어간다
  const inner = view.posAtDOM(figure, 0);
  const pos = [inner, inner - 1].find((p) => p >= 0 && view.state.doc.nodeAt(p)?.type.name === "image");
  if (pos === undefined) return false;
  const sel = view.state.selection;
  if (!(sel instanceof NodeSelection && sel.from === pos)) view.dispatch(view.state.tr.setSelection(NodeSelection.create(view.state.doc, pos)));
  return false; // 끌어서 옮기기는 편집기 기본 동작에 맡긴다
}

export const CaptionedImage = Image.extend({
  addProseMirrorPlugins() {
    return [
      ...(this.parent?.() ?? []),
      new Plugin({ key: new PluginKey("imagePressSelect"), props: { handleDOMEvents: { mousedown: selectPressedImage } } }),
    ];
  },

  addAttributes() {
    return {
      ...this.parent?.(),
      caption: {
        default: null,
        parseHTML: (el: HTMLElement) => el.getAttribute("data-caption"),
        // <img> 에는 그리지 않는다 — 설명은 figcaption 으로 따로 보인다
        renderHTML: () => ({}),
      },
      // 테두리 (FR-152). 내보내기 HTML 은 이 style 로 그린다. 화면은 아래 paint 가 그린다
      borderColor: {
        default: null,
        parseHTML: (el: HTMLElement) => borderColor(el.getAttribute("data-border-color")),
        renderHTML: (attrs: Record<string, unknown>) => {
          const b = imageBorder(attrs);
          return b ? { "data-border-color": attrs.borderColor, "data-border-width": b.px, style: `border:${b.px}px solid ${b.hex}` } : {};
        },
      },
      // 정렬 (FR-154). 값이 없으면 가운데. 줄(imageRow) 안의 이미지는 줄이 정렬한다
      imageAlign: {
        default: null,
        parseHTML: (el: HTMLElement) => {
          const v = el.getAttribute("data-image-align");
          return v === "left" || v === "center" || v === "right" ? v : null;
        },
        renderHTML: (attrs: Record<string, unknown>) => (attrs.imageAlign ? { "data-image-align": attrs.imageAlign } : {}),
      },
      borderWidth: {
        default: null,
        parseHTML: (el: HTMLElement) => (el.hasAttribute("data-border-width") ? borderWidth(el.getAttribute("data-border-width")) : null),
        renderHTML: () => ({}),
      },
    };
  },

  addNodeView() {
    const inner = this.parent?.();
    const imageOptions = this.options;
    return (props: NodeViewRendererProps) => {
      const view = inner ? inner(props) : null;
      const { editor, getPos } = props;
      let node = props.node;

      const figure = document.createElement("figure");
      figure.className = "wiki-figure";
      let plainImg: HTMLImageElement | null = null;
      if (view && "dom" in view && view.dom) {
        figure.append(view.dom as HTMLElement);
      } else {
        // 보기 화면 (크기 조절 없음)
        plainImg = document.createElement("img");
        figure.append(plainImg);
      }
      const caption = document.createElement("figcaption");
      figure.append(caption);
      // 못 불러온 이미지(삭제된 파일은 410, FR-167)는 자리표시로 — globals.css .wiki-image-missing.
      // error · load 는 거품이 안 올라오므로 잡는 단계(capture)에서 듣는다. 편집 화면의 크기 조절 틀 안 <img> 도 잡힌다
      figure.addEventListener("error", (e) => {
        if (e.target instanceof HTMLImageElement) figure.classList.add("wiki-image-missing");
      }, true);
      figure.addEventListener("load", (e) => {
        if (e.target instanceof HTMLImageElement) figure.classList.remove("wiki-image-missing");
      }, true);

      // 설명 입력란 (편집 화면만). 이미지를 고르거나 입력 중일 때만 보인다
      const input = document.createElement("input");
      input.type = "text";
      input.className = "wiki-caption-input";
      input.maxLength = CAPTION_MAX;
      const m = clientMessages().editor.caption;
      input.placeholder = m.placeholder;
      input.setAttribute("aria-label", m.label);
      // 입력 중에만 보이는 안내 · 글자 수
      const hint = document.createElement("div");
      hint.className = "wiki-caption-hint";
      const keys = document.createElement("span");
      keys.textContent = m.keys;
      const count = document.createElement("span");
      hint.append(keys, count);
      const box = document.createElement("div");
      box.className = "wiki-caption-edit";
      box.hidden = true;
      box.append(input, hint);
      figure.append(box);
      const paintCount = () => {
        count.textContent = `${input.value.length} / ${CAPTION_MAX}`;
      };
      input.addEventListener("input", paintCount);

      let selected = false;
      let editing = false;
      const current = () => ((node.attrs.caption as string | null) ?? "");

      const paint = () => {
        if (plainImg) {
          const a = node.attrs as { src?: string; alt?: string; title?: string; width?: number };
          // 주소보다 먼저 — 외부 이미지 요청에 위키 주소(Referer)가 실리지 않게 한다 (FR-150)
          Object.entries(imageOptions.HTMLAttributes ?? {}).forEach(([k, v]) => v != null && plainImg!.setAttribute(k, String(v)));
          // 외부 이미지가 꺼져 있으면 주소를 넣지 않는다 — 브라우저가 접속하지 않게 (FR-150-1). 서버 설정은 <html> 에 있다
          const off = isExternalImageUrl(a.src ?? "") && document.documentElement.dataset.externalImage === "off";
          figure.classList.toggle("wiki-image-blocked", off);
          if (off) plainImg.removeAttribute("src");
          else if (plainImg.getAttribute("src") !== (a.src ?? "")) plainImg.src = a.src ?? "";
          if (a.alt) plainImg.alt = a.alt;
          else plainImg.removeAttribute("alt");
          if (a.title) plainImg.title = a.title;
          if (a.width) plainImg.style.width = `${a.width}px`;
          else plainImg.style.removeProperty("width");
        }
        // 편집 화면은 크기 조절 틀이 주소를 넣는다 — CSP 가 접속을 막고, 여기서는 자리표시만 한다
        if (!plainImg) figure.classList.toggle("wiki-image-blocked", isExternalImageUrl(String(node.attrs.src ?? "")) && document.documentElement.dataset.externalImage === "off");
        if (node.attrs.imageAlign) figure.dataset.align = String(node.attrs.imageAlign);
        else delete figure.dataset.align;
        // 편집 화면의 이미지는 크기 조절 틀 안에 있다
        const shown = plainImg ?? figure.querySelector("img");
        const border = imageBorder(node.attrs);
        if (shown) {
          if (border) shown.style.border = `${border.px}px solid ${border.hex}`;
          else shown.style.removeProperty("border");
          // 크기 조절 틀은 속성이 바뀌면 <img style> 을 다시 써서 폭을 잃는다. 끄는 중에는 틀이 정한 폭을 건드리지 않는다
          if (!shown.style.width && node.attrs.width) shown.style.width = `${node.attrs.width}px`;
        }
        const text = current();
        const showInput = editor.isEditable && (selected || editing);
        if (!showInput && !box.hidden && pressed) {
          afterPress.add(paint);
          return;
        }
        caption.textContent = text;
        caption.hidden = !text || showInput;
        box.hidden = !showInput;
        // 입력 중에는 덮어쓰지 않는다 (공동 편집자가 그사이 바꿔도 내 입력을 지우지 않는다)
        if (!editing) input.value = text;
        paintCount();
      };

      const commit = () => {
        const next = input.value.replace(/\s+/g, " ").trim() || null;
        const pos = getPos();
        if (!editor.isEditable || typeof pos !== "number" || next === (node.attrs.caption ?? null)) return;
        editor.view.dispatch(editor.view.state.tr.setNodeAttribute(pos, "caption", next));
      };

      input.addEventListener("focus", () => {
        editing = true;
      });
      input.addEventListener("blur", () => {
        editing = false;
        commit();
        paint();
      });
      input.addEventListener("keydown", (e) => {
        if (e.isComposing) return; // 한글 조합 중 Enter 는 글자 확정이다
        if (e.key === "Enter") {
          e.preventDefault();
          input.blur(); // blur 가 넣는다
          editor.commands.focus();
        } else if (e.key === "Escape") {
          e.preventDefault();
          input.value = current();
          input.blur();
          editor.commands.focus();
        }
      });
      // 보이는 설명글을 누르면 바로 입력란으로
      caption.addEventListener("mousedown", (e) => {
        if (!editor.isEditable) return;
        e.preventDefault();
        const pos = getPos();
        if (typeof pos === "number") editor.commands.setNodeSelection(pos);
        requestAnimationFrame(() => input.focus());
      });

      paint();

      return {
        dom: figure,
        update: (n: PMNode, decorations: readonly unknown[], innerDecorations: unknown) => {
          if (n.type !== node.type) return false;
          if (view?.update && !(view.update as (...a: unknown[]) => boolean)(n, decorations, innerDecorations)) return false;
          node = n;
          paint();
          return true;
        },
        // selectNode 를 두면 ProseMirror 가 선택 표시 class 를 붙이지 않는다 — 직접 붙인다
        selectNode: () => {
          selected = true;
          figure.classList.add("ProseMirror-selectednode");
          paint();
        },
        deselectNode: () => {
          selected = false;
          figure.classList.remove("ProseMirror-selectednode");
          paint();
        },
        // 입력란 안의 키 · 마우스 · 붙여넣기는 편집기가 아니라 입력란이 처리한다 (Backspace 로 이미지가 지워지지 않게)
        stopEvent: (e: Event) => box.contains(e.target as Node) || e.target === caption,
        destroy: () => {
          afterPress.delete(paint);
          view?.destroy?.();
        },
        // 이 노드는 안에 편집 내용이 없다 (이미지 · 설명글 모두 속성으로만 바뀐다). ProseMirror 기본값
        // (contentDOM 없음 → selection 외 변경 무시)과 같게 둔다. false 를 돌려주면 크기 조절 중 <img style>
        // 변경을 편집으로 보고 노드를 다시 그려, 끌어도 폭이 원래대로 돌아간다
        ignoreMutation: (m: { type: string; target: Node }) => m.type !== "selection" || box.contains(m.target),
      };
    };
  },
});
