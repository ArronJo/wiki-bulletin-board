"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";

// 시스템 설정으로 켜고 끄는 기능 (FR-144). 화면이 보일지 정할 때만 쓴다 — 판정은 각 API 가 다시 한다
/** map_geocode: 구글 지도 키가 있어 지도 주소 자동 채우기를 쓸 수 있다 */
export type Features = { link_preview: boolean; map_geocode: boolean; external_image: boolean };

let cached: Promise<Features> | null = null;

export function loadFeatures(refresh = false): Promise<Features> {
  if (!cached || refresh) {
    cached = api<Features>("/api/features", { fresh: refresh }).catch(() => {
      cached = null;
      return { link_preview: false, map_geocode: false, external_image: false };
    });
  }
  return cached;
}

export function useFeatures(): Features | null {
  const [f, setF] = useState<Features | null>(null);
  useEffect(() => {
    let alive = true;
    loadFeatures().then((v) => alive && setF(v));
    return () => {
      alive = false;
    };
  }, []);
  return f;
}
