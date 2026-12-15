"use client";

import { useEffect, useMemo, useState } from "react";
import { useTranslations } from "next-intl";
import { Modal } from "@/components/Modal";
import { api, ApiError } from "@/lib/api";
import { ErrorText } from "@/components/ui";

// 편집 권한 (FR-51-1 ~ 51-3, docs/design/06 §4-11). 누구나 볼 수 있고, 주고 빼기는 등록자만 (판정은 서버).
// 상위 페이지에서 받은 권한은 이 페이지에도 이어진다 — 여기서는 뺄 수 없고 그 페이지에서 뺀다.

type Person = { user_id: number; login_id: string; display_name: string };
type Editors = {
  can_grant?: boolean;
  author_id?: number;
  direct: (Person & { granted_by_name: string; granted_at: string })[];
  inherited: (Person & { from_page: { id: number; title: string } })[];
};
type DirUser = { id: number; login_id: string; display_name: string };

export function EditorsDialog({
  page,
  onClose,
  onNavigate,
}: {
  page: { id: number; title: string };
  onClose: () => void;
  onNavigate: (href: string) => void;
}) {
  const t = useTranslations("pages");
  const [data, setData] = useState<Editors | null>(null);
  const [users, setUsers] = useState<DirUser[]>([]);
  const [pick, setPick] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<Editors>(`/api/pages/${page.id}/editors`)
      .then((d) => {
        setData(d);
        if (d.can_grant) api<DirUser[]>("/api/users").then(setUsers).catch(() => {});
      })
      .catch((e) => setError(e instanceof ApiError ? e.message : t("loadFailed")));
  }, [page.id, t]);

  const canGrant = !!data?.can_grant;
  const choices = useMemo(() => {
    const taken = new Set(data?.direct.map((d) => d.user_id));
    return users.filter((u) => u.id !== data?.author_id && !taken.has(u.id));
  }, [users, data]);

  async function change(run: () => Promise<Editors>) {
    setBusy(true);
    setError(null);
    try {
      const next = await run();
      setData((d) => (d ? { ...d, ...next } : d));
      setPick("");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("editorsDialog.changeFailed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title={t("editorsDialog.title")} onClose={onClose} size="lg">
      <div className="space-y-4">
        <div>
          <p className="text-sm text-slate-600">
            {t("editorsDialog.desc", { title: page.title })}
          </p>
        </div>
        <ErrorText>{error}</ErrorText>

        <section>
          <h3 className="text-sm font-semibold text-slate-800">{t("editorsDialog.direct")}</h3>
          {data && data.direct.length === 0 && <p className="mt-1 text-sm text-slate-500">{t("editorsDialog.none")}</p>}
          <ul className="mt-1 divide-y divide-slate-100">
            {data?.direct.map((e) => (
              <li key={e.user_id} className="flex items-center gap-2 py-1.5 text-sm">
                <span className="flex-1 text-slate-800">
                  {e.display_name} <span className="text-slate-500">({e.login_id})</span>
                </span>
                {canGrant && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => change(() => api<Editors>(`/api/pages/${page.id}/editors/${e.user_id}`, { method: "DELETE" }))}
                    className="rounded px-2 py-0.5 text-xs text-red-700 hover:bg-red-50 disabled:opacity-40"
                  >
                    {t("editorsDialog.remove")}
                  </button>
                )}
              </li>
            ))}
          </ul>
          {canGrant && (
            <div className="mt-2 flex gap-2">
              <select
                aria-label={t("editorsDialog.pickLabel")}
                value={pick}
                onChange={(e) => setPick(e.target.value)}
                className="h-9 flex-1 rounded border border-slate-300 bg-white px-2 text-sm"
              >
                <option value="">{t("editorsDialog.pickPlaceholder")}</option>
                {choices.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.display_name} ({u.login_id})
                  </option>
                ))}
              </select>
              <button
                type="button"
                disabled={!pick || busy}
                onClick={() => change(() => api<Editors>(`/api/pages/${page.id}/editors`, { method: "POST", body: { user_id: Number(pick) } }))}
                className="rounded bg-blue-700 px-3 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-40"
              >
                {t("editorsDialog.grant")}
              </button>
            </div>
          )}
        </section>

        {data && data.inherited.length > 0 && (
          <section>
            <h3 className="text-sm font-semibold text-slate-800">{t("editorsDialog.inherited")}</h3>
            <ul className="mt-1 divide-y divide-slate-100">
              {data.inherited.map((e) => (
                <li key={`${e.from_page.id}-${e.user_id}`} className="flex items-center gap-2 py-1.5 text-sm">
                  <span className="flex-1 text-slate-800">
                    {e.display_name} <span className="text-slate-500">({e.login_id})</span>
                  </span>
                  <a
                    href={`/pages/${e.from_page.id}`}
                    onClick={(ev) => {
                      ev.preventDefault();
                      onClose();
                      onNavigate(`/pages/${e.from_page.id}`);
                    }}
                    className="truncate text-xs text-blue-700 hover:underline"
                  >
                    {e.from_page.title}
                  </a>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </Modal>
  );
}
