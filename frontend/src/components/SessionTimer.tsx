"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { api, ApiError, onApiActivity } from "@/lib/api";

// 상단바의 자동 로그아웃 남은 시간 (FR-67-1, docs/design/06 §3).
// - 남은 시간은 서버가 정한다. GET /api/auth/session 은 세션을 연장하지 않아 이 화면이 불러도 미사용 로그아웃이 그대로 된다.
// - 다른 API 요청이 성공할 때마다 미사용 시간이 다시 차므로 화면 안에서도 그때 다시 채운다.
// - 0 이 되거나 화면에 돌아오면(탭 전환 · 창 전환 · 뒤로 가기), 그리고 보고 있는 동안 CHECK_MS 마다 서버에 다시 묻는다.
//   끝났거나 다른 기기 로그인에 밀렸으면 로그인 화면으로 간다 (이유는 로그인 화면이 알린다).
//   다른 탭에서 쓰고 있었다면 서버가 남은 시간을 돌려주므로 그대로 이어진다.
// - 저장 안 한 편집이 있으면 화면을 옮기지 않는다 — 쓰던 내용을 잃지 않게 (FR-27-1). 편집 화면이 따로 알린다.

type Status = { idle_timeout_seconds: number; idle_remaining_seconds: number; max_remaining_seconds: number };
type Ends = { idle: number; max: number; timeout: number };

const WARN_MS = 5 * 60 * 1000; // 이만큼 남으면 색을 바꿔 알린다
// 보고 있는 동안 이 간격으로 서버에 다시 묻는다 — 다른 기기 로그인에 밀린 것(FR-158)을 조작 없이도 알아채 로그인 화면으로 간다.
// 화면 표시용 값이라 화면에 둔다. 세션을 연장하지 않는 조회라 미사용 로그아웃에는 영향이 없다
const CHECK_MS = 20 * 1000;

function format(ms: number): string {
  const s = Math.max(0, Math.ceil(ms / 1000));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const ss = String(s % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`;
}

export function SessionTimer({ dirty }: { dirty: boolean }) {
  const t = useTranslations("shell");
  const [ends, setEnds] = useState<Ends | null>(null);
  const [over, setOver] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const dirtyRef = useRef(dirty);
  const checking = useRef(false);

  useEffect(() => {
    dirtyRef.current = dirty;
  }, [dirty]);

  const sync = useCallback(async () => {
    if (checking.current) return;
    checking.current = true;
    try {
      // 끝났으면 api() 가 로그인 화면으로 보낸다 (저장 안 한 편집이 있을 때만 빼고)
      const s = await api<Status>("/api/auth/session", { redirectOnAuth: !dirtyRef.current });
      const t = Date.now();
      setEnds({ idle: t + s.idle_remaining_seconds * 1000, max: t + s.max_remaining_seconds * 1000, timeout: s.idle_timeout_seconds * 1000 });
      setNow(t); // 다시 채운 시각과 화면의 '지금' 을 맞춘다 — 1초마다 갱신되는 '지금' 이 묵어 있으면 30:01 처럼 넘쳐 보인다
      setOver(false);
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) setOver(true);
    } finally {
      checking.current = false;
    }
  }, []);

  useEffect(() => {
    sync();
    const off = onApiActivity((t) => {
      setEnds((e) => (e ? { ...e, idle: t + e.timeout } : e));
      setNow(t); // 위와 같은 이유
    });
    const tick = setInterval(() => setNow(Date.now()), 1000);
    const check = setInterval(() => {
      if (document.visibilityState === "visible") sync();
    }, CHECK_MS);
    const onFocus = () => sync(); // 다른 앱에서 돌아올 때 — 창이 가려지지 않았으면 visibilitychange 가 오지 않는다
    const onVisible = () => {
      if (document.visibilityState === "visible") sync();
    };
    const onShow = (e: PageTransitionEvent) => {
      if (e.persisted) sync(); // 뒤로 가기 캐시에서 다시 보일 때
    };
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("pageshow", onShow);
    window.addEventListener("focus", onFocus);
    return () => {
      off();
      clearInterval(tick);
      clearInterval(check);
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("pageshow", onShow);
    };
  }, [sync]);

  // 미사용 시간보다 길게 보이지 않게 막는다 (시계 차이 · 갱신 간격이 있어도 30:00 을 넘지 않게)
  const left = ends ? Math.min(ends.idle - now, ends.max - now, ends.timeout) : null;

  useEffect(() => {
    if (left !== null && left <= 0 && !over) sync();
  }, [left, over, sync]);

  if (over) return <span className="font-semibold text-red-700">{t("sessionTimer.loggedOut")}</span>;
  if (left === null) return null;
  const byMax = ends !== null && ends.max <= ends.idle;
  return (
    <span
      data-testid="session-left"
      title={byMax ? t("sessionTimer.maxHint") : t("sessionTimer.idleHint")}
      className={left <= WARN_MS ? "text-amber-700" : undefined}
    >
      {t("sessionTimer.label")} <span className={`tabular-nums ${left <= WARN_MS ? "font-semibold" : "text-slate-800"}`}>{format(left)}</span>
    </span>
  );
}
