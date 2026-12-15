"use client";

// 공통 입력 요소
import { Eye, EyeOff } from "lucide-react";
import { useTranslations } from "next-intl";
import { useId, useState, type InputHTMLAttributes, type ReactNode } from "react";

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1 block text-sm font-medium text-slate-700">{label}</span>
      {children}
    </label>
  );
}

// 비밀번호 칸 + 입력값 보기 버튼.
// 버튼을 <label> 밖에 둔다 — 안에 두면 버튼 이름("비밀번호 보기")이 입력 칸 이름에 섞인다.
export function PasswordField({
  label,
  ...props
}: { label: string } & Omit<InputHTMLAttributes<HTMLInputElement>, "type">) {
  const t = useTranslations("shell");
  const id = useId();
  const [shown, setShown] = useState(false);
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-medium text-slate-700">
        {label}
      </label>
      <div className="relative">
        <TextInput {...props} id={id} type={shown ? "text" : "password"} className="pr-10" />
        <button
          type="button"
          onClick={() => setShown((v) => !v)}
          aria-label={shown ? t("ui.hidePassword") : t("ui.showPassword")}
          aria-pressed={shown}
          aria-controls={id}
          title={shown ? t("ui.hidePassword") : t("ui.showPassword")}
          className="absolute inset-y-0 right-0 flex w-10 items-center justify-center rounded-r text-slate-500 hover:text-slate-800 focus-visible:outline-2 focus-visible:outline-blue-600"
        >
          {shown ? <EyeOff size={18} strokeWidth={2} aria-hidden /> : <Eye size={18} strokeWidth={2} aria-hidden />}
        </button>
      </div>
    </div>
  );
}

export function TextInput(props: InputHTMLAttributes<HTMLInputElement>) {
  return (
    <input
      {...props}
      className={`w-full rounded border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20 ${props.className ?? ""}`}
    />
  );
}

export function PrimaryButton({
  children,
  disabled,
  type = "submit",
  onClick,
}: {
  children: ReactNode;
  disabled?: boolean;
  type?: "submit" | "button";
  onClick?: () => void;
}) {
  return (
    <button
      type={type}
      disabled={disabled}
      onClick={onClick}
      className="w-full rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-50"
    >
      {children}
    </button>
  );
}

export function ErrorText({ children }: { children: ReactNode }) {
  if (!children) return null;
  return (
    <p role="alert" className="rounded bg-red-50 px-3 py-2 text-sm text-red-800">
      {children}
    </p>
  );
}
