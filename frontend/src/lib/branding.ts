"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";

// 회사 이름 · 로고 · 글꼴 (FR-164) — 서버의 conf/branding.env. 로그인 화면과 로그인 뒤 상단 메뉴가 같이 쓴다.
// 없으면 name null · has_logo false → 지금 화면 그대로
export type Branding = { name: string | null; has_logo: boolean; has_font: boolean };
export const BRAND_LOGO_URL = "/api/branding/logo";
// 회사 이름 글꼴 — 회사 이름 글자에만 쓴다 (globals.css .brand-name). 설정이 없으면 기본 글꼴 그대로.
// 글꼴 파일이 없는 화면에서 404 를 내지 않게 CSS @font-face 대신 설정이 있을 때만 FontFace 로 읽는다.
const BRAND_FONT_FAMILY = "WikiBrand"; // globals.css .brand-name 과 같은 이름
let fontLoaded = false;

/** 회사 글꼴과 기본 글꼴은 글자가 앉는 높이가 다르다 — 같은 글자를 두 글꼴로 재서 글자 가운데 높이를 맞춘다.
 *  결과는 --brand-shift (em, 위로 올리면 음수). globals.css .brand-name 이 쓴다. 글꼴이 바뀌어도 다시 잰다 */
function alignBrandFont(sample: string) {
  const ctx = document.createElement("canvas").getContext("2d");
  if (!ctx) return;
  const mid = (family: string) => {
    ctx.font = `400 100px ${family}`;
    const m = ctx.measureText(sample);
    return (m.actualBoundingBoxAscent - m.actualBoundingBoxDescent) / 2; // 기준선 위 글자 가운데 (px, 글자 크기 100px 기준)
  };
  const shift = (mid(BRAND_FONT_FAMILY) - mid(getComputedStyle(document.body).fontFamily)) / 100;
  if (Number.isFinite(shift)) document.documentElement.style.setProperty("--brand-shift", `${shift.toFixed(3)}em`);
}

function loadBrandFont(sample: string) {
  if (fontLoaded || typeof FontFace === "undefined") return;
  fontLoaded = true;
  const face = new FontFace(BRAND_FONT_FAMILY, "url(/api/branding/font)", { display: "swap" });
  face
    .load()
    .then((f) => {
      document.fonts.add(f);
      alignBrandFont(sample);
    })
    .catch(() => {}); // 못 읽으면 기본 글꼴 그대로
}

export function useBranding(): Branding | null {
  const [brand, setBrand] = useState<Branding | null>(null);
  useEffect(() => {
    api<Branding>("/api/branding", { redirectOnAuth: false })
      .then((b) => {
        if (b.has_font) loadBrandFont(b.name || "가"); // i18n-ok — 글꼴을 받아 둘 견본 글자
        setBrand(b);
      })
      .catch(() => {});
  }, []);
  return brand;
}
