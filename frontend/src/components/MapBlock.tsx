"use client";

import { mergeAttributes, Node, NodeViewWrapper, ReactNodeViewRenderer, type ReactNodeViewProps } from "@tiptap/react";
import { ExternalLink, MapPin } from "lucide-react";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { clientMessages } from "@/lib/api";

// 구글 지도 블록. 본문에는 검색어(q) · 확대 수준(zoom)만 저장한다 — 서버가 다시 거른다 (backend/app/content.py googleMap).
// 지도 주소는 저장값으로 만들지 않고 아래 고정 형식으로만 만든다 (임의 iframe 주소가 본문에 들어갈 수 없다).
// 키 없이 쓰는 임베드 주소: maps.google.com/maps?q=…&output=embed → 301 → www.google.com/maps/embed (200, X-Frame-Options 없음).
// 2026-11-20 curl 실측. Google 이 공식 문서로 보장하는 형식은 아니다 (공식 Embed API 는 키가 필요하다).
// 인터넷이 막힌 망에서는 지도가 빈 칸으로 보인다 — 그때는 캡처한 지도 이미지를 올린다(image 속성). 같은 카드에 지도 대신 그 이미지가 보인다.

export const MAP_QUERY_MAX = 200; // 서버 값(backend/app/policy.py MAP_QUERY_MAX_CHARS)의 안내용 사본
export const MAP_ZOOM_DEFAULT = 15;

export function mapEmbedUrl(q: string, zoom: number): string {
  return `https://maps.google.com/maps?q=${encodeURIComponent(q)}&z=${zoom}&hl=ko&output=embed`;
}

/** 구글 지도 앱 · 웹에서 여는 주소 (Google Maps URLs 의 search 형식) */
export function mapOpenUrl(q: string): string {
  return `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(q)}`;
}

/**
 * 입력값 → 검색어 · 확대 수준. 장소 이름 · 주소는 그대로, 구글 지도 주소를 붙여 넣으면
 * '/@위도,경도,15z' 또는 '/place/이름' 또는 ?q= 에서 뽑는다. 짧은 주소(maps.app.goo.gl)는 따라가 볼 수 없어 막는다.
 * 오류는 문구 열쇠로 돌려준다 (messages/{ko,en}/editor.json map.errors) — 화면이 지금 언어로 바꾼다
 */
