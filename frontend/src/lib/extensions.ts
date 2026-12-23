import { Extension } from "@tiptap/core";
import StarterKit from "@tiptap/starter-kit";
import { CaptionedImage } from "@/lib/captionedImage";
import { TableKit } from "@tiptap/extension-table";
import { Color, FontSize, TextStyle } from "@tiptap/extension-text-style";
import Highlight from "@tiptap/extension-highlight";
import TextAlign from "@tiptap/extension-text-align";
import Collaboration from "@tiptap/extension-collaboration";
import CollaborationCaret from "@tiptap/extension-collaboration-caret";
import type { HocuspocusProvider } from "@hocuspocus/provider";
import { ChildPages } from "@/components/ChildPagesBlock";
import { FileAttachment } from "@/components/FileAttachmentBlock";
import { LinkCard, LinkInline } from "@/components/LinkCardBlock";
import { GoogleMap } from "@/components/MapBlock";
import { ImageRow } from "@/lib/imageRow";
import { Callout } from "@/lib/callout";
import { DraftImageGuard } from "@/lib/draftImageGuard";
import { TEXT_ALIGNS } from "@/lib/textFormat";
import { TABLE_MIN_COL, TableFrameView, TableResize } from "@/lib/tableResize";

// 보기 · 편집이 같은 확장을 쓴다. 허용 요소는 서버 검사(backend/app/content.py)와 맞춘다.
// 화면 쪽 제한은 안내일 뿐이다 — 서버가 다시 거른다 (NFR-05).

/** http · https · 위키 내부 경로(/로 시작, //는 제외)만 */
export function isAllowedHref(url: unknown): boolean {
  // 글자만 — 공동 초안에 숫자 · 객체를 넣으면 .trim() 이 던져 다른 편집자의 편집기가 멈췄다 (6차 F20)
  if (typeof url !== "string") return false;
  const u = url.trim();
  if (/^https?:\/\//i.test(u)) return true;
  return u.startsWith("/") && !u.startsWith("//") && !u.startsWith("/\\");
}

/** 테두리 없는 표 (FR-174). 켠 표에만 표시를 남긴다 — 모양은 globals.css · lib/pageExport.ts */
const TableBorderless = Extension.create({
  name: "tableBorderless",
  addGlobalAttributes() {
    return [{
      types: ["table"],
      attributes: {
        borderless: {
          default: null,
          parseHTML: (el: HTMLElement) => (el.hasAttribute("data-borderless") ? true : null),
          renderHTML: (attrs: Record<string, unknown>) => (attrs.borderless === true ? { "data-borderless": "" } : {}),
        },
      },
    }];
  },
});

/** 공동 편집 (FR-21-2): 같은 페이지를 연 화면끼리 Yjs 문서를 나눠 쓴다 */
export type CollabOptions = { provider: HocuspocusProvider; user: { name: string; color: string } };

/** pageId: 이 본문이 속한 페이지. 하위 페이지 목록 블록이 쓴다 */
export function wikiExtensions({ pageId = null, collab }: { pageId?: number | null; collab?: CollabOptions } = {}) {
  return [
    StarterKit.configure({
      // 공동 편집은 자기 되돌리기 이력을 쓴다 — StarterKit 것과 함께 켜면 충돌한다 (Tiptap Collaboration 문서)
      ...(collab ? { undoRedo: false as const } : {}),
      heading: { levels: [1, 2, 3] },
      link: {
        // 클릭 이동은 RichContent 가 직접 처리한다 (내부 링크는 같은 창, 외부는 새 창)
        openOnClick: false,
        autolink: true,
        defaultProtocol: "https",
        isAllowedUri: (url) => isAllowedHref(url),
        HTMLAttributes: { rel: "noopener noreferrer nofollow", class: null },
      },
    }),
    // 이미지 가로 크기 조절 — 좌우 손잡이로만 잡고 세로는 비율대로 따라온다. 편집 화면에서만 켠다
    // (Tiptap 은 읽기 전용이면 손잡이를 떼지만 처음 그릴 때는 붙어 있어 보기 화면에도 보였다).
    // 서버는 width 만 저장하고 height 는 버린다 (backend/app/content.py) — 높이는 화면이 비율로 계산한다
    CaptionedImage.configure({
      inline: false,
      allowBase64: false,
      HTMLAttributes: { referrerpolicy: "no-referrer" }, // 외부 이미지 요청에 위키 주소가 실리지 않게 한다 (FR-150)
      resize: collab ? { enabled: true, directions: ["left", "right"], minWidth: 48, alwaysPreserveAspectRatio: true } : false,
    }),
    ImageRow,
    // 표 크기 조절은 lib/tableResize.ts (편집 화면만). 보기 화면은 저장된 colwidth 대로 그린다
    TableKit.configure({ table: { resizable: false, cellMinWidth: TABLE_MIN_COL, ...(collab ? { View: TableFrameView } : {}) } }),
    TableBorderless,
    ...(collab ? [TableResize] : []),
    ChildPages.configure({ pageId }),
    FileAttachment.configure({ pageId }), // 첨부 파일 칸 — 내려받을 때 이 페이지의 파일 목록에서 찾는다
    LinkCard,
    LinkInline,
    GoogleMap,
    Callout,
    // 글자색 · 크기 · 형광펜 · 문단 정렬 (FR-155). 허용 값은 서버가 다시 거른다
    TextStyle,
    Color,
    FontSize,
    Highlight.configure({ multicolor: true }),
    TextAlign.configure({ types: ["heading", "paragraph"], alignments: [...TEXT_ALIGNS], defaultAlignment: null }),
    ...(collab
      ? [
          Collaboration.configure({ document: collab.provider.document }),
          DraftImageGuard, // 초안으로 들어온 이미지 주소도 저장 본문과 같은 규칙으로 (보안 점검 F31)
          CollaborationCaret.configure({ provider: collab.provider, user: collab.user }),
        ]
      : []),
  ];
}
