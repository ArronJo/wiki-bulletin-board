import {
  BookOpen, Briefcase, CalendarDays, ChartLine, Code, Database, FileText, Folder, Globe, GraduationCap,
  HeartHandshake, Landmark, Lightbulb, Megaphone, Rocket, Server, Shield, Users, Wallet, Wrench,
} from "lucide-react";

// 프로젝트 아바타 — 고를 수 있는 색 · 아이콘 (FR-132, D-51).
// 키 목록은 서버 backend/app/project_avatar.py 와 같아야 한다 (tests/test_project_avatar.py 가 확인).
// Tailwind 가 class 를 찾을 수 있게 전체 이름을 그대로 적는다.
// 화면 이름(label)은 messages/{ko,en}/pages.json 의 avatar.colors · avatar.icons 에 키 그대로 둔다 (다국어).

export type ProjectAvatarValue = { color: string | null; icon: string | null };

export const AVATAR_COLORS = {
  blue: { bg: "bg-blue-700" },
  emerald: { bg: "bg-emerald-700" },
  violet: { bg: "bg-violet-700" },
  amber: { bg: "bg-amber-700" },
  rose: { bg: "bg-rose-700" },
  cyan: { bg: "bg-cyan-700" },
  indigo: { bg: "bg-indigo-700" },
  teal: { bg: "bg-teal-700" },
  orange: { bg: "bg-orange-700" },
  slate: { bg: "bg-slate-700" },
};

export const AVATAR_ICONS = {
  "book-open": { icon: BookOpen },
  folder: { icon: Folder },
  "file-text": { icon: FileText },
  lightbulb: { icon: Lightbulb },
  rocket: { icon: Rocket },
  briefcase: { icon: Briefcase },
  shield: { icon: Shield },
  landmark: { icon: Landmark },
  wallet: { icon: Wallet },
  "chart-line": { icon: ChartLine },
  users: { icon: Users },
  code: { icon: Code },
  server: { icon: Server },
  database: { icon: Database },
  megaphone: { icon: Megaphone },
  "calendar-days": { icon: CalendarDays },
  "graduation-cap": { icon: GraduationCap },
  wrench: { icon: Wrench },
  globe: { icon: Globe },
  "heart-handshake": { icon: HeartHandshake },
};

export type AvatarColorKey = keyof typeof AVATAR_COLORS;
export type AvatarIconKey = keyof typeof AVATAR_ICONS;

export function isAvatarColor(key: string | null | undefined): key is AvatarColorKey {
  return !!key && Object.hasOwn(AVATAR_COLORS, key);
}

export function isAvatarIcon(key: string | null | undefined): key is AvatarIconKey {
  return !!key && Object.hasOwn(AVATAR_ICONS, key);
}

const COLOR_KEYS = Object.keys(AVATAR_COLORS) as AvatarColorKey[];

/** 색을 고르지 않았으면 번호로 정한다 — 이름을 바꿔도 색은 그대로 */
export function defaultColor(id: number): AvatarColorKey {
  return COLOR_KEYS[(id - 1) % 8] ?? COLOR_KEYS[0];
}

export function avatarBg(id: number, avatar: ProjectAvatarValue | null | undefined): string {
  const key = isAvatarColor(avatar?.color) ? avatar.color : defaultColor(id);
  return AVATAR_COLORS[key].bg;
}

export function projectInitial(name: string | undefined): string {
  return (name ?? "").trim().charAt(0).toUpperCase() || "·";
}