export type MapInputError = "empty" | "badUrl" | "shortUrl" | "notGoogle" | "notFound";
export function parseMapInput(raw: string): { q: string; zoom?: number } | { error: MapInputError } {
  const text = raw.trim();
  if (!text) return { error: "empty" };
  if (!/^https?:\/\//i.test(text)) return { q: text.replace(/\s+/g, " ").slice(0, MAP_QUERY_MAX) };
  let u: URL;
  try {
    u = new URL(text);
  } catch {
    return { error: "badUrl" };
  }
  if (/(^|\.)goo\.gl$/i.test(u.hostname)) return { error: "shortUrl" };
  if (!/(^|\.)google\.[a-z.]+$/i.test(u.hostname)) return { error: "notGoogle" };
  const at = u.pathname.match(/@(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)(?:,(\d+(?:\.\d+)?)z)?/);
  const place = u.pathname.match(/\/place\/([^/]+)/);
  const param = u.searchParams.get("q") ?? u.searchParams.get("query");
  const zoom = at?.[3] ? Math.min(21, Math.max(1, Math.round(Number(at[3])))) : undefined;
  if (place) return { q: decodeURIComponent(place[1].replace(/\+/g, " ")).slice(0, MAP_QUERY_MAX), zoom };
  if (param) return { q: param.trim().slice(0, MAP_QUERY_MAX), zoom };
  if (at) return { q: `${at[1]},${at[2]}`, zoom };
  return { error: "notFound" };
}

/** 지도 화면 (iframe). 편집 · 미리보기 · 보기가 같이 쓴다 */
export function MapFrame({ q, zoom }: { q: string; zoom: number }) {
  const t = useTranslations("editor.map");
  return (
    <iframe
      src={mapEmbedUrl(q, zoom)}
      title={t("label", { q })}
      loading="lazy"
      referrerPolicy="strict-origin-when-cross-origin"
      sandbox="allow-scripts allow-same-origin allow-popups allow-popups-to-escape-sandbox"
      className="block h-80 w-full border-0 bg-slate-100"
    />
  );
}

function MapView({ node, editor, selected }: ReactNodeViewProps) {
  const q = String(node.attrs.q ?? "");
  const zoom = Number(node.attrs.zoom ?? MAP_ZOOM_DEFAULT);
  const image = (node.attrs.image as string | null) ?? null;
  // 글자일 때만 — 공동 초안에 객체를 넣으면 React 가 그리다 던져 편집 화면 전체가 내려갔다 (6차 F12)
  const address = typeof node.attrs.address === "string" ? node.attrs.address : null;
  const editable = editor.isEditable;
  const t = useTranslations("editor.map");
  const [broken, setBroken] = useState<string | null>(null); // 못 불러온 캡처 주소 (삭제된 파일은 410, FR-167)
  return (
    <NodeViewWrapper data-google-map="" contentEditable={false}>
      <div className={`not-prose my-3 overflow-hidden rounded-lg border bg-white ${selected ? "border-blue-600 ring-2 ring-blue-600/20" : "border-slate-200"}`}>
        <div className="relative">
          {image && broken === image ? (
            <div className="px-6 py-5 text-center text-sm text-slate-500">{t("imageMissing")}</div>
          ) : image ? (
            // eslint-disable-next-line @next/next/no-img-element -- 위키에 올린 캡처 이미지 (/api/images/…)
            <img src={image} alt={t("label", { q })} onError={() => setBroken(image)} className="block h-auto w-full" />
          ) : (
            <MapFrame q={q} zoom={zoom} />
          )}
          {/* 편집 중에는 지도가 마우스를 먹지 않게 덮는다 — 눌러서 블록을 고르고, 툴바의 '지도' 로 고친다 */}
          {editable && <div className="absolute inset-0 cursor-pointer" data-drag-handle="" title={t("blockHint")} />}
        </div>
        <div className="flex items-start gap-1.5 border-t border-slate-200 px-3 py-2 text-sm text-slate-700">
          <MapPin size={14} strokeWidth={2.25} aria-hidden className="mt-[3px] shrink-0 text-slate-500" />
          <span className="min-w-0 flex-1">
            <span className="block truncate font-medium text-slate-800">{q}</span>
            {/* 주소 — 진한 회색 (이미지 설명과 같은 #334155) */}
            {address && <span className="block text-[13px] leading-snug text-[#334155]">{address}</span>}
          </span>
          {/* 링크가 스스로 새 탭을 연다 — 편집기(ProseMirror)의 클릭 · 선택 처리나 보기 화면의 링크 가로채기(RichContent)를
              거치지 않게 mousedown · click 을 여기서 끝낸다. 편집 화면에서도 보인다 */}
          <a
            href={mapOpenUrl(q)}
            target="_blank"
            rel="noopener noreferrer"
            contentEditable={false}
            onMouseDown={(e) => e.stopPropagation()}
            onClick={(e) => {
              e.preventDefault();
              e.stopPropagation();
              window.open(mapOpenUrl(q), "_blank", "noopener,noreferrer");
            }}
            className="flex shrink-0 items-center gap-1 self-center text-xs text-blue-700 hover:underline"
          >
            {t("openInGoogle")} <ExternalLink size={12} aria-hidden />
          </a>
        </div>
      </div>
    </NodeViewWrapper>
  );
}

export const GoogleMap = Node.create({
  name: "googleMap",
  group: "block",
  atom: true,
  selectable: true,
  draggable: true,
  addAttributes() {
    return {
      q: { default: null, parseHTML: (el) => el.getAttribute("data-q") },
      image: { default: null, parseHTML: (el) => el.getAttribute("data-image") },
      address: { default: null, parseHTML: (el) => el.getAttribute("data-address") },
      zoom: {
        default: MAP_ZOOM_DEFAULT,
        parseHTML: (el) => {
          const z = Number(el.getAttribute("data-zoom"));
          return Number.isInteger(z) && z >= 1 && z <= 21 ? z : MAP_ZOOM_DEFAULT;
        },
      },
    };
  },
  parseHTML() {
    return [{ tag: "div[data-google-map]" }];
  },
  // 복사 · HTML 로는 검색어와 지도 링크만 (iframe 을 만들지 않는다)
  renderHTML({ node, HTMLAttributes }) {
    const q = String(node.attrs.q ?? "");
    return ["div", mergeAttributes(HTMLAttributes, { "data-google-map": "", "data-q": q, "data-zoom": String(node.attrs.zoom), "data-image": node.attrs.image ?? undefined, "data-address": node.attrs.address ?? undefined }), ["a", { href: mapOpenUrl(q) }, clientMessages().editor.map.label.replace("{q}", q)]];
  },
  addNodeView() {
    return ReactNodeViewRenderer(MapView);
  },
});
