"use client";

import { mergeAttributes, Node, NodeViewWrapper, ReactNodeViewRenderer, type ReactNodeViewProps } from "@tiptap/react";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";
import { useEffect, useState } from "react";
import { ExternalLink } from "lucide-react";
import { useTranslations } from "next-intl";
import { api } from "@/lib/api";

// 링크 미리보기 카드 (FR-144, docs/design/06 §4-4). 본문에는 주소만 저장한다.
// 제목 · 설명 · 대표 이미지는 그릴 때마다 서버(/api/link-preview)에 묻는다 — 서버가 캐시하고, 외부 접속은 서버만 한다.
// 시스템 설정에서 꺼져 있거나 가져오지 못하면 주소만 보이는 카드가 된다.

type Preview = { url: string; ok: boolean; title: string | null; description: string | null; site_name: string | null; host: string | null; image: string | null };

/** 'www.airbnb.co.kr/rooms/24712654' 처럼 호스트 + 경로만 */
function shortUrl(href: string): string {
  try {
    const u = new URL(href);
    return u.hostname + (u.pathname === "/" ? "" : u.pathname);
  } catch {
    return href;
  }
}

function hostOf(href: string): string {
  try {
    return new URL(href).hostname;
  } catch {
    return href;
  }
}

/** 지금 화면의 페이지 번호(/pages/{id} · /pages/{id}/edit)와 편집 화면인지. 서버는 페이지 번호가 있어야 저장된 미리보기를 주고
 *  (그 페이지를 볼 수 있고 본문에 그 주소가 있을 때만, 보안 점검 2차 F16), 편집 화면이면서 편집 권한이 있을 때만 밖에 나가
 *  새로 가져온다 — 보기만 하는 사람의 이름 · 횟수로 가져오지 않게 (보안 점검 F36) */
function pageContext(editable: boolean): { pageId: string; edit: boolean; version: string | null } | null {
  if (typeof window === "undefined") return null;
  const m = /^\/pages\/(\d+)(\/edit)?(?:\/history\/(\d+))?(?:\/|$)/.exec(window.location.pathname);
  // 예전 판 보기 화면이면 판 번호도 보낸다 — 서버는 그 판 하나에서만 주소를 찾는다 (6차 F9)
  return m ? { pageId: m[1], edit: editable && !!m[2], version: m[3] ?? null } : null;
}

/** 링크 미리보기 한 건. 카드 · 인라인이 같이 쓴다. 꺼짐 · 실패면 p=null (주소만 보인다) */
function useLinkPreview(href: string, editable: boolean): { loading: boolean; p: Preview | null } {
  // 어느 주소의 결과인지 함께 둔다 — 주소가 바뀌면 결과가 올 때까지 '불러오는 중'
  const [got, setGot] = useState<{ href: string; p: Preview | null } | null>(null);
  useEffect(() => {
    let alive = true;
    const ctx = pageContext(editable);
    const q = `url=${encodeURIComponent(href)}${ctx ? `&page_id=${ctx.pageId}${ctx.edit ? "&mode=edit" : ""}${ctx.version ? `&version_no=${ctx.version}` : ""}` : ""}`;
    api<Preview>(`/api/link-preview?${q}`, { redirectOnAuth: false })
      .then((v) => alive && setGot({ href, p: v }))
      .catch(() => alive && setGot({ href, p: null }));
    return () => {
      alive = false;
    };
  }, [href, editable]);
  const loading = got?.href !== href;
  return { loading, p: loading ? null : got.p };
}

function LinkCardView({ node, editor, selected }: ReactNodeViewProps) {
  const t = useTranslations("editor.linkCard");
  const href = String(node.attrs.href ?? "");
  const { loading, p } = useLinkPreview(href, editor.isEditable);
  const host = p?.site_name || p?.host || hostOf(href);
  const title = p?.ok ? p.title : null;
  const body = (
    <span className="flex min-w-0 items-stretch">
      {p?.ok && p.image && (
        // eslint-disable-next-line @next/next/no-img-element -- 서버가 다시 그린 축소본 (/api/link-previews/…)
        <img src={p.image} alt="" className="h-24 w-36 shrink-0 object-cover sm:w-44" />
      )}
      <span className="flex min-w-0 flex-1 flex-col justify-center gap-0.5 px-4 py-3">
        <span className="flex items-center gap-1.5 text-xs text-slate-500">
          <ExternalLink size={12} strokeWidth={2.25} aria-hidden />
          <span className="truncate">{host}</span>
        </span>
        <span className="line-clamp-1 text-sm font-semibold text-slate-900">{loading ? t("loading") : title || href}</span>
        {p?.ok && p.description && <span className="line-clamp-2 text-xs leading-relaxed text-slate-600">{p.description}</span>}
      </span>
    </span>
  );

  const cls = `link-card not-prose my-3 block overflow-hidden rounded-lg border bg-white no-underline ${selected ? "border-blue-600 ring-2 ring-blue-600/20" : "border-slate-200 hover:border-slate-300 hover:bg-slate-50"}`;
  return (
    <NodeViewWrapper data-link-card="" contentEditable={false}>
      {/* 편집 중에는 링크로 만들지 않는다 — 누르면 편집 화면을 떠난다. 보기 화면의 이동은 RichContent 가 새 창으로 연다 */}
      {editor.isEditable ? (
        <div className={cls} title={href}>{body}</div>
      ) : (
        <a href={href} className={cls} title={href} rel="noopener noreferrer nofollow">
          {body}
        </a>
      )}
    </NodeViewWrapper>
  );
}

