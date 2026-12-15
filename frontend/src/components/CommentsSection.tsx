"use client";

import { useEffect, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { CornerDownRight, MessageSquare } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { formatKst } from "@/lib/types";

// 페이지 하단 댓글 · 답글 (backend/app/comments_api.py). 글자만 다룬다 — React 가 이스케이프해 그대로 보여 준다.
// 답글은 한 단계만이다 — 답글의 '답글' 도 같은 최상위 댓글 아래에 붙는다
type Comment = {
  id: number;
  parent_id?: number | null;
  body: string;
  deleted?: boolean;
  author: { id: number; name: string; deleted: boolean } | null;
  source_author?: string | null;
  created_at: string;
  updated_at: string | null;
  can_edit: boolean;
  can_delete: boolean;
  /** 서버가 답글을 지원할 때만 온다 (재기동 전의 옛 서버는 없다 — 그때는 답글 버튼을 숨긴다) */
  replies?: Comment[];
};
type CommentList = { items: Comment[]; total?: number; can_comment: boolean; max_chars: number };

const message = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);

const FIELD = "w-full resize-y rounded-md border border-slate-300 bg-white px-3 py-2 text-sm leading-6 text-slate-800 outline-none focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20";
const PRIMARY = "rounded bg-blue-700 px-3 py-1.5 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-40";
const QUIET = "rounded px-2 py-1 text-xs font-medium text-slate-500 hover:bg-slate-100 hover:text-slate-800";
const CANCEL = "rounded px-3 py-1.5 text-sm text-slate-700 hover:bg-slate-100";

