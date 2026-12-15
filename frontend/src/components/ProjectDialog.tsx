"use client";

import { useEffect, useState, type FormEvent } from "react";
import { useTranslations } from "next-intl";
import { TriangleAlert } from "lucide-react";
import { Modal } from "@/components/Modal";
import { ErrorText, TextInput } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { formatKst } from "@/lib/types";
import { AvatarPicker } from "@/components/ProjectAvatar";
import type { ProjectAvatarValue } from "@/lib/projectAvatar";

// 프로젝트 만들기 · 관리 (관리자, FR-111 ~ 114, docs/design/06 §4-16). 판정은 서버가 한다.

type Editor = { user_id: number; login_id: string; display_name: string; granted_by_name: string; granted_at: string };
type Detail = { id: number; name: string; avatar: ProjectAvatarValue; labels: string[]; page_count: number; trashed_count: number; editors: Editor[]; personal: { mine: boolean } | null };
type UserRow = { id: number; login_id: string; display_name: string };

function message(e: unknown, fallback: string): string {
  return e instanceof ApiError ? e.message : fallback;
}

/** 새 프로젝트 — 이름 · 아바타 */
export function NewProjectDialog({ onCreated, onClose }: { onCreated: (id: number) => void; onClose: () => void }) {
  const t = useTranslations("pages.projectDialog");
  const tc = useTranslations("common");
  const [name, setName] = useState("");
  const [avatar, setAvatar] = useState<ProjectAvatarValue>({ color: null, icon: null });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ id: number }>("/api/projects", { method: "POST", body: { name, avatar } });
      onCreated(r.id);
    } catch (err) {
      setError(message(err, t("createFailed")));
      setBusy(false);
    }
  }

  return (
    <Modal title={t("newTitle")} onClose={onClose}>
      <form onSubmit={submit} className="space-y-4">
        <ErrorText>{error}</ErrorText>
        <label className="block">
          <span className="mb-1 block text-sm font-medium text-slate-700">{t("name")}</span>
          <TextInput value={name} onChange={(e) => setName(e.target.value)} required autoFocus maxLength={100} />
        </label>
        <div>
          <span className="mb-1.5 block text-sm font-medium text-slate-700">{t("avatar")}</span>
          {/* 번호가 아직 없어 기본 색은 첫 번째 색으로 보인다 */}
          <AvatarPicker id={1} name={name} value={avatar} onChange={setAvatar} />
        </div>
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="rounded px-4 py-2 text-sm text-slate-700 hover:bg-slate-100">{tc("cancel")}</button>
          <button type="submit" disabled={busy || !name.trim()} className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
            {t("create")}
          </button>
        </div>
      </form>
    </Modal>
  );
}

