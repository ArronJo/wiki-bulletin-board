"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { api, ApiError } from "@/lib/api";
import { useCheckedUpload } from "@/components/CheckedUpload";
import { useShell } from "@/components/WikiShell";
import { Modal } from "@/components/Modal";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { STATUS_STYLE, TimelineChart, spanDays, type TimelineItem, type TimelineStatus } from "@/components/TimelineChart";
import { TimelineList } from "@/components/TimelineList";
import { ExportDialog } from "@/components/ExportDialog";
import { Download } from "lucide-react";
import { FilePicker, ItemFiles, uploadFiles, type FileLimits } from "@/components/TimelineFiles";

// 스페이스 타임라인 (WBS, 2026-12-02 요청자 지시) — 위에 차트, 그 아래 일정 목록.
// 페이지처럼 보기 · 편집을 나눈다 (2026-12-03 요청자 지시): 보기에서는 막대 · 작업 이름을 누르면 내용만 보고,
// '편집' 을 누르면 이름 바꾸기 · 일정 넣기(문서 함께) · 고치기 · 지우기 · 타임라인 지우기가 열린다.
// 권한 · 오늘 날짜는 서버(backend/app/timeline_api.py)가 정한다 — 편집 모드는 화면을 나누는 것일 뿐 권한이 아니다
type Timeline = {
  id: number; name: string; can_edit_timeline: boolean;
  parents: { id: number; name: string }[]; children: number; // 위 타임라인들(맨 위부터) · 바로 아래 타임라인 수
  today: string; can_create: boolean; statuses: TimelineStatus[]; max_items: number; body_max: number; items: TimelineItem[];
  files_max: number; file_max_bytes: number; file_accept: string;
};
type Draft = { title: string; body: string; start_date: string; end_date: string; status: TimelineStatus };

const fetchTimeline = (base: string) => api<Timeline>(base, { fresh: true });
const emptyDraft = (today: string): Draft => ({ title: "", body: "", start_date: today, end_date: today, status: "planned" });

const limits = (d: Timeline): FileLimits => ({ accept: d.file_accept, maxBytes: d.file_max_bytes, maxCount: d.files_max });

const input = "w-full rounded border border-slate-300 px-3 py-2 text-sm outline-none focus:border-blue-600";

function ItemForm({ draft, setDraft, statuses, bodyMax, disabled, bodyRows = 6 }: { draft: Draft; setDraft: (d: Draft) => void; statuses: TimelineStatus[]; bodyMax: number; disabled?: boolean; bodyRows?: number }) {
  const t = useTranslations("pages.timeline");
  const f = (k: keyof Draft) => (e: { target: { value: string } }) => setDraft({ ...draft, [k]: e.target.value });
  return (
    <div className="grid gap-3 sm:grid-cols-[1fr_9.5rem_9.5rem_8rem]">
      <label className="text-xs font-medium text-slate-600">
        {t("form.title")}
        <input value={draft.title} onChange={f("title")} maxLength={200} placeholder={t("form.titlePlaceholder")} disabled={disabled} className={`mt-1 ${input}`} />
      </label>
      <label className="text-xs font-medium text-slate-600">
        {t("form.start")}
        <input type="date" value={draft.start_date} onChange={f("start_date")} disabled={disabled} className={`mt-1 ${input}`} />
      </label>
      <label className="text-xs font-medium text-slate-600">
        {t("form.end")}
        <input type="date" value={draft.end_date} min={draft.start_date || undefined} onChange={f("end_date")} disabled={disabled} className={`mt-1 ${input}`} />
      </label>
      <label className="text-xs font-medium text-slate-600">
        {t("form.status")}
        <select value={draft.status} onChange={f("status")} disabled={disabled} className={`mt-1 ${input} bg-white`}>
          {statuses.map((s) => (
            <option key={s} value={s}>{t(`status.${s}`)}</option>
          ))}
        </select>
      </label>
      <label className="text-xs font-medium text-slate-600 sm:col-span-4">
        <span className="flex justify-between">
          {t("form.body")}
          <span className="font-normal text-slate-400">{t("form.bodyCount", { n: draft.body.length, max: bodyMax })}</span>
        </span>
        <textarea value={draft.body} onChange={f("body")} maxLength={bodyMax} rows={bodyRows} placeholder={t("form.bodyPlaceholder")} disabled={disabled} className={`mt-1 resize-y ${input}`} />
      </label>
    </div>
  );
}

