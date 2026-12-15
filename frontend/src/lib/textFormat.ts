// 글자색 · 형광펜 · 글자 크기 · 문단 정렬 (FR-155). 본문에는 아래 값만 저장한다.
// 서버 짝: backend/app/policy.py TEXT_COLORS · HIGHLIGHT_COLORS · FONT_SIZES · TEXT_ALIGNS
// name 은 화면 이름의 열쇠다 (messages/{ko,en}/editor.json colors · fontSizes)

export const TEXT_COLORS = [
  { name: "red", value: "#dc2626" },
  { name: "orange", value: "#ea580c" },
  { name: "green", value: "#16a34a" },
  { name: "blue", value: "#2563eb" },
  { name: "purple", value: "#7c3aed" },
  { name: "gray", value: "#64748b" },
] as const;

export const HIGHLIGHT_COLORS = [
  { name: "yellow", value: "#fef08a" },
  { name: "green", value: "#bbf7d0" },
  { name: "blue", value: "#bfdbfe" },
  { name: "pink", value: "#fbcfe8" },
  { name: "orange", value: "#fed7aa" },
  { name: "gray", value: "#e2e8f0" },
] as const;

export const FONT_SIZES = [
  { name: "small", value: "14px" },
  { name: "large", value: "18px" },
  { name: "larger", value: "20px" },
  { name: "huge", value: "24px" },
] as const;

export const TEXT_ALIGNS = ["left", "center", "right"] as const;