/** 프로젝트 관리 — 이름 바꾸기 · 아바타 · 프로젝트 편집자 · 지우기 */
export function ManageProjectDialog({ projectId, onChanged, onDeleted, onClose }: { projectId: number; onChanged: () => void; onDeleted: () => void; onClose: () => void }) {
  const t = useTranslations("pages.projectDialog");
  const tp = useTranslations("pages");
  const tc = useTranslations("common");
  const [detail, setDetail] = useState<Detail | null>(null);
  const [users, setUsers] = useState<UserRow[]>([]);
  const [name, setName] = useState("");
  const [avatar, setAvatar] = useState<ProjectAvatarValue>({ color: null, icon: null });
  const [labels, setLabels] = useState<string[]>([]);
  const [labelDraft, setLabelDraft] = useState("");
  const [pick, setPick] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [typed, setTyped] = useState("");
  const [finalAsk, setFinalAsk] = useState(false); // 이름을 맞게 입력한 뒤 마지막으로 묻는 팝업 (FR-112-2)
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  useEffect(() => {
    api<Detail>(`/api/projects/${projectId}`)
      .then((d) => {
        setDetail(d);
        setName(d.name);
        setAvatar(d.avatar);
        setLabels(d.labels);
      })
      .catch((e) => setError(message(e, tp("loadFailed"))));
    api<UserRow[]>("/api/users").then(setUsers).catch(() => {});
  }, [projectId, tp]);

  async function run(fn: () => Promise<void>, done?: string) {
    setError(null);
    setNote(null);
    try {
      await fn();
      if (done) setNote(done);
    } catch (e) {
      setError(message(e, t("actionFailed")));
    }
  }

  const rename = (e: FormEvent) => {
    e.preventDefault();
    run(async () => {
      await api(`/api/projects/${projectId}`, { method: "PATCH", body: { name } });
      setDetail((d) => (d ? { ...d, name: name.trim() } : d));
      onChanged();
    }, t("renamed"));
  };

  const saveAvatar = () =>
    run(async () => {
      const r = await api<{ avatar: ProjectAvatarValue }>(`/api/projects/${projectId}/avatar`, { method: "PUT", body: avatar });
      setDetail((d) => (d ? { ...d, avatar: r.avatar } : d));
      onChanged();
    }, t("avatarSaved"));

  // 레이블 — 화면에서 모아 두었다가 한 번에 저장한다. 꼴 판정은 서버 (project_labels.py)
  const addLabel = () => {
    const t = labelDraft.normalize("NFC").trim().toLowerCase();
    if (t && !labels.includes(t)) setLabels([...labels, t]);
    setLabelDraft("");
  };
  const saveLabels = () =>
    run(async () => {
      const r = await api<{ labels: string[] }>(`/api/projects/${projectId}/labels`, { method: "PUT", body: { labels } });
      setLabels(r.labels);
      setDetail((d) => (d ? { ...d, labels: r.labels } : d));
      onChanged();
    }, t("labelsSaved"));

  const grant = () =>
    run(async () => {
      const r = await api<{ editors: Editor[] }>(`/api/projects/${projectId}/editors`, { method: "POST", body: { user_id: Number(pick) } });
      setDetail((d) => (d ? { ...d, editors: r.editors } : d));
      setPick("");
      onChanged();
    });

  const revoke = (userId: number) =>
    run(async () => {
      const r = await api<{ editors: Editor[] }>(`/api/projects/${projectId}/editors/${userId}`, { method: "DELETE" });
      setDetail((d) => (d ? { ...d, editors: r.editors } : d));
      onChanged();
    });

  // 실패하면 마지막 확인 팝업 안에 이유를 보인다 — 뒤 팝업에 적으면 가려져 보이지 않는다
  const remove = async () => {
    setDeleting(true);
    setDeleteError(null);
    try {
      await api(`/api/projects/${projectId}`, { method: "DELETE", body: { confirm_name: typed } });
      onDeleted();
    } catch (e) {
      setDeleteError(message(e, t("deleteFailed")));
      setDeleting(false);
    }
  };
  const askFinal = () => {
    setDeleteError(null);
    setFinalAsk(true);
  };

  const editorIds = new Set(detail?.editors.map((e) => e.user_id));
  // 휴지통의 페이지는 막지 않는다 — 지울 때 함께 완전히 지운다 (서버도 같은 기준)
  const empty = detail ? detail.page_count === 0 : false;

  return (
    <>
    <Modal title={detail ? t("manageTitleWithName", { name: detail.name }) : t("manageTitle")} onClose={onClose} size="lg">
      <div className="space-y-6 text-sm">
        <ErrorText>{error}</ErrorText>
        {note && <p className="rounded bg-emerald-50 px-3 py-2 text-emerald-900">{note}</p>}

        <section className="space-y-2">
          <h3 className="font-semibold text-slate-900">{t("name")}</h3>
          <form onSubmit={rename} className="flex gap-2">
            {/* 불러오기 전에는 잠근다 — 먼저 친 글자를 불러온 이름이 덮어쓰지 않게 */}
            <TextInput value={name} onChange={(e) => setName(e.target.value)} maxLength={100} aria-label={t("nameLabel")} disabled={!detail} />
            <button type="submit" disabled={!detail || !name.trim() || name.trim() === detail.name} className="shrink-0 rounded bg-blue-700 px-3 py-2 font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
              {t("rename")}
            </button>
          </form>
        </section>

        <section className="space-y-2">
          <h3 className="font-semibold text-slate-900">{t("avatar")}</h3>
          {detail && (
            <>
              <AvatarPicker id={projectId} name={name.trim() || detail.name} value={avatar} onChange={setAvatar} />
              <div className="flex justify-end">
                <button type="button" onClick={saveAvatar}
                  disabled={avatar.color === detail.avatar.color && avatar.icon === detail.avatar.icon}
                  className="rounded bg-blue-700 px-3 py-2 font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
                  {t("saveAvatar")}
                </button>
              </div>
            </>
          )}
        </section>

        <section className="space-y-2">
          <h3 className="font-semibold text-slate-900">{t("labels")}</h3>
          <p className="text-xs text-slate-500">{t("labelsHint")}</p>
          {detail && (
            <>
              <div className="flex flex-wrap items-center gap-1.5">
                {labels.map((l) => (
                  <span key={l} className="inline-flex items-center gap-1 rounded bg-slate-100 py-0.5 pl-2 pr-1 text-xs text-slate-700 ring-1 ring-slate-200">
                    {l}
                    <button type="button" onClick={() => setLabels(labels.filter((x) => x !== l))} aria-label={t("removeLabel", { label: l })}
                      className="flex h-4 w-4 items-center justify-center rounded text-slate-500 hover:bg-slate-200 hover:text-slate-900">×</button>
                  </span>
                ))}
                {labels.length === 0 && <span className="text-xs text-slate-400">{t("noLabels")}</span>}
              </div>
              <div className="flex gap-2">
                <TextInput
                  value={labelDraft}
                  onChange={(e) => setLabelDraft(e.target.value.replace(/\s/g, ""))}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      addLabel();
                    }
                  }}
                  maxLength={40}
                  placeholder={t("labelPlaceholder")}
                  aria-label={t("newLabel")}
                />
                <button type="button" onClick={addLabel} disabled={!labelDraft.trim()}
                  className="shrink-0 rounded border border-slate-300 px-3 py-2 text-slate-700 hover:bg-slate-100 disabled:opacity-50">
                  {t("add")}
                </button>
                <button type="button" onClick={saveLabels}
                  disabled={labels.join("\n") === detail.labels.join("\n")}
                  className="shrink-0 rounded bg-blue-700 px-3 py-2 font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
                  {t("saveLabels")}
                </button>
              </div>
            </>
          )}
        </section>

        {/* 개인 스페이스에는 편집자를 둘 수 없다 (FR-145) */}
        {detail && !detail.personal && (
        <section className="space-y-2">
          <h3 className="font-semibold text-slate-900">{t("editors")}</h3>
          <p className="text-slate-600">{t("editorsDesc")}</p>
          <ul className="divide-y divide-slate-100 rounded border border-slate-200">
            {detail?.editors.length === 0 && <li className="px-3 py-2 text-slate-500">{t("noEditors")}</li>}
            {detail?.editors.map((e) => (
              <li key={e.user_id} className="flex items-center gap-3 px-3 py-2">
                <span className="min-w-0 flex-1">
                  <span className="font-medium text-slate-800">{e.display_name}</span> <span className="text-slate-500">{e.login_id}</span>
                  <span className="block text-xs text-slate-500">{e.granted_by_name} · {formatKst(e.granted_at)}</span>
                </span>
                <button type="button" onClick={() => revoke(e.user_id)} className="rounded px-2 py-1 text-xs text-red-700 hover:bg-red-50">
                  {t("remove")}
                </button>
              </li>
            ))}
          </ul>
          <div className="flex gap-2">
            <select value={pick} onChange={(e) => setPick(e.target.value)} aria-label={t("pickLabel")} className="h-9 min-w-0 flex-1 rounded border border-slate-300 bg-white px-2">
              <option value="">{t("pickPlaceholder")}</option>
              {users.filter((u) => !editorIds.has(u.id)).map((u) => (
                <option key={u.id} value={u.id}>
                  {u.display_name} ({u.login_id})
                </option>
              ))}
            </select>
            <button type="button" onClick={grant} disabled={!pick} className="shrink-0 rounded bg-blue-700 px-3 py-2 font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
              {t("grant")}
            </button>
          </div>
        </section>
        )}

        <section className="space-y-2">
          <h3 className="font-semibold text-slate-900">{t("deleteSection")}</h3>
          {detail && !empty && (
            <div role="note" className="flex gap-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3">
              <TriangleAlert size={18} strokeWidth={2.25} aria-hidden className="mt-0.5 shrink-0 text-amber-600" />
              <div className="space-y-1">
                <p className="font-semibold text-amber-900">{t("cannotDelete")}</p>
                <p className="text-amber-900">
                  {t.rich("pagesLeft", { count: detail.page_count, b: (chunks) => <b className="tabular-nums">{chunks}</b> })}
                </p>
                <p className="text-amber-800">{t("pagesLeftHint")}</p>
                {detail.trashed_count > 0 && (
                  <p className="text-xs text-amber-700">
                    {t("trashedNote", { count: detail.trashed_count })}
                  </p>
                )}
              </div>
            </div>
          )}
          {empty && !confirmDelete && (
            <button type="button" onClick={() => setConfirmDelete(true)} className="rounded border border-red-300 px-3 py-2 text-red-700 hover:bg-red-50">
              {t("deleteSpace")}
            </button>
          )}
          {/* 이름을 따라 입력하고(FR-112-1, 서버도 확인) 마지막 확인까지 해야 지운다 (FR-112-2) */}
          {empty && confirmDelete && detail && (
            <form
              className="space-y-2 rounded border border-red-200 bg-red-50 p-3"
              onSubmit={(e) => {
                e.preventDefault();
                if (typed.trim() === detail.name) askFinal();
              }}
            >
              <p className="text-red-900">
                {t("irreversible")}
                {detail.trashed_count > 0 && t("trashedAlso", { count: detail.trashed_count })}
                {t.rich("typeName", { name: () => <b className="select-all rounded bg-white px-1 font-mono">{detail.name}</b> })}
              </p>
              <TextInput value={typed} onChange={(e) => setTyped(e.target.value)} autoFocus aria-label={t("confirmNameLabel")} placeholder={detail.name} />
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setConfirmDelete(false);
                    setTyped("");
                  }}
                  className="rounded px-3 py-1.5 text-slate-700 hover:bg-white"
                >
                  {tc("cancel")}
                </button>
                <button type="submit" disabled={typed.trim() !== detail.name} className="rounded bg-red-700 px-3 py-1.5 font-semibold text-white hover:bg-red-800 disabled:opacity-40">
                  {t("next")}
                </button>
              </div>
            </form>
          )}
        </section>
      </div>
    </Modal>
    {finalAsk && detail && (
      <Modal title={t("finalTitle")} onClose={() => !deleting && setFinalAsk(false)}>
        <div className="space-y-4 text-sm">
          <ErrorText>{deleteError}</ErrorText>
          <p className="text-slate-700">
            {t.rich("finalBody", { name: detail.name, b: (chunks) => <b className="break-all text-slate-900">{chunks}</b> })}
          </p>
          <div className="flex justify-end gap-2">
            {/* 처음 초점은 취소 — 이름 입력에서 Enter 를 한 번 더 눌러도 지워지지 않게 */}
            <button type="button" autoFocus disabled={deleting} onClick={() => setFinalAsk(false)} className="rounded border border-slate-300 px-4 py-2 text-slate-700 hover:bg-slate-100 disabled:opacity-50">
              {tc("cancel")}
            </button>
            <button type="button" disabled={deleting} onClick={remove} className="rounded bg-red-700 px-4 py-2 font-semibold text-white hover:bg-red-800 disabled:opacity-50">
              {deleting ? t("deleting") : tc("delete")}
            </button>
          </div>
        </div>
      </Modal>
    )}
    </>
  );
}
