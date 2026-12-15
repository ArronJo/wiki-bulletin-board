"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import { useParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { api, ApiError } from "@/lib/api";
import { formatKst, type PageDetail } from "@/lib/types";
import { useShell } from "@/components/WikiShell";
import { RichContent } from "@/components/RichContent";
import { Breadcrumb } from "@/components/PageHeader";
import { DeleteDialog } from "@/components/DeleteDialog";
import { EditorsDialog } from "@/components/EditorsDialog";
import { CommentsSection } from "@/components/CommentsSection";
import { ExportDialog } from "@/components/ExportDialog";
import { MoveProjectDialog } from "@/components/MoveProjectDialog";
import { PAGE_WIDTH_CLASS, PageWidthToggle } from "@/components/PageWidthToggle";
import { PageStarButton } from "@/components/PageStarButton";
import { FindInPage } from "@/components/FindInPage";
import { PageFilesDialog } from "@/components/files/PageFilesDialog";

// 페이지 보기 (FR-11~14, docs/design/06 §3)
export default function PageView() {
  const t = useTranslations("pages");
  const tc = useTranslations("common");
  const { id } = useParams<{ id: string }>();
  const { navigate, openNewPage, reloadTree, reloadProjects, rows, me, readOnlySpace } = useShell();
  const [moveOpen, setMoveOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [editorsOpen, setEditorsOpen] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const [filesOpen, setFilesOpen] = useState(false);
  const [menuError, setMenuError] = useState<string | null>(null);
  // 응답이 어느 id 의 것인지 함께 둔다 — id 가 바뀌면 옛 페이지를 보여 주지 않는다
  const [loaded, setLoaded] = useState<{ id: string; page?: PageDetail; error?: string } | null>(null);
  const page = loaded?.id === id ? (loaded.page ?? null) : null;
  const error = loaded?.id === id ? (loaded.error ?? null) : null;
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  const contentRef = useRef<HTMLDivElement>(null); // 검색어 찾기(FR-163)가 본문을 찾는 곳

  useEffect(() => {
    api<PageDetail>(`/api/pages/${id}`)
      .then((p) => setLoaded({ id, page: p }))
      .catch((e) => setLoaded({ id, error: e instanceof ApiError ? e.message : t("loadFailed") }));
  }, [id, t]);

  useEffect(() => {
    if (!menuOpen) return;
    const close = (e: MouseEvent) => {
      if (!menuRef.current?.contains(e.target as Node)) setMenuOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [menuOpen]);

  if (error) return <p className="p-8 text-slate-600">{error}</p>;
  if (!page) return <p className="p-8 text-slate-400">{tc("loading")}</p>;

  return (
    <article className={`mx-auto ${PAGE_WIDTH_CLASS[page.width_mode]} px-10 py-6`}>
      <Breadcrumb page={page} />
      <div className="mt-4 flex items-start gap-3">
        <h1 className="min-w-0 flex-1 break-words text-[2.125rem] font-bold leading-tight tracking-tight text-slate-900">{page.title}</h1>
        {page.can_star && <PageStarButton key={page.id} pageId={page.id} title={page.title} starred={page.starred} size={20} />}
        {page.can_edit && (
          <PageWidthToggle
            pageId={page.id}
            value={page.width_mode}
            onChange={(width_mode) => setLoaded({ id, page: { ...page, width_mode } })}
            onError={setMenuError}
          />
        )}
        {page.can_edit && (
          <button
            type="button"
            onClick={() => navigate(`/pages/${page.id}/edit`)}
            className="rounded bg-blue-700 px-4 py-1.5 text-sm font-semibold text-white hover:bg-blue-800"
          >
            {t("view.edit")}
          </button>
        )}
        <div className="relative" ref={menuRef}>
          <button
            type="button"
            aria-label={t("view.more")}
            aria-haspopup="menu"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen((v) => !v)}
            className={`flex h-9 w-10 items-center justify-center rounded-md border text-slate-700 transition-colors hover:border-slate-300 hover:bg-slate-100 hover:text-slate-900 ${menuOpen ? "border-slate-300 bg-slate-100" : "border-slate-200 bg-white"}`}
          >
            {/* 글자 '⋯' 는 글꼴마다 가늘어 잘 안 보인다 — 점 세 개를 직접 그린다 */}
            <svg aria-hidden width="20" height="20" viewBox="0 0 24 24" fill="currentColor">
              <circle cx="5" cy="12" r="2.5" />
              <circle cx="12" cy="12" r="2.5" />
              <circle cx="19" cy="12" r="2.5" />
            </svg>
          </button>
          {menuOpen && (
            <div role="menu" className="absolute right-0 z-20 mt-1 w-44 rounded border border-slate-200 bg-white py-1 shadow-lg">
              {/* 남의 개인 스페이스에는 페이지를 만들 수 없다 */}
              {!readOnlySpace && (
                <button
                  role="menuitem"
                  type="button"
                  onClick={() => {
                    setMenuOpen(false);
                    openNewPage({ id: page.id, title: page.title });
                  }}
                  className="block w-full px-4 py-2 text-left text-sm text-slate-700 hover:bg-slate-100"
                >
                  {t("view.newChild")}
                </button>
              )}
              <button
                role="menuitem"
                type="button"
                onClick={() => {
                  setMenuOpen(false);
                  navigate(`/pages/${page.id}/history`);
                }}
                className="block w-full px-4 py-2 text-left text-sm text-slate-700 hover:bg-slate-100"
              >
                {t("view.history")}
              </button>
              {/* 개인 스페이스에는 편집 권한을 줄 수 없다 (privacy.ensure_no_grants) */}
              {!page.project.personal && (
                <button
                  role="menuitem"
                  type="button"
                  onClick={() => {
                    setMenuOpen(false);
                    setEditorsOpen(true);
                  }}
                  className="block w-full px-4 py-2 text-left text-sm text-slate-700 hover:bg-slate-100"
                >
                  {t("view.editors")}
                </button>
              )}
              <button
                role="menuitem"
                type="button"
                onClick={() => {
                  setMenuOpen(false);
                  setExportOpen(true);
                }}
                className="block w-full px-4 py-2 text-left text-sm text-slate-700 hover:bg-slate-100"
              >
                {t("view.export")}
              </button>
              {/* 이 페이지에 올린 파일 (FR-167) */}
              <button
                role="menuitem"
                type="button"
                onClick={() => {
                  setMenuOpen(false);
                  setFilesOpen(true);
                }}
                className="block w-full px-4 py-2 text-left text-sm text-slate-700 hover:bg-slate-100"
              >
                {t("files.menu")}
              </button>
              {page.can_move && (
                <button
                  role="menuitem"
                  type="button"
                  onClick={() => {
                    setMenuOpen(false);
                    setMoveOpen(true);
                  }}
                  className="block w-full px-4 py-2 text-left text-sm text-slate-700 hover:bg-slate-100"
                >
                  {t("view.moveSpace")}
                </button>
              )}
              {page.can_duplicate && (
                <button
                  role="menuitem"
                  type="button"
                  onClick={async () => {
                    setMenuOpen(false);
                    setMenuError(null);
                    try {
                      const r = await api<{ id: number }>(`/api/pages/${page.id}/duplicate`, { method: "POST" });
                      await reloadTree();
                      navigate(`/pages/${r.id}`);
                    } catch (e) {
                      setMenuError(e instanceof ApiError ? e.message : t("view.duplicateFailed"));
                    }
                  }}
                  className="block w-full px-4 py-2 text-left text-sm text-slate-700 hover:bg-slate-100"
                >
                  {t("view.duplicate")}
                </button>
              )}
              {page.can_delete && (
                <button
                  role="menuitem"
                  type="button"
                  onClick={() => {
                    setMenuOpen(false);
                    setDeleting(true);
                  }}
                  className="block w-full px-4 py-2 text-left text-sm text-red-700 hover:bg-red-50"
                >
                  {tc("delete")}
                </button>
              )}
            </div>
          )}
        </div>
      </div>
      <p className="mt-2 text-sm text-slate-500">
        {t("view.author", { name: page.author.name })}
        {page.read_only && <span className="ml-2 rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-600">{t("view.readOnly")}</span>}
        {page.source_author && <span className="ml-2 rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-600" title={t("sourceAuthorTitle")}>{t("sourceAuthor", { name: page.source_author })}</span>}
        <span className="mx-2">·</span>
        {t("view.modified", { name: page.updated_by.name, time: formatKst(page.updated_at) })}
      </p>
      {menuError && <p role="alert" className="mt-2 text-sm text-red-700">{menuError}</p>}
      {page.can_edit && page.has_draft && (
        <p className="mt-3 rounded bg-amber-50 px-3 py-2 text-sm text-amber-900">
          {t("view.draftNotice")}{" "}
          <button type="button" onClick={() => navigate(`/pages/${page.id}/edit`)} className="font-semibold underline">
            {t("view.draftContinue")}
          </button>
        </p>
      )}
      <hr className="my-6 border-slate-200" />
      <div ref={contentRef}>
        <RichContent content={page.body} pageId={page.id} onNavigate={navigate} />
      </div>
      <Suspense fallback={null}>
        <FindInPage key={page.id} rootRef={contentRef} ready={!!page} />
      </Suspense>
      <CommentsSection key={page.id} pageId={page.id} />
      {exportOpen && <ExportDialog scope={{ kind: "page", page }} rows={rows} exporter={me.display_name} onClose={() => setExportOpen(false)} />}
      {filesOpen && <PageFilesDialog pageId={page.id} onClose={() => setFilesOpen(false)} />}
      {moveOpen && (
        <MoveProjectDialog
          page={page}
          onClose={() => setMoveOpen(false)}
          onMoved={async () => {
            setMoveOpen(false);
            await reloadTree();
            reloadProjects().catch(() => {});
            api<PageDetail>(`/api/pages/${id}`).then((p) => setLoaded({ id, page: p })).catch(() => {});
          }}
        />
      )}
      {editorsOpen && <EditorsDialog page={page} onClose={() => setEditorsOpen(false)} onNavigate={navigate} />}
      {deleting && (
        <DeleteDialog
          page={page}
          onCancel={() => setDeleting(false)}
          onDeleted={async () => {
            setDeleting(false);
            await reloadTree();
            // 상위가 없으면 그 페이지의 프로젝트로 — 프로젝트 첫 화면이 남은 첫 페이지를 연다 ('/' 는 프로젝트 선택 화면)
            navigate(page.parent_id ? `/pages/${page.parent_id}` : `/projects/${page.project.id}`);
          }}
        />
      )}
    </article>
  );
}
