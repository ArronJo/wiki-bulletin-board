// 이미지 테두리 (FR-152). 본문에는 색 이름과 두께만 저장하고, 실제 색 값은 그릴 때 아래 표에서 정한다.
// 서버 짝: backend/app/policy.py IMAGE_BORDER_COLORS · IMAGE_BORDER_WIDTHS
// name 은 화면 이름의 열쇠다 (messages/{ko,en}/editor.json colors · borderWidths). 저장값(gray 등)과는 다르다

export const IMAGE_BORDER_COLORS = {
  gray: { name: "gray", hex: "#94a3b8" },
  black: { name: "black", hex: "#0f172a" },
  blue: { name: "blue", hex: "#2563eb" },
  red: { name: "red", hex: "#dc2626" },
  amber: { name: "orange", hex: "#f59e0b" },
  green: { name: "green", hex: "#16a34a" },
} as const;

export type ImageBorderColor = keyof typeof IMAGE_BORDER_COLORS;
export const IMAGE_BORDER_COLOR_LIST = Object.keys(IMAGE_BORDER_COLORS) as ImageBorderColor[];
export const IMAGE_BORDER_WIDTHS = [
  { px: 1, name: "thin" },
  { px: 2, name: "medium" },
  { px: 4, name: "thick" },
] as const;
export const IMAGE_BORDER_DEFAULT_WIDTH = 2;

export function borderColor(v: unknown): ImageBorderColor | null {
  return typeof v === "string" && Object.hasOwn(IMAGE_BORDER_COLORS, v) ? (v as ImageBorderColor) : null;
}

export function borderWidth(v: unknown): number {
  const n = Number(v);
  return IMAGE_BORDER_WIDTHS.some((w) => w.px === n) ? n : IMAGE_BORDER_DEFAULT_WIDTH;
}

/** 색 값 · 두께. 테두리가 없으면 null */
export function imageBorder(attrs: Record<string, unknown> | undefined): { hex: string; px: number } | null {
  const color = borderColor(attrs?.borderColor);
  return color ? { hex: IMAGE_BORDER_COLORS[color].hex, px: borderWidth(attrs?.borderWidth) } : null;
}
