"use client";

import { useState, type FormEvent } from "react";
import { ImageUp, LocateFixed, Search } from "lucide-react";
import { useTranslations } from "next-intl";
import { api, ApiError } from "@/lib/api";
import { useFeatures } from "@/lib/features";
import { Modal } from "@/components/Modal";
import { TextInput } from "@/components/ui";
import { MAP_QUERY_MAX, MAP_ZOOM_DEFAULT, MapFrame, parseMapInput } from "@/components/MapBlock";

export type MapValue = { q: string; zoom: number; address: string | null };

// 이름은 messages/{ko,en}/editor.json mapDialog.<name>
const ZOOMS = [
  { z: 18, name: "zoomBuilding" },
  { z: 15, name: "zoomNeighborhood" },
  { z: 12, name: "zoomCity" },
  { z: 9, name: "zoomRegion" },
] as const;

// 지도 넣기 · 고치기. 구글 지도가 안 보이는 환경(인터넷 차단 등)이면 캡처한 지도 이미지를 올린다 — 지도 블록 안에 같은 카드 모양으로 들어간다
export function MapDialog({
  initial,
  onApply,
  onPickImage,
  onCancel,
}: {
  initial: { q: string; zoom: number; address?: string | null } | null;
  onApply: (v: MapValue) => void;
  /** 캡처한 지도 이미지 올리기 — 장소 이름(카드 아래 글자)과 함께 */
  onPickImage: (v: MapValue) => void;
  onCancel: () => void;
}) {
  const t = useTranslations("editor.mapDialog");
  const tm = useTranslations("editor.map");
  const tc = useTranslations("common");
  const [text, setText] = useState(initial?.q ?? "");
  const [zoom, setZoom] = useState(initial?.zoom ?? MAP_ZOOM_DEFAULT);
  const [address, setAddress] = useState(initial?.address ?? "");
  const features = useFeatures();
  const [finding, setFinding] = useState(false);
  const [findNote, setFindNote] = useState<string | null>(null);

  /** 구글 지도 키가 있으면 서버에 주소를 묻는다 (시스템 설정). overwrite 가 아니면 이미 쓴 주소는 두다 */
  async function findAddress(q: string, overwrite: boolean) {
    if (!features?.map_geocode) return;
    setFinding(true);
    setFindNote(null);
    try {
      const r = await api<{ address: string | null }>(`/api/map/geocode?q=${encodeURIComponent(q)}`);
      if (!r.address) setFindNote(t("noAddress"));
      else setAddress((prev) => (overwrite || !prev.trim() ? r.address! : prev));
    } catch (e) {
      setFindNote(e instanceof ApiError ? e.message : t("findFailed"));
    } finally {
      setFinding(false);
    }
  }

  /** 주소 — 공백 정리, 비우면 없음 */
  const addr = () => address.replace(/\s+/g, " ").trim().slice(0, MAP_QUERY_MAX) || null;
  const [error, setError] = useState<string | null>(null);
  // 미리보기 지도 — Enter · 검색 단추로만 바꾼다 (글자마다 지도를 새로 부르지 않게). 넣는 것은 '넣기' 단추로만
  const [preview, setPreview] = useState<{ q: string; zoom: number } | null>(initial ? { q: initial.q, zoom: initial.zoom } : null);

  function search(e?: FormEvent) {
    e?.preventDefault();
    const r = parseMapInput(text);
    if ("error" in r) {
      setError(tm(`errors.${r.error}`));
      return;
    }
    if (r.zoom) setZoom(r.zoom);
    setPreview({ q: r.q, zoom: r.zoom ?? zoom });
    if (!address.trim()) void findAddress(r.q, false); // 주소 칸이 비어 있을 때만 자동으로
  }

  /** 캡처 이미지는 지도가 안 보이는 망에서 쓰므로 미리보기 없이 입력한 장소 이름만 있으면 된다 */
  function pickImage() {
    const r = parseMapInput(text);
    if ("error" in r) {
      setError(t("nameFirst"));
      return;
    }
    onPickImage({ q: r.q, zoom: r.zoom ?? zoom, address: addr() });
  }

  /** 미리보기로 확인한 지도를 넣는다 — 검색 뒤 입력을 고치고 Enter 없이 넣어도 본 것과 다른 지도가 들어가지 않게 */
  function apply() {
    if (preview) onApply({ ...preview, address: addr() });
  }

  return (
    <Modal title={initial ? tm("edit") : tm("insert")} onClose={onCancel} size="lg">
      <form onSubmit={search} className="space-y-3">
        <label className="block">
          <span className="mb-1 block text-sm font-medium text-slate-700">{t("queryLabel")}</span>
          <span className="flex gap-2">
            <TextInput
              value={text}
              onChange={(e) => {
                setText(e.target.value);
                setError(null);
              }}
              autoFocus
              placeholder={t("queryPlaceholder")}
            />
            <button type="submit" className="flex shrink-0 items-center gap-1 rounded border border-slate-300 px-3 text-sm text-slate-700 hover:bg-slate-50">
              <Search size={14} aria-hidden /> {t("search")}
            </button>
          </span>
        </label>
        <label className="block">
          <span className="mb-1 block text-sm font-medium text-slate-700">
            {t("addressLabel")} <span className="font-normal text-slate-500">{t("addressHint")}</span>
          </span>
          <span className="flex gap-2">
            <TextInput
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              maxLength={MAP_QUERY_MAX}
              placeholder={finding ? t("addressFinding") : features?.map_geocode ? t("addressAuto") : t("addressPlaceholder")}
            />
            {features?.map_geocode && (
              <button
                type="button"
                disabled={finding}
                onClick={() => {
                  const r = parseMapInput(text);
                  if ("error" in r) setError(tm(`errors.${r.error}`));
                  else void findAddress(r.q, true);
                }}
                className="flex shrink-0 items-center gap-1 rounded border border-slate-300 px-3 text-sm text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                <LocateFixed size={14} aria-hidden /> {finding ? t("finding") : t("findAddress")}
              </button>
            )}
          </span>
          {findNote && <span className="mt-1 block text-xs text-amber-700">{findNote}</span>}
        </label>
        <div className="flex items-center gap-2 text-sm text-slate-700">
          <span>{t("zoom")}</span>
          {ZOOMS.map((o) => (
            <button
              key={o.z}
              type="button"
              aria-pressed={zoom === o.z}
              onClick={() => {
                setZoom(o.z);
                // 이미 찾은 지도가 있으면 그 확대로 다시 보인다
                setPreview((p) => (p ? { ...p, zoom: o.z } : p));
              }}
              className={`rounded px-2.5 py-1 ${zoom === o.z ? "bg-blue-100 text-blue-900" : "hover:bg-slate-100"}`}
            >
              {t(o.name)}
            </button>
          ))}
        </div>
        {error && <p className="text-sm text-red-700" role="alert">{error}</p>}
        <div className="overflow-hidden rounded border border-slate-200">
          {preview ? (
            <MapFrame q={preview.q} zoom={preview.zoom} />
          ) : (
            <div className="flex h-80 items-center justify-center bg-slate-50 text-sm text-slate-500">{t("empty")}</div>
          )}
        </div>
        <div className="flex items-start gap-3 rounded border border-dashed border-slate-300 bg-slate-50 px-3 py-2">
          <p className="flex-1 text-xs leading-relaxed text-slate-600">
            <b className="text-slate-700">{t("noMapTitle")}</b> {t("noMapBody")}
          </p>
          <button type="button" onClick={pickImage} className="flex shrink-0 items-center gap-1 rounded border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-100">
            <ImageUp size={14} aria-hidden /> {t("uploadCapture")}
          </button>
        </div>
        <div className="flex items-center justify-end gap-2">
          <button type="button" onClick={onCancel} className="rounded px-4 py-2 text-sm text-slate-700 hover:bg-slate-100">{tc("cancel")}</button>
          <button type="button" onClick={apply} disabled={!preview} className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
            {initial ? t("apply") : t("insert")}
          </button>
        </div>
      </form>
    </Modal>
  );
}
