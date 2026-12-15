"use client";

import { useEffect, useMemo, useState, type RefObject } from "react";
import { useSearchParams } from "next/navigation";
import { ChevronDown, ChevronUp, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { searchPattern } from "@/lib/searchMatch";

// 검색 결과에서 들어온 페이지 (?q=검색어, FR-163) — 본문에서 그 낱말을 찾아 칠하고 첫 곳으로 스크롤한다.
// - 찾는 규칙은 검색 결과 화면과 같다 (lib/searchMatch.ts): 띄어쓰기 · 문장부호 · 가운뎃점을 건너뛰고 대소문자를 가리지 않는다
// - 칠하기는 CSS Custom Highlight(브라우저 기능)로 — 본문 DOM 을 바꾸지 않는다. 지원하지 않는 브라우저는 스크롤만 한다
// - 아래쪽 작은 막대에서 이전 · 다음 · 닫기. 찾은 말은 저장 · 기록하지 않는다

const HIT = "wiki-search-hit"; // globals.css ::highlight(...) 와 같은 이름
const CURRENT = "wiki-search-current";
const MAX_HITS = 500; // 화면 표시용 — 이보다 많으면 앞에서부터 이만큼만


/** 본문의 글자 조각(text node)을 이어 붙여 찾고, 찾은 곳을 Range 로 돌려준다 — 굵게 · 링크 경계를 넘는 일치도 찾는다 */
function findRanges(root: Element, re: RegExp): Range[] {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const nodes: Text[] = [];
  const starts: number[] = [];
  let text = "";
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    starts.push(text.length);
    nodes.push(n as Text);
    text += (n as Text).data;
  }
  const at = (pos: number): [Text, number] => {
    let lo = 0;
    let hi = nodes.length - 1;
    while (lo < hi) {
      const mid = (lo + hi + 1) >> 1;
      if (starts[mid] <= pos) lo = mid;
      else hi = mid - 1;
    }
    return [nodes[lo], pos - starts[lo]];
  };
  const out: Range[] = [];
  for (const m of text.matchAll(re)) {
    if (!m[0]) continue;
    const [sn, so] = at(m.index);
    const [en, eo] = at(m.index + m[0].length - 1);
    const r = document.createRange();
    r.setStart(sn, so);
    r.setEnd(en, eo + 1);
    out.push(r);
    if (out.length >= MAX_HITS) break;
  }
  return out;
}

type HighlightRegistry = { set: (name: string, h: unknown) => void; delete: (name: string) => void };
type HighlightCtor = new (...ranges: Range[]) => { priority: number };

export function FindInPage({ rootRef, ready }: { rootRef: RefObject<HTMLElement | null>; ready: boolean }) {
  const t = useTranslations("editor.find");
  const tc = useTranslations("common");
  const q = (useSearchParams().get("q") ?? "").trim();
  const [found, setFound] = useState<{ q: string; hits: Range[] } | null>(null);
  const [cur, setCur] = useState(0);
  const [closed, setClosed] = useState<string | null>(null); // 닫은 검색어 — 다른 검색어로 오면 다시 보인다

  // 본문은 편집기가 그린 뒤에 생긴다 — 글자가 나타날 때까지 잠깐씩 다시 본다
  useEffect(() => {
    if (!q || !ready) return;
    let tries = 0;
    let timer: ReturnType<typeof setTimeout>;
    const run = () => {
      const root = rootRef.current?.querySelector(".wiki-content");
      if (!root || !root.textContent?.trim()) {
        if (tries++ < 30) timer = setTimeout(run, 100);
        return;
      }
      const re = searchPattern(q);
      setFound({ q, hits: re ? findRanges(root, re) : [] });
      setCur(0);
    };
    timer = setTimeout(run, 0);
    return () => clearTimeout(timer);
  }, [q, ready, rootRef]);

  const hits = useMemo(() => (found && found.q === q && closed !== q ? found.hits : []), [found, q, closed]);

  // 칠하고 지금 곳으로 스크롤
  useEffect(() => {
    if (!hits.length) return;
    const reg = (globalThis.CSS as unknown as { highlights?: HighlightRegistry } | undefined)?.highlights;
    const Ctor = (globalThis as unknown as { Highlight?: HighlightCtor }).Highlight;
    const i = Math.min(cur, hits.length - 1);
    if (reg && Ctor) {
      reg.set(HIT, new Ctor(...hits));
      const current = new Ctor(hits[i]);
      current.priority = 1; // 겹치면 지금 곳 색이 이긴다
      reg.set(CURRENT, current);
    }
    const el = hits[i].startContainer.parentElement;
    el?.scrollIntoView({ block: "center", behavior: "smooth" });
    return () => {
      reg?.delete(HIT);
      reg?.delete(CURRENT);
    };
  }, [hits, cur]);

  if (!hits.length) return null;
  const n = hits.length;
  const i = Math.min(cur, n - 1);
  const btn = "flex h-7 w-7 items-center justify-center rounded hover:bg-white/15";
  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-5 z-30 flex justify-center">
      <div role="status" aria-live="polite" className="pointer-events-auto flex items-center gap-1 rounded-full bg-slate-900/90 py-1 pl-4 pr-1.5 text-sm text-white shadow-lg">
        <span className="mr-2">
          ‘{q}’ <span className="tabular-nums">{t("position", { total: n >= MAX_HITS ? `${MAX_HITS}+` : String(n), current: i + 1 })}</span>
        </span>
        <button type="button" onClick={() => setCur((i - 1 + n) % n)} aria-label={t("prev")} title={t("prevShort")} className={btn}>
          <ChevronUp size={16} strokeWidth={2.5} aria-hidden />
        </button>
        <button type="button" onClick={() => setCur((i + 1) % n)} aria-label={t("next")} title={t("nextShort")} className={btn}>
          <ChevronDown size={16} strokeWidth={2.5} aria-hidden />
        </button>
        <button type="button" onClick={() => setClosed(q)} aria-label={t("close")} title={tc("close")} className={btn}>
          <X size={16} strokeWidth={2.5} aria-hidden />
        </button>
      </div>
    </div>
  );
}