/** 페이지가 바뀌면 새로 그리도록 부르는 쪽에서 key={pageId} 를 준다 */
export function CommentsSection({ pageId }: { pageId: number }) {
  const t = useTranslations("pages");
  const tc = useTranslations("common");
  const locale = useLocale();
  const url = `/api/pages/${pageId}/comments`;
  const [data, setData] = useState<CommentList | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<{ id: number; text: string } | null>(null);
  const [confirming, setConfirming] = useState<number | null>(null);
  const [replying, setReplying] = useState<{ rootId: number; name: string; text: string } | null>(null);

  useEffect(() => {
    let alive = true;
    api<CommentList>(url)
      .then((d) => {
        if (alive) setData(d);
      })
      .catch((e) => {
        if (alive) setLoadError(message(e, t("comments.loadFailed")));
      });
    return () => {
      alive = false;
    };
  }, [url, t]);

  async function run(action: () => Promise<unknown>, fallback: string): Promise<boolean> {
    setBusy(true);
    setError(null);
    try {
      await action();
      setData(await api<CommentList>(url, { fresh: true }));
      return true;
    } catch (e) {
      setError(message(e, fallback));
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function submit() {
    const body = draft.trim();
    if (!body || busy) return;
    if (await run(() => api(url, { method: "POST", body: { body } }), t("comments.postFailed"))) setDraft("");
  }

  async function submitReply() {
    if (!replying || !replying.text.trim() || busy) return;
    const { rootId, text } = replying;
    if (await run(() => api(url, { method: "POST", body: { body: text, parent_id: rootId } }), t("comments.replyFailed"))) setReplying(null);
  }

  async function saveEdit() {
    if (!editing || !editing.text.trim() || busy) return;
    const { id, text } = editing;
    if (await run(() => api(`/api/comments/${id}`, { method: "PUT", body: { body: text } }), t("comments.editFailed"))) setEditing(null);
  }

  async function remove(id: number) {
    if (busy) return;
    if (await run(() => api(`/api/comments/${id}`, { method: "DELETE" }), t("comments.deleteFailed"))) setConfirming(null);
  }

  const items = data?.items ?? [];
  const max = data?.max_chars ?? 0;
  const total = data?.total ?? items.length;

  /** root: 이 줄이 속한 최상위 댓글. 답글을 달면 그 아래에 붙는다 */
  const renderRow = (c: Comment, root: Comment) => {
    if (c.deleted) {
      return <p className="py-2 text-sm italic text-slate-400">{t("comments.deleted")}</p>;
    }
    const isReply = c.id !== root.id;
    const canReply = !!data?.can_comment && root.replies !== undefined && !root.deleted;
    const name = c.author?.name ?? "";
    return (
      <div className="flex gap-3">
        <span aria-hidden className={`flex shrink-0 items-center justify-center rounded-full font-bold ${isReply ? "h-7 w-7 bg-slate-100 text-xs text-slate-700" : "h-8 w-8 bg-blue-100 text-sm text-blue-800"}`}>
          {name.slice(0, 1)}
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
            <span className="text-sm font-semibold text-slate-900">{name}</span>
            {c.author?.deleted && <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-600">{t("comments.deletedUser")}</span>}
            {c.source_author && <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-600" title={t("sourceAuthorTitle")}>{t("sourceAuthor", { name: c.source_author })}</span>}
            <time dateTime={c.created_at} className="text-xs text-slate-500">{formatKst(c.created_at)}</time>
            {c.updated_at && <span className="text-xs text-slate-400" title={t("comments.editedTitle", { time: formatKst(c.updated_at) })}>{t("comments.edited")}</span>}
            <span className="flex-1" />
            {editing?.id !== c.id && confirming !== c.id && (
              <>
                {canReply && (
                  <button type="button" className={QUIET} onClick={() => { setEditing(null); setConfirming(null); setReplying({ rootId: root.id, name, text: "" }); }}>
                    {t("comments.reply")}
                  </button>
                )}
                {c.can_edit && (
                  <button type="button" className={QUIET} onClick={() => { setConfirming(null); setReplying(null); setEditing({ id: c.id, text: c.body }); }}>
                    {t("comments.edit")}
                  </button>
                )}
                {c.can_delete && (
                  <button type="button" className={`${QUIET} hover:bg-red-50 hover:text-red-700`} onClick={() => { setEditing(null); setReplying(null); setConfirming(c.id); }}>
                    {tc("delete")}
                  </button>
                )}
              </>
            )}
            {confirming === c.id && (
              <span className="flex items-center gap-1 text-xs text-slate-700">
                {t("comments.confirmDelete")}
                <button type="button" disabled={busy} className="rounded bg-red-700 px-2 py-1 font-semibold text-white hover:bg-red-800 disabled:opacity-40" onClick={() => remove(c.id)}>
                  {tc("delete")}
                </button>
                <button type="button" className={QUIET} onClick={() => setConfirming(null)}>{tc("cancel")}</button>
              </span>
            )}
          </div>
          {editing?.id === c.id ? (
            <div className="mt-2">
              <textarea
                aria-label={t("comments.editLabel")}
                autoFocus
                rows={3}
                maxLength={max}
                value={editing.text}
                onChange={(e) => setEditing({ id: c.id, text: e.target.value })}
                className={FIELD}
              />
              <div className="mt-2 flex justify-end gap-2">
                <button type="button" className={CANCEL} onClick={() => setEditing(null)}>{tc("cancel")}</button>
                <button type="button" disabled={busy || !editing.text.trim()} className={PRIMARY} onClick={saveEdit}>{tc("save")}</button>
              </div>
            </div>
          ) : (
            <p className="mt-1 whitespace-pre-wrap text-sm leading-6 text-slate-700 [overflow-wrap:anywhere]">{c.body}</p>
          )}
        </div>
      </div>
    );
  };

  return (
    <section aria-label={t("comments.title")} className="mt-12 border-t border-slate-200 pt-6">
      <h2 className="flex items-center gap-2 text-lg font-bold text-slate-900">
        <MessageSquare size={19} aria-hidden />
        {t("comments.title")}
        {data && <span className="text-sm font-semibold text-blue-700">{total}</span>}
      </h2>

      {loadError && <p role="alert" className="mt-3 rounded bg-red-50 px-3 py-2 text-sm text-red-800">{loadError}</p>}
      {!data && !loadError && <p className="mt-3 text-sm text-slate-400">{tc("loading")}</p>}
      {error && <p role="alert" className="mt-3 rounded bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}

      {data && (
        <>
          {items.length === 0 ? (
            <p className="mt-3 text-sm text-slate-500">{t("comments.empty")}</p>
          ) : (
            <ul className="mt-3 divide-y divide-slate-100">
              {items.map((c) => (
                <li key={c.id} className="py-4">
                  {renderRow(c, c)}
                  {(c.replies?.length || replying?.rootId === c.id) ? (
                    <ul aria-label={t("comments.replies")} className="ml-4 mt-3 space-y-3 border-l-2 border-slate-200 pl-4">
                      {c.replies?.map((r) => (
                        <li key={r.id}>{renderRow(r, c)}</li>
                      ))}
                      {replying?.rootId === c.id && (
                        <li>
                          <p className="mb-1 flex items-center gap-1 text-xs font-medium text-slate-500">
                            <CornerDownRight size={13} aria-hidden />
                            {t("comments.replyTo", { name: replying.name })}
                          </p>
                          <textarea
                            aria-label={t("comments.replyLabel")}
                            autoFocus
                            rows={2}
                            maxLength={max}
                            placeholder={t("comments.replyPlaceholder")}
                            value={replying.text}
                            onChange={(e) => setReplying({ ...replying, text: e.target.value })}
                            className={FIELD}
                          />
                          <div className="mt-2 flex justify-end gap-2">
                            <button type="button" className={CANCEL} onClick={() => setReplying(null)}>{tc("cancel")}</button>
                            <button type="button" disabled={busy || !replying.text.trim()} className={PRIMARY} onClick={submitReply}>{t("comments.replySubmit")}</button>
                          </div>
                        </li>
                      )}
                    </ul>
                  ) : null}
                </li>
              ))}
            </ul>
          )}

          {data.can_comment ? (
            <div className="mt-4">
              <textarea
                aria-label={t("comments.inputLabel")}
                rows={3}
                maxLength={max}
                placeholder={t("comments.placeholder")}
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                className={FIELD}
              />
              <div className="mt-2 flex items-center justify-between gap-3">
                <span className="text-xs text-slate-500">{t("comments.charCount", { count: draft.length.toLocaleString(locale), max: max.toLocaleString(locale) })}</span>
                <button type="button" disabled={busy || !draft.trim()} className={PRIMARY} onClick={submit}>{t("comments.submit")}</button>
              </div>
            </div>
          ) : (
            <p className="mt-4 rounded bg-slate-50 px-3 py-2 text-sm text-slate-500">{t("comments.disabled")}</p>
          )}
        </>
      )}
    </section>
  );
}