export default function TimelinePage() {
  const t = useTranslations("pages.timeline");
  const { id, tid } = useParams<{ id: string; tid: string }>();
  const projectId = Number(id);
  const base = `/api/projects/${projectId}/timelines/${Number(tid)}`; // 이 타임라인의 API 주소
  const { projects, navigate, reloadTimelines, me, rows, timelines } = useShell();
  const [exporting, setExporting] = useState(false); // 전달용 내보내기 — 이 타임라인과 하위 (2026-12-03)
  const project = projects.find((p) => p.id === projectId);
  const [data, setData] = useState<Timeline | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [addError, setAddError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<{ item: TimelineItem; draft: Draft; error: string | null } | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [newFiles, setNewFiles] = useState<File[]>([]); // 넣을 일정에 붙일 문서 — 일정이 만들어진 뒤 올린다
  const [uploading, setUploading] = useState<string | null>(null);
  const { upload, dialog: uploadDialog } = useCheckedUpload();
  const [removingTimeline, setRemovingTimeline] = useState(false);
  const [timelineError, setTimelineError] = useState<string | null>(null);
  // 편집 중인 타임라인의 주소 — 다른 타임라인으로 옮기면 저절로 보기로 돌아간다
  const [editingBase, setEditingBase] = useState<string | null>(null);
  const editing = editingBase === base;
  const [nameDraft, setNameDraft] = useState("");
  const [editError, setEditError] = useState<string | null>(null);
  const [confirmUnsaved, setConfirmUnsaved] = useState(false);
  const [orderError, setOrderError] = useState<string | null>(null);

  // 받아 온 값을 화면에 넣는다 — 처음 받을 때 넣는 칸의 날짜를 오늘로
  function apply(d: Timeline) {
    setData(d);
    setDraft((cur) => cur ?? emptyDraft(d.today));
    setLoadError(null);
  }
  const reload = () => fetchTimeline(base).then(apply, (e) => setLoadError(e instanceof ApiError ? e.message : t("loadFailed")));
  useEffect(() => {
    let alive = true;
    fetchTimeline(base).then(
      (d) => {
        if (!alive) return;
        setData(d);
        setDraft((cur) => cur ?? emptyDraft(d.today));
        setLoadError(null);
      },
      (e) => alive && setLoadError(e instanceof ApiError ? e.message : t("loadFailed")),
    );
    return () => {
      alive = false;
    };
  }, [base, t]);

  function check(d: Draft): string | null {
    if (!d.title.trim()) return t("form.titleRequired");
    if (!d.start_date || !d.end_date) return t("form.dateRequired");
    if (d.end_date < d.start_date) return t("form.endBeforeStart");
    return null;
  }

  async function add() {
    if (!draft || !data) return;
    const bad = check(draft);
    if (bad) return setAddError(bad);
    setBusy(true);
    try {
      const { id: itemId } = await api<{ id: number }>(`${base}/items`, { method: "POST", body: draft });
      if (newFiles.length) setUploading(newFiles.map((f) => f.name).join(", "));
      const errs = await uploadFiles(base, itemId, newFiles, limits(data),
        { tooLarge: t("files.tooLarge", { max: Math.round(data.file_max_bytes / 1024 / 1024) }), failed: (name, reason) => t("files.uploadFailed", { name, reason }) },
        upload);
      setUploading(null);
      setDraft({ ...emptyDraft(data.today), start_date: draft.start_date, end_date: draft.end_date }); // 이어서 넣기 쉽게 날짜는 둔다
      setNewFiles([]);
      setAddError(errs.length ? errs.join(" ") : null);
      await reload();
      reloadTimelines().catch(() => {}); // 왼쪽 메뉴의 일정 수
    } catch (e) {
      setAddError(e instanceof ApiError ? e.message : t("form.saveFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function saveOpen() {
    if (!open) return;
    const bad = check(open.draft);
    if (bad) return setOpen({ ...open, error: bad });
    setBusy(true);
    try {
      await api(`${base}/items/${open.item.id}`, { method: "PUT", body: open.draft });
      setOpen(null);
      await reload();
      reloadTimelines().catch(() => {}); // 왼쪽 메뉴의 진행 · 곧 시작 수 — 상태 · 날짜를 바꾸면 달라진다 (2026-12-18)
    } catch (e) {
      setOpen({ ...open, error: e instanceof ApiError ? e.message : t("form.saveFailed") });
    } finally {
      setBusy(false);
    }
  }

  async function deleteOpen() {
    if (!open) return;
    setBusy(true);
    try {
      await api(`${base}/items/${open.item.id}`, { method: "DELETE" });
      setConfirmDelete(false);
      setOpen(null);
      await reload();
      reloadTimelines().catch(() => {});
    } catch (e) {
      setConfirmDelete(false);
      setOpen({ ...open, error: e instanceof ApiError ? e.message : t("form.deleteFailed") });
    } finally {
      setBusy(false);
    }
  }

  function startEdit() {
    if (!data) return;
    setNameDraft(data.name);
    setEditError(null);
    setEditingBase(base);
  }

  // 완료 — 이름이 바뀌었으면 저장하고 보기로. 넣지 않은 일정이 있으면 먼저 묻는다
  async function finishEdit(discard = false) {
    if (!data || !draft) return;
    if (!discard && (draft.title.trim() || draft.body.trim() || newFiles.length)) return setConfirmUnsaved(true);
    setConfirmUnsaved(false);
    const name = nameDraft.trim();
    if (data.can_edit_timeline && name !== data.name) {
      if (!name) return setEditError(t("board.nameRequired"));
      setBusy(true);
      try {
        await api(base, { method: "PATCH", body: { name } });
        await reload();
        reloadTimelines().catch(() => {}); // 왼쪽 메뉴의 이름
      } catch (e) {
        return setEditError(e instanceof ApiError ? e.message : t("board.saveFailed"));
      } finally {
        setBusy(false);
      }
    }
    setDraft({ ...emptyDraft(data.today), start_date: draft.start_date, end_date: draft.end_date });
    setNewFiles([]);
    setAddError(null);
    setEditError(null);
    setEditingBase(null);
  }

  // 일정 순서 바꾸기 (2026-12-21) — 화면을 먼저 바꾸고 서버에 보낸다. 실패하면 서버의 순서로 되돌린다
  async function reorder(ids: number[]) {
    if (!data) return;
    const byId = new Map(data.items.map((i) => [i.id, i]));
    setData({ ...data, items: ids.map((x) => byId.get(x)!) });
    setOrderError(null);
    try {
      await api(`${base}/order`, { method: "PUT", body: { ids } });
    } catch (e) {
      setOrderError(e instanceof ApiError ? e.message : t("list.moveFailed"));
      await reload();
    }
  }

  function openItem(item: TimelineItem) {
    setOpen({ item, draft: { title: item.title, body: item.body, start_date: item.start_date, end_date: item.end_date, status: item.status }, error: null });
  }
  // 문서를 올리거나 지운 뒤 — 목록을 다시 받고, 열린 팝업의 문서 목록도 새 값으로 (고치던 칸은 그대로)
  async function refreshOpen() {
    const d = await fetchTimeline(base);
    apply(d);
    setOpen((cur) => {
      if (!cur) return cur;
      const fresh = d.items.find((i) => i.id === cur.item.id);
      return fresh ? { ...cur, item: { ...cur.item, files: fresh.files } } : cur;
    });
  }

  if (loadError) return <p className="p-8 text-slate-600">{loadError}</p>;
  if (!data || !draft) return null;
  const name = project?.name ?? "";
  const counts = data.statuses.map((s) => [s, data.items.filter((i) => i.status === s).length] as const);
  const movable = editing && data.can_create && data.items.length > 1; // 순서 손잡이 — 차트 · 목록 모두
  const canEdit = data.can_create || data.can_edit_timeline; // 편집 버튼 — 일정을 넣거나 타임라인을 고칠 수 있을 때

  return (
    <div className="mx-auto max-w-full px-8 py-8">
      {uploadDialog}
      {editing && (
        <p role="status" className="mb-4 rounded bg-blue-50 px-3 py-2 text-sm text-blue-900">{t("edit.banner")}</p>
      )}
      {data.parents.length > 0 && (
        <nav aria-label={t("board.path")} className="mb-2 flex flex-wrap items-center gap-1 text-sm text-slate-500">
          {data.parents.map((p) => (
            <span key={p.id} className="flex items-center gap-1">
              <button type="button" onClick={() => navigate(`/projects/${projectId}/timelines/${p.id}`)} className="hover:text-blue-700 hover:underline">
                {p.name}
              </button>
              <span aria-hidden>›</span>
            </span>
          ))}
        </nav>
      )}
      <div className="flex items-start gap-3">
        {editing && data.can_edit_timeline ? (
          <label className="min-w-0 flex-1">
            <span className="sr-only">{t("edit.nameLabel")}</span>
            <input
              value={nameDraft}
              maxLength={100}
              onChange={(e) => (setNameDraft(e.target.value), setEditError(null))}
              onKeyDown={(e) => e.key === "Enter" && (e.preventDefault(), finishEdit())}
              placeholder={t("board.namePlaceholder")}
              className="w-full rounded border border-slate-300 px-3 py-1.5 text-2xl font-bold text-slate-900 outline-none focus:border-blue-600"
            />
          </label>
        ) : (
          <h1 className="min-w-0 flex-1 break-words text-2xl font-bold text-slate-900">{data.name}</h1>
        )}
        {editing ? (
          <>
            {data.can_edit_timeline && (
              <button type="button" onClick={() => setRemovingTimeline(true)} className="rounded border border-slate-200 px-3 py-1.5 text-sm text-red-700 hover:bg-red-50">
                {t("board.delete")}
              </button>
            )}
            <button type="button" onClick={() => finishEdit()} disabled={busy} className="rounded bg-blue-700 px-4 py-1.5 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
              {t("edit.done")}
            </button>
          </>
        ) : (
          <>
            <button
              type="button"
              onClick={() => setExporting(true)}
              aria-label={t("exportLabel")}
              title={t("exportLabel")}
              className="flex h-9 w-10 items-center justify-center rounded-md border border-slate-200 bg-white text-slate-700 hover:border-slate-300 hover:bg-slate-100"
            >
              <Download size={18} aria-hidden />
            </button>
            {canEdit && (
              <button type="button" onClick={startEdit} className="rounded bg-blue-700 px-4 py-1.5 text-sm font-semibold text-white hover:bg-blue-800">
                {t("edit.start")}
              </button>
            )}
          </>
        )}
      </div>
      {editError && <p role="alert" className="mt-2 text-sm text-red-700">{editError}</p>}
      <header className="mt-1 flex flex-wrap items-end justify-between gap-3">
        <p className="text-sm text-slate-600">{t("subtitle", { name })}</p>
        {/* 지금 상황 — 오늘 날짜와 상태별 일정 수 (상태 이름 · 아이콘 · 색을 함께) */}
        <div className="flex flex-wrap items-center gap-2" aria-label={t("summary")}>
          <span className="rounded bg-red-50 px-2.5 py-1 text-sm font-semibold text-red-700 tabular-nums">{t("today", { date: data.today })}</span>
          {counts.map(([s, n]) => {
            const Icon = STATUS_STYLE[s].icon;
            return (
              <span key={s} className="flex items-center gap-1.5 rounded border border-slate-200 bg-white px-2.5 py-1 text-sm text-slate-700">
                <span className="h-2.5 w-2.5 rounded-sm" style={{ background: STATUS_STYLE[s].bar }} aria-hidden />
                <Icon size={14} strokeWidth={2.25} aria-hidden className={STATUS_STYLE[s].text} />
                {t(`status.${s}`)}
                <span className="font-semibold tabular-nums text-slate-900">{n}</span>
              </span>
            );
          })}
        </div>
      </header>

      <section className="mt-6">
        {data.items.length ? (
          <>
            <TimelineChart items={data.items} today={data.today} name={name} onOpen={openItem} onMove={movable ? reorder : undefined} />
            <p className="mt-2 text-xs text-slate-500">{editing ? t("openHint") : t("openHintView")}</p>
            <h2 className="mt-8 text-base font-bold text-slate-900">{t("list.title")}</h2>
            {editing && data.can_create && <p className="mt-1 text-xs text-slate-500">{t("list.moveHint")}</p>}
            {orderError && <p role="alert" className="mt-2 rounded bg-red-50 px-3 py-2 text-sm text-red-700">{orderError}</p>}
            <div className="mt-3">
              <TimelineList base={base} items={data.items} name={name} onOpen={openItem}
                onMove={movable ? reorder : undefined} />
            </div>
          </>
        ) : (
          <p className="rounded-lg border border-dashed border-slate-300 bg-white px-6 py-10 text-center text-sm text-slate-500">
            {!data.can_create ? t("emptyReadOnly") : editing ? t("empty") : t("emptyView")}
          </p>
        )}
      </section>

      {!data.can_create && <p className="mt-6 rounded bg-amber-50 px-3 py-2 text-sm text-amber-900">{t("readOnly")}</p>}
      {editing && data.can_create && (
        <section className="mt-8 rounded-lg border border-slate-200 bg-white p-5" aria-labelledby="timeline-add">
          <h2 id="timeline-add" className="text-base font-bold text-slate-900">{t("form.addTitle")}</h2>
          <form
            className="mt-3"
            onSubmit={(e) => {
              e.preventDefault();
              add();
            }}
          >
            <ItemForm draft={draft} setDraft={(d) => (setDraft(d), setAddError(null))} statuses={data.statuses} bodyMax={data.body_max} />
            <div className="mt-3">
              <p className="mb-1 text-xs font-medium text-slate-600">{t("files.title")}</p>
              <FilePicker files={newFiles} setFiles={setNewFiles} limits={limits(data)} disabled={busy} />
            </div>
            <div className="mt-3 flex items-center justify-end gap-3">
              {uploading && <p role="status" className="text-sm text-slate-600">{t("files.uploading", { name: uploading })}</p>}
              {addError && <p role="alert" className="text-sm text-red-700">{addError}</p>}
              <button type="submit" disabled={busy} className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
                {t("form.add")}
              </button>
            </div>
          </form>
        </section>
      )}

      {open && (
        <Modal title={editing && open.item.can_edit ? t("form.editTitle") : t("form.viewTitle")} onClose={() => setOpen(null)} size="lg">
          {editing && open.item.can_edit ? (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                saveOpen();
              }}
            >
              <ItemForm draft={open.draft} setDraft={(d) => setOpen({ ...open, draft: d, error: null })} statuses={data.statuses} bodyMax={data.body_max} bodyRows={9} />
              {open.item.author && <p className="mt-2 text-xs text-slate-500">{t("form.author", { name: open.item.author })}</p>}
              <ItemFiles base={base} itemId={open.item.id} files={open.item.files} canEdit limits={limits(data)} onChanged={refreshOpen} />
              {open.error && <p role="alert" className="mt-3 text-sm text-red-700">{open.error}</p>}
              <div className="mt-5 flex items-center justify-between">
                <button type="button" onClick={() => setConfirmDelete(true)} className="rounded px-3 py-2 text-sm text-red-700 hover:bg-red-50">
                  {t("form.delete")}
                </button>
                <button type="submit" disabled={busy} className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
                  {t("form.save")}
                </button>
              </div>
            </form>
          ) : (
            <div className="text-sm text-slate-700">
              <p className="font-semibold text-slate-900">{open.item.title}</p>
              <p className={`mt-1 ${STATUS_STYLE[open.item.status].text}`}>
                {t(`status.${open.item.status}`)} · {open.item.start_date} ~ {open.item.end_date} · {t("days", { n: spanDays(open.item) })}
              </p>
              {/* 내용 위 — 제목 · 상태 줄과 연한 회색 선으로 나눈다 (2026-12-18 요청자 지시) */}
              {open.item.body && <p className="mt-3 whitespace-pre-line border-t border-slate-200 pt-3">{open.item.body}</p>}
              {open.item.author && <p className="mt-3 text-xs text-slate-500">{t("form.author", { name: open.item.author })}</p>}
              <ItemFiles base={base} itemId={open.item.id} files={open.item.files} canEdit={false} limits={limits(data)} onChanged={refreshOpen} />
            </div>
          )}
        </Modal>
      )}
      {exporting && (
        <ExportDialog
          scope={{ kind: "timeline", projectId, name, timelineId: data.id, timelineName: data.name }}
          rows={rows}
          timelines={timelines}
          exporter={me.display_name}
          onClose={() => setExporting(false)}
        />
      )}
      {confirmUnsaved && (
        <ConfirmDialog title={t("edit.unsavedTitle")} confirmLabel={t("edit.discard")} danger busy={busy} onConfirm={() => finishEdit(true)} onCancel={() => setConfirmUnsaved(false)}>
          {t("edit.unsavedConfirm")}
        </ConfirmDialog>
      )}
      {removingTimeline && (
        <ConfirmDialog
          title={t("board.deleteTitle")}
          confirmLabel={t("board.delete")}
          danger
          busy={busy}
          onCancel={() => (setRemovingTimeline(false), setTimelineError(null))}
          onConfirm={async () => {
            setBusy(true);
            try {
              await api(base, { method: "DELETE" });
              setRemovingTimeline(false);
              await reloadTimelines().catch(() => {});
              navigate(`/projects/${projectId}/timelines`);
            } catch (e) {
              setTimelineError(e instanceof ApiError ? e.message : t("form.deleteFailed"));
            } finally {
              setBusy(false);
            }
          }}
        >
          {t("board.deleteConfirm", { name: data.name, n: data.items.length })}
          {timelineError && <p role="alert" className="mt-2 text-red-700">{timelineError}</p>}
        </ConfirmDialog>
      )}
      {confirmDelete && open && (
        <ConfirmDialog title={t("form.deleteTitle")} confirmLabel={t("form.delete")} danger busy={busy} onConfirm={deleteOpen} onCancel={() => setConfirmDelete(false)}>
          {t("form.deleteConfirm", { title: open.item.title })}
        </ConfirmDialog>
      )}
    </div>
  );
}
