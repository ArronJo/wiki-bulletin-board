"use client";

import { useState } from "react";
import { createPortal } from "react-dom";
import { mergeAttributes, Node, NodeViewWrapper, ReactNodeViewRenderer, type ReactNodeViewProps } from "@tiptap/react";
import { useLocale, useTranslations } from "next-intl";
import { Download, Paperclip } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { formatBytes, type WikiFile } from "@/lib/files";
import { FileDownloadFlow } from "@/components/files/FileDownloadFlow";

// 본문의 첨부 파일 칸 (2026-12-17) — 이미지가 아닌 올린 파일. 이름 · 크기를 보이고, 내려받기는 파일 관리(FR-167)와 같은
// 흐름(사유 → 감사 로그 → 조각 내려받기 → 해시 확인)으로만 한다. 파일을 위키 주소에서 열지 않는다 (서버도 GET /api/images 로 내주지 않는다).
// 저장 형태: { src: "/api/images/<이름>.bin", name, size } — 서버 짝 backend/app/content.py NODES["fileAttachment"]

type Options = { pageId: number | null };
type Found = { file: WikiFile; reasonMax: number };

function FileAttachmentView({ node, extension, selected }: ReactNodeViewProps) {
  const t = useTranslations("editor.fileAttachment");
  const locale = useLocale();
  const pageId = (extension.options as Options).pageId;
  const src = String(node.attrs.src ?? "");
  const name = String(node.attrs.name ?? "") || t("unnamed");
  const size = typeof node.attrs.size === "number" ? node.attrs.size : null;
  const [found, setFound] = useState<Found | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function open() {
    if (pageId === null) return;
    setBusy(true);
    setError(null);
    try {
      // 내려받을 파일 번호는 서버의 파일 목록에서 찾는다 — 본문의 이름 · 크기는 표시용이라 믿지 않는다
      const r = await api<{ files: WikiFile[]; reason_max: number }>(`/api/pages/${pageId}/files`);
      const file = r.files.find((f) => f.url === src);
      if (!file) setError(t("missing"));
      else setFound({ file, reasonMax: r.reason_max });
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("missing"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <NodeViewWrapper
      data-file-attachment=""
      contentEditable={false}
      className={`my-2 flex items-center gap-3 rounded border px-3 py-2 ${selected ? "border-blue-600" : "border-slate-200"} bg-white`}
    >
      <Paperclip size={18} className="shrink-0 text-slate-500" aria-hidden />
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-medium text-slate-800" title={name}>{name}</span>
        <span className="block text-xs text-slate-500">
          {size !== null ? formatBytes(size, locale) : ""}
          {error ? <span role="alert" className="ml-2 text-red-600">{error}</span> : null}
        </span>
      </span>
      <button
        type="button"
        onClick={open}
        disabled={busy || pageId === null}
        className="inline-flex shrink-0 items-center gap-1 rounded border border-slate-300 px-2 py-1 text-xs text-slate-700 hover:bg-slate-50 disabled:opacity-50"
      >
        <Download size={14} aria-hidden />
        {t("download")}
      </button>
      {/* 팝업은 본문 밖(body)에 그린다 — 편집기 안에 두면 사유 입력의 키 입력을 편집기가 가로챈다 */}
      {found &&
        createPortal(
          <FileDownloadFlow fileId={found.file.id} fileName={found.file.name} reasonMax={found.reasonMax} onClose={() => setFound(null)} />,
          document.body,
        )}
    </NodeViewWrapper>
  );
}

export const FileAttachment = Node.create<Options>({
  name: "fileAttachment",
  group: "block",
  atom: true,
  selectable: true,
  draggable: true,
  addOptions() {
    return { pageId: null };
  },
  addAttributes() {
    return {
      src: { default: null, parseHTML: (el) => el.getAttribute("data-src") },
      name: { default: null, parseHTML: (el) => el.getAttribute("data-name") },
      size: {
        default: null,
        parseHTML: (el) => {
          const n = Number(el.getAttribute("data-size"));
          return Number.isFinite(n) ? n : null;
        },
      },
    };
  },
  parseHTML() {
    return [{ tag: "div[data-file-attachment]" }];
  },
  renderHTML({ HTMLAttributes }) {
    const { src, name, size, ...rest } = HTMLAttributes;
    return ["div", mergeAttributes(rest, { "data-file-attachment": "", "data-src": src, "data-name": name, "data-size": size })];
  },
  addNodeView() {
    return ReactNodeViewRenderer(FileAttachmentView);
  },
});