export const LinkCard = Node.create({
  name: "linkCard",
  group: "block",
  atom: true,
  selectable: true,
  draggable: true,
  addAttributes() {
    return { href: { default: null, parseHTML: (el) => el.getAttribute("data-href") } };
  },
  parseHTML() {
    return [{ tag: "div[data-link-card]" }];
  },
  renderHTML({ node, HTMLAttributes }) {
    return ["div", mergeAttributes(HTMLAttributes, { "data-link-card": "", "data-href": node.attrs.href }), ["a", { href: node.attrs.href }, node.attrs.href]];
  },
  addNodeView() {
    return ReactNodeViewRenderer(LinkCardView);
  },
  // 빈 목록 항목에 카드만 있으면 그 항목(li)에 card-only 표시를 붙인다 — 화면이 빈 글줄을 숨기고 글머리표를
  // 카드 첫 줄에 맞춘다 (globals.css). CSS 만으로는 못 고른다 (:has 안에 :has 를 쓸 수 없다)
  addProseMirrorPlugins() {
    return [
      new Plugin({
        key: new PluginKey("linkCardInList"),
        props: {
          decorations(state) {
            const decos: Decoration[] = [];
            state.doc.descendants((node, pos) => {
              if (node.type.name !== "listItem") return true;
              const first = node.firstChild;
              const second = node.childCount > 1 ? node.child(1) : null;
              if (first?.type.name === "paragraph" && first.content.size === 0 && second?.type.name === "linkCard") {
                decos.push(Decoration.node(pos, pos + node.nodeSize, { class: "li-card-only" }));
              }
              return true;
            });
            return DecorationSet.create(state.doc, decos);
          },
        },
      }),
    ];
  },
});

/** 인라인 링크에 보이는 제목 글자 수 — 화면 표시용 */
const INLINE_TITLE_MAX = 80;

// 인라인 링크 (FR-144-1) — 글줄 안에 아이콘 + OG 제목으로. 목록 · 문장 안에 그대로 둘 수 있다
function LinkInlineView({ node, editor, selected }: ReactNodeViewProps) {
  const href = String(node.attrs.href ?? "");
  const { loading, p } = useLinkPreview(href, editor.isEditable);
  // 제목을 못 가져오면 주소 대신 '호스트/경로' 만 (? 뒤 검색 조건은 길기만 하다)
  const full = (p?.ok && p.title) || shortUrl(href);
  // 글줄 안에 끼는 글자로 그린다 — 덩어리(inline-flex)로 그리면 길 때 통째로 다음 줄로 내려간다.
  // 이제 긴 제목은 보통 글처럼 이어지다 줄이 바뀐다. 너무 긴 제목은 앞부분만 (전체는 마우스를 올리면)
  const label = full.length > INLINE_TITLE_MAX ? `${full.slice(0, INLINE_TITLE_MAX - 1)}…` : full;
  const cls = `link-inline rounded px-1 text-[0.95em] no-underline [box-decoration-break:clone] [-webkit-box-decoration-break:clone] ${
    selected ? "bg-blue-100 ring-2 ring-blue-600/30" : "bg-slate-100 hover:bg-slate-200"
  }`;
  const body = (
    <>
      <ExternalLink size={12} strokeWidth={2.25} aria-hidden className="mr-1 inline-block align-[-0.1em] text-slate-500" />
      <span className="text-blue-800 [overflow-wrap:anywhere]">{label}</span>
    </>
  );
  return (
    <NodeViewWrapper as="span" data-link-inline="" contentEditable={false}>
      {editor.isEditable ? (
        <span className={cls} title={`${full}\n${href}`}>{body}</span>
      ) : (
        <a href={href} className={cls} title={`${full}\n${href}`} rel="noopener noreferrer nofollow">{body}</a>
      )}
    </NodeViewWrapper>
  );
}

export const LinkInline = Node.create({
  name: "linkInline",
  group: "inline",
  inline: true,
  atom: true,
  selectable: true,
  draggable: true,
  addAttributes() {
    return { href: { default: null, parseHTML: (el) => el.getAttribute("data-href") } };
  },
  parseHTML() {
    return [{ tag: "span[data-link-inline]" }];
  },
  renderHTML({ node, HTMLAttributes }) {
    return ["span", mergeAttributes(HTMLAttributes, { "data-link-inline": "", "data-href": node.attrs.href }), ["a", { href: node.attrs.href }, node.attrs.href]];
  },
  addNodeView() {
    return ReactNodeViewRenderer(LinkInlineView, { as: "span" });
  },
});
