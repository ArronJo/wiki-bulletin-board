"use client";

import { useEffect, useRef } from "react";
import { useParams, useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useShell } from "@/components/WikiShell";

// 프로젝트 첫 화면 — 첫 최상위 페이지로 보낸다. 페이지가 없으면 안내 (docs/design/06 §4-15)
export default function ProjectHome() {
  const t = useTranslations("pages.projectHome");
  const { id } = useParams<{ id: string }>();
  const { tree, treeLoaded, projects, openNewPage, readOnlySpace } = useShell();
  const router = useRouter();
  const first = tree[0]?.id;
  const project = projects.find((p) => p.id === Number(id));
  const decided = useRef(false);

  // 트리를 처음 받았을 때 한 번만 정한다 — 여기서 새 페이지를 만들면 편집 화면으로 가야 하므로
  useEffect(() => {
    if (!treeLoaded || decided.current) return;
    decided.current = true;
    if (first !== undefined) router.replace(`/pages/${first}`);
  }, [treeLoaded, first, router]);

  if (project?.locked)
    return (
      <div className="mx-auto max-w-xl px-8 py-24 text-center">
        <h1 className="text-xl font-bold text-slate-900">{t("locked", { name: project.name })}</h1>
        <p className="mt-2 text-sm text-slate-600">
          {project.locked === "export" ? t("lockedExport") : t("lockedImport")}
        </p>
      </div>
    );
  if (!treeLoaded || first !== undefined) return null;
  if (projects.length && !project) return <p className="p-8 text-slate-600">{t("notFound")}</p>;
  return (
    <div className="mx-auto max-w-xl px-8 py-24 text-center">
      <h1 className="text-xl font-bold text-slate-900">{t("empty", { name: project?.name ?? "" })}</h1>
      {readOnlySpace ? (
        <p className="mt-2 text-sm text-slate-600">{t("readOnly")}</p>
      ) : (
        <>
          <p className="mt-2 text-sm text-slate-600">{t("startHint")}</p>
          <button type="button" onClick={() => openNewPage(null)} className="mt-6 rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800">
            {t("newPage")}
          </button>
        </>
      )}
    </div>
  );
}
