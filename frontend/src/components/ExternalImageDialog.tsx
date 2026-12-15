"use client";

import { useState, type FormEvent } from "react";
import { useTranslations } from "next-intl";
import { Modal } from "@/components/Modal";
import { ErrorText, TextInput } from "@/components/ui";
import { isExternalImageUrl, type NewImage } from "@/lib/imageRow";

// 외부 이미지 넣기 (FR-150) — 파일을 올리지 않고 주소로 연결한다. 미리보기가 열린 주소만 넣는다
export function ExternalImageDialog({ onApply, onCancel }: { onApply: (image: NewImage) => void; onCancel: () => void }) {
  const t = useTranslations("editor.externalImage");
  const tc = useTranslations("common");
  const [url, setUrl] = useState("");
  const [alt, setAlt] = useState("");
  const [preview, setPreview] = useState<string | null>(null);
  const [width, setWidth] = useState(0);
  const [error, setError] = useState<string | null>(null);

  function check(e: FormEvent) {
    e.preventDefault();
    if (preview && width) {
      onApply({ src: preview, alt: alt.trim() || new URL(preview).hostname, naturalWidth: width });
      return;
    }
    const u = url.trim();
    if (!isExternalImageUrl(u)) {
      setError(t("invalidUrl"));
      return;
    }
    setError(null);
    setWidth(0);
    setPreview(u);
  }

  return (
    <Modal title={t("title")} onClose={onCancel}>
      <form onSubmit={check} className="space-y-3">
        <ErrorText>{error}</ErrorText>
        <TextInput
          value={url}
          onChange={(e) => {
            setUrl(e.target.value);
            setPreview(null);
            setWidth(0);
            setError(null);
          }}
          placeholder="https://example.com/image.png"
          autoFocus
          aria-label={t("urlLabel")}
        />
        <TextInput value={alt} onChange={(e) => setAlt(e.target.value)} maxLength={500} placeholder={t("altPlaceholder")} aria-label={t("altLabel")} />
        {preview && (
          <div className="flex max-h-64 justify-center overflow-auto rounded border border-slate-200 bg-slate-50 p-2">
            {/* eslint-disable-next-line @next/next/no-img-element -- 사용자가 넣은 외부 주소라 next/image 최적화를 거치지 않는다 */}
            <img
              key={preview}
              src={preview}
              alt={t("previewAlt")}
              referrerPolicy="no-referrer"
              className="h-auto max-w-full"
              onLoad={(e) => setWidth(e.currentTarget.naturalWidth)}
              onError={() => {
                setPreview(null);
                setError(t("loadFailed"));
              }}
            />
          </div>
        )}
        <p className="text-xs leading-5 text-slate-500">
          {t("note")}
        </p>
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onCancel} className="rounded px-4 py-2 text-sm text-slate-700 hover:bg-slate-100">{tc("cancel")}</button>
          <button type="submit" disabled={!!preview && !width} className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
            {preview && width ? t("insert") : preview ? tc("loading") : t("preview")}
          </button>
        </div>
      </form>
    </Modal>
  );
}
