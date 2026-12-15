"use client";

import { useTranslations } from "next-intl";
import {
  AVATAR_COLORS, AVATAR_ICONS, avatarBg, isAvatarIcon, projectInitial,
  type AvatarColorKey, type AvatarIconKey, type ProjectAvatarValue,
} from "@/lib/projectAvatar";

// 프로젝트 아바타 — 카드 · 사이드바 머리 · 고르기 화면이 같은 것을 쓴다 (FR-132)

const SIZE = {
  lg: { box: "h-11 w-11 rounded-lg text-lg", icon: 24 },
  md: { box: "h-9 w-9 rounded-md text-base", icon: 20 },
  sm: { box: "h-5 w-5 rounded text-[11px]", icon: 13 },
} as const;

export function ProjectAvatar({ id, name, avatar, size = "lg" }: { id: number; name?: string; avatar?: ProjectAvatarValue | null; size?: keyof typeof SIZE }) {
  const Icon = isAvatarIcon(avatar?.icon) ? AVATAR_ICONS[avatar.icon].icon : undefined;
  return (
    <span aria-hidden className={`flex shrink-0 items-center justify-center font-bold text-white ${SIZE[size].box} ${avatarBg(id, avatar)}`}>
      {Icon ? <Icon size={SIZE[size].icon} strokeWidth={2.2} /> : projectInitial(name)}
    </span>
  );
}

/** 색 · 아이콘 고르기. 값만 바꾸고 저장은 부르는 쪽이 한다 */
export function AvatarPicker({ id, name, value, onChange }: { id: number; name: string; value: ProjectAvatarValue; onChange: (v: ProjectAvatarValue) => void }) {
  const t = useTranslations("pages.avatar");
  const chip = (on: boolean) =>
    `flex h-9 w-9 items-center justify-center rounded-md border transition-colors ${on ? "border-blue-700 ring-2 ring-blue-300" : "border-slate-200 hover:border-blue-300 hover:bg-blue-50"}`;
  return (
    <div className="flex gap-4">
      <ProjectAvatar id={id} name={name} avatar={value} />
      <div className="min-w-0 flex-1 space-y-3">
        <div>
          <p className="mb-1.5 text-xs font-medium text-slate-600">{t("color")}</p>
          <div role="radiogroup" aria-label={t("color")} className="flex flex-wrap gap-1.5">
            {(Object.entries(AVATAR_COLORS) as [AvatarColorKey, (typeof AVATAR_COLORS)[AvatarColorKey]][]).map(([key, c]) => {
              const on = (value.color ?? null) === key;
              const label = t(`colors.${key}`);
              return (
                <button
                  key={key}
                  type="button"
                  role="radio"
                  aria-checked={on}
                  aria-label={label}
                  title={label}
                  onClick={() => onChange({ ...value, color: key })}
                  className={`h-7 w-7 rounded-full ${c.bg} ${on ? "ring-2 ring-blue-400 ring-offset-2" : "hover:ring-2 hover:ring-slate-300 hover:ring-offset-1"}`}
                />
              );
            })}
            <button
              type="button"
              role="radio"
              aria-checked={value.color === null}
              onClick={() => onChange({ ...value, color: null })}
              className={`rounded-full border px-2.5 text-xs ${value.color === null ? "border-blue-700 bg-blue-50 text-blue-800" : "border-slate-200 text-slate-600 hover:border-blue-300"}`}
            >
              {t("default")}
            </button>
          </div>
        </div>
        <div>
          <p className="mb-1.5 text-xs font-medium text-slate-600">{t("icon")}</p>
          <div role="radiogroup" aria-label={t("icon")} className="flex flex-wrap gap-1.5">
            <button type="button" role="radio" aria-checked={value.icon === null} aria-label={t("initial")} title={t("initial")}
              onClick={() => onChange({ ...value, icon: null })} className={`${chip(value.icon === null)} text-sm font-bold text-slate-700`}>
              {projectInitial(name)}
            </button>
            {(Object.entries(AVATAR_ICONS) as [AvatarIconKey, (typeof AVATAR_ICONS)[AvatarIconKey]][]).map(([key, { icon: Icon }]) => (
              <button key={key} type="button" role="radio" aria-checked={value.icon === key} aria-label={t(`icons.${key}`)} title={t(`icons.${key}`)}
                onClick={() => onChange({ ...value, icon: key })} className={chip(value.icon === key)}>
                <Icon size={18} className={value.icon === key ? "text-blue-800" : "text-slate-700"} />
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
