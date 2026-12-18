"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useParams, useRouter } from "next/navigation";
import { EditorContent, useEditor, type Editor } from "@tiptap/react";
import { useLocale, useTranslations } from "next-intl";
import { HocuspocusProvider } from "@hocuspocus/provider";
import { api, ApiError, clientMessages, noteApiActivity } from "@/lib/api";
import type { PageDetail } from "@/lib/types";
import { MESSAGES } from "../../../../../../messages";
import { takeMdImport } from "@/lib/mdImport";
import { wikiExtensions } from "@/lib/extensions";
import { dropUnsavableImages, insertImages, type NewImage } from "@/lib/imageRow";
import { CircleAlert, Info, X } from "lucide-react";
import { useCheckedUpload } from "@/components/CheckedUpload";
import { useShell } from "@/components/WikiShell";
import { EditorToolbar } from "@/components/EditorToolbar";
import { PAGE_WIDTH_CLASS, PageWidthToggle } from "@/components/PageWidthToggle";
import { MapDialog, type MapValue } from "@/components/MapDialog";
import { LinkDialog } from "@/components/LinkDialog";
import { ExternalImageDialog } from "@/components/ExternalImageDialog";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { Modal } from "@/components/Modal";
import { Breadcrumb } from "@/components/PageHeader";
import { useFeatures } from "@/lib/features";
import { insertCard } from "@/lib/linkView";
import { LinkMenu } from "@/components/LinkMenu";

// 페이지 편집 — 공동 편집 (FR-21~27 · FR-21-2 ~ 21-5, docs/design/06 §4-4, docs/design/03 §10)
//
// - 같은 페이지를 연 화면끼리 본문 · 제목을 글자 단위로 주고받는다 (동기화 서버 /collab).
// - 내용은 서버의 공동 초안에 계속 맡겨진다 — 창을 닫아도 남는다. 버전은 '저장' 을 누를 때만 생긴다.
// - 연결 · 권한 판정은 서버가 한다. 동기화 서버에 닿지 못하면 편집하지 않는다 (혼자 쓰는 방식으로 몰래 넘어가지 않는다).

const KEEPALIVE_EVERY_MS = 5 * 60 * 1000; // 미사용 로그아웃 시간보다 충분히 짧게 (FR-27)
const WARN_BEFORE_END_MS = 10 * 60 * 1000; // 로그인 유지 시간이 이만큼 남으면 알린다 (FR-27-1)
const IMAGE_TYPES = ["image/png", "image/jpeg", "image/gif", "image/webp"];
const SEED_RETRY_MS = 1500;
const FLUSH_WAIT_MS = 3000;
// 다른 사람의 저장을 기다리는 최대 시간 — 넘으면 팝업에 '응답 없음' 을 보인다 (팝업은 사용자가 닫는다)
const SAVE_WAIT_MS = 10_000;

/** 다른 편집자의 저장 알림 (FR-21-6). 열려 있는 동안 입력을 잠그고, 사용자가 닫아야 풀린다 */
type SaveNotice = { state: "saving" | "done" | "failed" | "timeout"; name: string; version?: number; reason?: string; at: number };
// 서버 사본: collab/server.mjs PEER_COLORS — 다른 사람에게 보이는 색은 서버가 사용자 번호로 다시 정한다 (보안 점검 F13). 바꿀 때 함께 바꾼다
const COLORS = ["#2563eb", "#db2777", "#16a34a", "#ea580c", "#7c3aed", "#0891b2", "#ca8a04", "#dc2626"];

/** 새 페이지의 임시 제목인가 — 어느 언어로 만들었든 ('제목 없음' · 'Untitled', 같은 제목이 있으면 뒤에 ' (2)' …) */
const UNTITLED = Object.values(MESSAGES).map((m) => m.shell.newPageTitle);
function isUntitled(title: string): boolean {
  const base = title.replace(/ \(\d+\)$/, "");
  return UNTITLED.includes(base);
}

type Uploaded = { url: string; kind: "image" | "file"; name: string; size: number };

/** 파일을 올린다. 서버가 내용을 보고 이미지(kind "image")인지 첨부 파일(kind "file")인지 정한다 — 실행 파일은 거절 */
async function uploadFile(pageId: number, file: File): Promise<Uploaded> {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch(`/api/pages/${pageId}/images`, { method: "POST", body: form, credentials: "same-origin" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(res.status, String(data.code ?? res.status), String(data.message ?? clientMessages().editor.edit.uploadFailed));
  noteApiActivity();
  return { url: String(data.url), kind: data.kind === "file" ? "file" : "image", name: String(data.name ?? file.name), size: Number(data.size ?? file.size) };
}

async function uploadImage(pageId: number, file: File): Promise<string> {
  return (await uploadFile(pageId, file)).url;
}

type Status = "connecting" | "connected" | "disconnected" | "denied";

/** 문구 속 굵은 글자 (t.rich) */
const b = (chunks: ReactNode) => <b>{chunks}</b>;

export default function PageEdit() {
  const { id } = useParams<{ id: string }>();
  const pageId = Number(id);
  const router = useRouter();
  const t = useTranslations("editor");
  const tc = useTranslations("common");
  const tShell = useTranslations("shell");
  const locale = useLocale();
  const { me, navigate, reloadTree } = useShell();
  const [page, setPage] = useState<PageDetail | null>(null);
  const [title, setTitle] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [mdNotice, setMdNotice] = useState<string | null>(null); // 업로드 페이지로 넣은 파일 이름 (FR-162)
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [uploading, setUploading] = useState(0);
  const { upload, dialog: uploadDialog } = useCheckedUpload();
  const [linkOpen, setLinkOpen] = useState(false);
  const [externalImageOpen, setExternalImageOpen] = useState(false);
  // 지도 팝업. pos 가 있으면 그 자리의 지도 블록을 바꾼다, 없으면 커서 자리에 새로 넣는다
  const [mapAt, setMapAt] = useState<{ pos: number | null; q: string; zoom: number; address: string | null } | null>(null);
  const [discarding, setDiscarding] = useState(false);
  const [status, setStatus] = useState<Status>("connecting");
  const [synced, setSynced] = useState(false);
  const [peers, setPeers] = useState<string[]>([]);
  const lastKeepalive = useRef(0);
  const fileInput = useRef<HTMLInputElement>(null);
  const titleInput = useRef<HTMLInputElement>(null);
  // 지도 캡처 이미지 — 고르는 동안 어느 지도(자리 · 장소 이름)에 넣을지 기억한다
  const mapFileInput = useRef<HTMLInputElement>(null);
  const mapImageFor = useRef<({ pos: number | null } & MapValue) | null>(null);
  const editorRef = useRef<Editor | null>(null);
  // 링크 미리보기가 켜져 있나 (FR-144). 붙여넣기 처리(편집기를 만들 때 한 번 정해진다)가 지금 값을 보도록 ref 로
  const features = useFeatures();
  const linkPreviewOn = useRef(false);
  useEffect(() => {
    linkPreviewOn.current = !!features?.link_preview;
  }, [features]);
  const flushWaiter = useRef<((r: string) => void) | null>(null);
  const [sessionEnd, setSessionEnd] = useState<number | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const [sessionOver, setSessionOver] = useState(false);
  const [saveNotice, setSaveNotice] = useState<SaveNotice | null>(null);
  const [deniedWhy, setDeniedWhy] = useState<string | null>(null);

  // 편집 중에는 로그인이 풀려도 다른 화면으로 보내지 않는다 (FR-27-1)
  const keepalive = useCallback(() => {
    lastKeepalive.current = Date.now();
    api<{ session_expires_at: string }>("/api/auth/keepalive", { method: "POST", redirectOnAuth: false })
      .then((r) => setSessionEnd(Date.parse(r.session_expires_at)))
      .catch((e) => {
        if (e instanceof ApiError && e.status === 401) setSessionOver(true);
      });
  }, []);

  useEffect(() => {
    keepalive();
    const t = setInterval(() => setNow(Date.now()), 30 * 1000);
    return () => clearInterval(t);
  }, [keepalive]);

  const markActivity = useCallback(() => {
    if (Date.now() - lastKeepalive.current > KEEPALIVE_EVERY_MS) keepalive();
  }, [keepalive]);

  useEffect(() => {
    api<PageDetail>(`/api/pages/${pageId}`)
      .then((p) => setPage(p))
      .catch((e) => setError(e instanceof ApiError ? e.message : t("edit.loadFailed")));
  }, [pageId, t]);

  // 동기화 서버 연결. 페이지마다 하나. 로그인 쿠키가 함께 가고, 서버가 FastAPI 에 편집 권한을 묻는다
  const provider = useMemo(() => {
    if (!page?.can_edit || typeof window === "undefined") return null;
    const scheme = window.location.protocol === "https:" ? "wss" : "ws";
    return new HocuspocusProvider({
      url: `${scheme}://${window.location.host}/collab`,
      name: `page-${pageId}`,
      token: "session-cookie", // 판정은 쿠키로 한다. 빈 토큰이면 인증 단계를 건너뛰는 구현이 있어 값을 둔다
    });
  }, [page?.can_edit, pageId]);

  useEffect(() => () => provider?.destroy(), [provider]);

  const ydoc = provider?.document ?? null;
  const yTitle = useMemo(() => ydoc?.getText("title") ?? null, [ydoc]);
  // 저장 기준 버전. 공동 문서에 넣으면 그 자체가 '고침' 으로 잡혀 저장 직후에도 초안이 남은 것처럼 보인다 —
  // 그래서 서버 신호(saved:<버전>)로만 나눈다
  const baseVersion = useRef<number | null>(null);

  const user = useMemo(() => ({ name: me.display_name, color: COLORS[me.id % COLORS.length] }), [me]);

  /**
   * 파일 넣기 — 툴바 · 붙여넣기 · 끌어놓기 공통. 모두 올린 뒤 한 번에 넣는다 (같은 줄 폭을 장 수로 나눠야 해서).
   * 이미지는 가로 기본: 이미지를 고른 채 넣으면 그 옆에, Enter 로 아래 줄 (lib/imageRow.ts).
   * 이미지가 아닌 파일은 첨부 파일 칸으로 그 아래에 (2026-12-17 — 실행 파일은 서버가 거절한다)
   */
  const insertFiles = useCallback(
    async (editor: Editor, files: File[], pos?: number) => {
      const done: NewImage[] = [];
      const attached: { url: string; name: string; size: number }[] = [];
      const widths = new Map<File, number>();
      for (const f of files) {
        if (!IMAGE_TYPES.includes(f.type)) continue;
        try {
          const bmp = await createImageBitmap(f);
          widths.set(f, bmp.width);
          bmp.close();
        } catch {
          // 크기를 못 읽으면 나눈 폭을 그대로 쓴다
        }
      }
      // 진행 팝업에 '보내기 → 서버 검사 → 완료' 를 보인다 (2026-12-18). 실행 파일 · 받지 않는 형식은 서버가 거절한다
      setUploading((n) => n + files.length);
      try {
        const r = await upload<{ url: string; kind: string; name?: string; size?: number }>(files, () => `/api/pages/${pageId}/images`,
          (f, reason) => t("edit.uploadFailedNamed", { name: f.name, reason }));
        for (const { file: f, data } of r.ok) {
          if (data.kind === "file") attached.push({ url: String(data.url), name: String(data.name ?? f.name), size: Number(data.size ?? f.size) });
          else done.push({ src: String(data.url), alt: f.name, naturalWidth: widths.get(f) ?? 0 });
        }
        if (r.failed.length) setError(r.failed.map((x) => x.message).join(" "));
      } finally {
        setUploading((n) => n - files.length);
      }
      // 올리는 사이 다른 편집자가 고쳤으면 끌어놓은 자리가 문서 밖일 수 있다 — 그때는 커서 자리에
      const at = pos !== undefined && pos <= editor.state.doc.content.size ? pos : undefined;
      const why = insertImages(editor, done, at);
      if (why) setError(why);
      if (attached.length) {
        const nodes = attached.map((a) => ({ type: "fileAttachment", attrs: { src: a.url, name: a.name, size: a.size } }));
        const chain = editor.chain().focus();
        (done.length || at === undefined ? chain.insertContent(nodes) : chain.insertContentAt(at, nodes)).run();
      }
    },
    [pageId, t, upload],
  );

  const editor = useEditor(
    {
      // 연결 전에는 공동 편집 없는 확장으로 만들어 두고(보이지 않음), 연결이 생기면 다시 만든다
      extensions: provider ? wikiExtensions({ pageId, collab: { provider, user } }) : wikiExtensions({ pageId }),
      editable: !!provider,
      immediatelyRender: false,
      editorProps: {
        attributes: { class: "wiki-content min-h-[50vh] px-10 py-6 outline-none", "aria-label": t("edit.bodyLabel") },
        handlePaste: (view, event) => {
          const files = Array.from(event.clipboardData?.files ?? []);
          const ed = editorRef.current;
          // 주소 하나만 붙여넣으면 미리보기 카드로 (FR-144). 글자를 고른 채 붙여넣으면 그 글자에 링크를 거는 기본 동작,
          // 코드 블록 안이면 글자 그대로. 꺼져 있으면 지금처럼 글자 링크
          if (!files.length && ed && linkPreviewOn.current && view.state.selection.empty && !ed.isActive("codeBlock")) {
            const text = (event.clipboardData?.getData("text/plain") ?? "").trim();
            if (/^https?:\/\/[^\s]+$/i.test(text) && text.length <= 2048) {
              event.preventDefault();
              insertCard(ed, text); // 목록 · 표 칸 안이면 그 안에 (linkView.placeCard)
              return true;
            }
          }
          if (!files.length || !editorRef.current) return false;
          event.preventDefault();
          insertFiles(editorRef.current, files);
          return true;
        },
        handleDrop: (view, event) => {
          const files = Array.from(event.dataTransfer?.files ?? []);
          if (!files.length || !editorRef.current) return false;
          event.preventDefault();
          const at = view.posAtCoords({ left: event.clientX, top: event.clientY })?.pos;
          insertFiles(editorRef.current, files, at);
          return true;
        },
      },
      onUpdate: () => markActivity(),
    },
    [provider],
  );
  useEffect(() => {
    editorRef.current = editor;
  }, [editor]);

  // 연결 상태 · 함께 편집하는 사람 · 서버 신호(초안 채우기 · 저장 전 정리)
  useEffect(() => {
    if (!provider || !page) return;
    const onStatus = ({ status: s }: { status: string }) =>
      setStatus((prev) => (prev === "denied" ? prev : s === "connected" ? "connected" : s === "connecting" ? "connecting" : "disconnected"));
    const onDenied = () => {
      setStatus("denied");
      // 왜 거절됐는지 서버에 다시 묻는다 — 내보내기 · 가져오기로 프로젝트가 잠긴 경우를 알려 준다 (FR-127)
      api(`/api/pages/${pageId}`, { redirectOnAuth: false })
        .then(() => setDeniedWhy(null))
        .catch((e) => setDeniedWhy(e instanceof ApiError && e.code === "PROJECT_LOCKED" ? e.message : null));
    };
    const onSynced = () => setSynced(true);
    const onAwareness = () => {
      const names = new Set<string>();
      provider.awareness?.getStates().forEach((st, clientId) => {
        if (clientId !== provider.document.clientID && st.user?.name) names.add(String(st.user.name));
      });
      setPeers([...names]);
    };
    // 저장된 공동 초안이 없으면 서버가 정한 한 화면만 마지막 저장 버전으로 채운다 (둘이 채우면 내용이 겹친다)
    let retry: ReturnType<typeof setTimeout> | undefined;
    const askSeed = () => {
      if (provider.document.getXmlFragment("default").length === 0) provider.sendStateless("seed?");
    };
    const onStateless = ({ payload }: { payload: string }) => {
      if (payload === "seed:go") {
        const ed = editorRef.current;
        if (ed && provider.document.getXmlFragment("default").length === 0) {
          // 업로드 페이지로 막 만든 페이지면 마지막 저장본(빈 본문) 대신 파일 내용으로 채운다 — 저장하기 전까지는 공동 초안이다 (FR-162)
          const md = takeMdImport(pageId);
          ed.commands.setContent(md ? md.doc : page.body);
          if (md) setMdNotice(md.fileName);
          const t = provider.document.getText("title");
          // 새 페이지의 임시 제목('제목 없음', '제목 없음 (2)' …)은 넣지 않고 비워 둔다 — 입력칸에는 흐린 안내 글자로만 보이고,
          // 저장할 때 제목을 쓰게 한다. 서버의 페이지 제목은 저장 전까지 임시 제목 그대로다 (트리 · 초안) (2026-12-01 요청자 지시)
          if (t.length === 0 && !(page.unsaved && !md && isUntitled(page.title))) t.insert(0, page.title);
        }
        provider.sendStateless("seed:done");
      } else if (payload === "seed:wait") {
        retry = setTimeout(askSeed, SEED_RETRY_MS);
      } else if (payload.startsWith("saved:")) {
        baseVersion.current = Number(payload.slice(6)) || baseVersion.current;
      } else if (payload.startsWith("saving:") || payload.startsWith("save-done:") || payload.startsWith("save-failed:")) {
        // 다른 편집자가 저장한다 — 이름은 동기화 서버가 로그인 정보로 넣은 값
        const kind = payload.slice(0, payload.indexOf(":"));
        let info: { name?: string; version?: number; reason?: string } = {};
        try {
          info = JSON.parse(payload.slice(kind.length + 1));
        } catch {}
        const name = info.name ?? "";
        if (kind === "saving") setSaveNotice({ state: "saving", name, at: Date.now() });
        else
          setSaveNotice((prev) => ({
            state: kind === "save-done" ? "done" : "failed",
            name: name || prev?.name || "",
            version: info.version,
            reason: info.reason,
            at: prev?.at ?? Date.now(),
          }));
      } else if (payload.startsWith("flush:")) {
        flushWaiter.current?.(payload);
        flushWaiter.current = null;
      }
    };
    provider.on("status", onStatus);
    provider.on("authenticationFailed", onDenied);
    provider.on("synced", onSynced);
    provider.on("stateless", onStateless);
    provider.awareness?.on("change", onAwareness);
    return () => {
      clearTimeout(retry);
      provider.off("status", onStatus);
      provider.off("authenticationFailed", onDenied);
      provider.off("synced", onSynced);
      provider.off("stateless", onStateless);
      provider.awareness?.off("change", onAwareness);
    };
  }, [provider, page, pageId]);

  // 동기화가 끝나고 편집기가 준비되면 초안이 비었는지 묻는다
  useEffect(() => {
    if (synced && editor && provider && provider.document.getXmlFragment("default").length === 0) provider.sendStateless("seed?");
  }, [synced, editor, provider]);

  // 제목도 함께 쓴다 (Y.Text)
  useEffect(() => {
    if (!yTitle) return;
    const update = () => setTitle(yTitle.toString());
    update();
    yTitle.observe(update);
    return () => yTitle.unobserve(update);
  }, [yTitle]);

  function changeTitle(next: string) {
    if (!yTitle || !ydoc) return;
    ydoc.transact(() => {
      yTitle.delete(0, yTitle.length);
      yTitle.insert(0, next);
    });
    markActivity();
  }

  // 저장 알림이 열려 있는 동안 본문 입력을 잠근다 (제목 칸은 disabled). 닫으면 푼다
  useEffect(() => {
    if (!editor || !provider) return;
    editor.setEditable(saveNotice === null);
  }, [editor, provider, saveNotice]);

  // 기다려도 저장이 끝났다는 소식이 없으면 팝업 내용만 바꾼다 — 닫는 것은 사용자
  useEffect(() => {
    if (saveNotice?.state !== "saving") return;
    const t = setTimeout(() => setSaveNotice((n) => (n?.state === "saving" ? { ...n, state: "timeout" } : n)), SAVE_WAIT_MS);
    return () => clearTimeout(t);
  }, [saveNotice]);

  // 아직 서버에 닿지 못한 변경이 있을 때만 창 닫기를 막는다 — 닿은 것은 공동 초안에 남는다
  useEffect(() => {
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      if (provider?.hasUnsyncedChanges) e.preventDefault();
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [provider]);

  function flush(): Promise<string> {
    return new Promise((resolve) => {
      if (!provider) return resolve("flush:fail");
      const t = setTimeout(() => resolve("flush:timeout"), FLUSH_WAIT_MS);
      flushWaiter.current = (r) => {
        clearTimeout(t);
        resolve(r);
      };
      provider.sendStateless("flush");
    });
  }

  async function save() {
    if (!editor || !page || !provider) return;
    if (!title.trim()) {
      setError(t("edit.titleRequired"));
      titleInput.current?.focus();
      return;
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    provider.sendStateless("saving"); // 함께 편집하는 화면에 '저장 중' 알림 + 입력 잠금 (FR-21-6)
    try {
      // 저장 직전까지 고친 사람을 서버에 넘겨 둔다 (버전 감사 로그의 참여자, FR-21-4)
      if ((await flush()) === "flush:reset") {
        setError(t("edit.draftReset"));
        provider.sendStateless("save-failed");
        setBusy(false);
        return;
      }
      const base = baseVersion.current ?? page.version_no;
      // 서버가 받지 않는 이미지(주소 없음 등)는 빼고 저장한다 — 하나 때문에 저장 전체가 막히지 않게
      const { doc: body, dropped } = dropUnsavableImages(editor.getJSON());
      if (dropped) setNotice(t("edit.droppedImages", { count: dropped }));
      const r = await api<{ version_no: number }>(`/api/pages/${pageId}`, {
        method: "PUT",
        body: { base_version_no: base, title, body },
        redirectOnAuth: false,
      });
      provider.sendStateless(`saved:${r.version_no}`); // 함께 편집하는 화면들의 기준 버전도 올린다
      await reloadTree();
      router.push(`/pages/${pageId}`);
    } catch (err) {
      provider.sendStateless("save-failed");
      if (err instanceof ApiError && err.status === 401) setSessionOver(true);
      else if (err instanceof ApiError && err.code === "VERSION_CONFLICT") {
        // 다른 화면이 방금 저장했다. 화면의 내용은 같은 공동 초안이므로 기준만 맞추고 다시 저장하게 한다
        const current = Number((err.body as { current_version_no?: number }).current_version_no);
        if (current) baseVersion.current = current;
        setNotice(t("edit.versionConflict"));
      } else setError(err instanceof ApiError ? err.message : t("edit.saveFailed"));
      setBusy(false);
    }
  }

  // 나가기 전에 초안을 서버에 넘겨 둔다 — 보기 화면이 '저장하지 않은 초안' 을 바로 알 수 있게 (넘기기는 보통 2초 뒤에 일어난다)
  async function leave() {
    setBusy(true);
    await flush();
    navigate(`/pages/${pageId}`);
  }

  async function discardDraft() {
    setDiscarding(false);
    try {
      await api(`/api/pages/${pageId}/draft`, { method: "DELETE" });
      router.push(`/pages/${pageId}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("edit.discardFailed"));
    }
  }

  function applyLink(href: string, external: boolean, asCard = false) {
    setLinkOpen(false);
    if (!editor) return;
    if (asCard) {
      // 고른 글자는 그대로 두고 그 문단 뒤에 넣는다. 목록 · 표 칸 안이면 그 안에 (FR-144)
      insertCard(editor, href);
      return;
    }
    const chain = editor.chain().focus().extendMarkRange("link");
    if (editor.state.selection.empty && !editor.isActive("link")) {
      editor.chain().focus().insertContent({ type: "text", text: href, marks: [{ type: "link", attrs: { href, target: external ? "_blank" : null } }] }).run();
    } else {
      chain.setLink({ href, target: external ? "_blank" : null }).run();
    }
  }

  /** 지도 넣기 · 바꾸기. pos 가 없으면 커서 자리에 새로 */
  function applyMap(pos: number | null, attrs: MapValue & { image: string | null }) {
    if (!editor) return;
    if (pos === null) {
      editor.chain().focus().insertContent({ type: "googleMap", attrs }).run();
      return;
    }
    // 그사이 다른 편집자가 고쳐 위치가 바뀌었으면 바꾸지 않는다
    if (editor.state.doc.nodeAt(pos)?.type.name !== "googleMap") {
      setError(t("edit.mapMoved"));
      return;
    }
    editor.chain().focus().setNodeSelection(pos).updateAttributes("googleMap", attrs).run();
  }

  if (error && !page) return <p className="p-8 text-slate-600">{error}</p>;
  if (!page) return <p className="p-8 text-slate-400">{tc("loading")}</p>;
  if (!page.can_edit) return <p className="p-8 text-slate-600">{t("edit.noPermission")}</p>;
  if (status === "denied" && deniedWhy)
    return <p className="p-8 text-slate-600">{t("edit.deniedWithReason", { reason: deniedWhy })}</p>;
  if (status === "denied")
    return <p className="p-8 text-slate-600">{t("edit.collabDenied")}</p>;
  if (!editor) return <p className="p-8 text-slate-400">{tc("loading")}</p>;
  const minutesLeft = sessionEnd === null ? null : Math.max(0, Math.floor((sessionEnd - now) / 60000));
  const sessionWarning = sessionOver
    ? t("edit.sessionEnded")
    : sessionEnd !== null && sessionEnd - now <= WARN_BEFORE_END_MS
      ? t("edit.sessionWarning", { minutes: minutesLeft ?? 0 })
      : null;
  const ready = status === "connected" && synced;

  return (
    // min-h-full: 본문이 길면 이 틀도 함께 늘어나야 sticky 툴바(위) · 저장 바(아래)가 스크롤 끝까지 붙어 있다.
    // h-full 이면 틀이 화면 높이에서 멈춰, 그 아래로 스크롤하면 툴바가 틀과 함께 밀려 올라갔다
    <div className="flex min-h-full flex-col">
      {uploadDialog}
      <div className="border-b border-slate-200 pb-3 pt-6">
        {/* 제목 · 본문은 보기 화면과 같은 폭의 틀에 넣는다 (FR-153) */}
        <div className={`mx-auto ${PAGE_WIDTH_CLASS[page.width_mode]} px-10`}>
        <div className="flex items-center gap-3">
          <div className="min-w-0 flex-1"><Breadcrumb page={page} /></div>
          <PageWidthToggle pageId={page.id} value={page.width_mode} onChange={(width_mode) => setPage({ ...page, width_mode })} onError={setError} />
        </div>
        <input
          ref={titleInput}
          value={title}
          onChange={(e) => changeTitle(e.target.value)}
          disabled={!ready || saveNotice !== null}
          maxLength={200}
          aria-label={t("edit.titleLabel")}
          placeholder={page.unsaved ? tShell("newPageTitle") : t("edit.titleLabel")}
          className="mt-3 w-full border-0 bg-transparent text-[2.125rem] font-bold leading-tight tracking-tight text-slate-900 outline-none placeholder:text-slate-300"
        />
        <p className="mt-1 flex items-center gap-2 text-xs text-slate-500" aria-live="polite">
          <span
            className={`inline-block h-2 w-2 rounded-full ${status === "connected" ? "bg-emerald-500" : status === "connecting" ? "bg-amber-400" : "bg-red-500"}`}
            aria-hidden
          />
          {status === "connected" ? (synced ? t("edit.statusConnected") : tc("loading")) : status === "connecting" ? t("edit.statusConnecting") : t("edit.statusDisconnected")}
          {peers.length > 0 && <span>{t("edit.peers", { names: peers.join(", ") })}</span>}
        </p>
        </div>
      </div>
      <div className="sticky top-0 z-10">
        <EditorToolbar editor={editor} onLink={() => setLinkOpen(true)} onImage={() => fileInput.current?.click()}
          onExternalImage={features?.external_image ? () => setExternalImageOpen(true) : undefined}
          onMap={() => {
            const pos = editor.state.selection.from;
            const n = editor.state.doc.nodeAt(pos);
            if (n?.type.name === "googleMap") setMapAt({ pos, q: String(n.attrs.q ?? ""), zoom: Number(n.attrs.zoom), address: (n.attrs.address as string | null) ?? null });
            else setMapAt({ pos: null, q: "", zoom: 0, address: null });
          }}
        />
      </div>
      {mdNotice && (
        <div role="status" className="mx-10 mt-3 flex items-start gap-3 rounded bg-blue-50 px-3 py-2 text-sm text-blue-900">
          <span className="flex-1">
            {t("edit.mdImported", { file: mdNotice })}
          </span>
          <button type="button" onClick={() => setMdNotice(null)} aria-label={t("edit.closeNotice")} className="shrink-0 rounded px-1 text-blue-800 hover:bg-blue-100">✕</button>
        </div>
      )}
      {sessionWarning && (
        <p role="alert" className="mx-10 mt-3 rounded bg-amber-50 px-3 py-2 text-sm text-amber-900">
          {sessionWarning}
        </p>
      )}
      {/* 알림 — 화면 위쪽 가운데에 고정. 스크롤해도 보이고, 오류 · 안내는 직접 닫을 때까지 남는다 (자동으로 닫지 않는다) */}
      {(error || notice || uploading > 0) && (
        <div className="pointer-events-none fixed inset-x-0 top-3 z-40 flex flex-col items-center gap-2 px-4" aria-live="assertive">
          {error && (
            <div role="alert" className="pointer-events-auto flex w-full max-w-xl items-start gap-3 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-900 shadow-lg">
              <CircleAlert size={18} aria-hidden className="mt-0.5 shrink-0 text-red-600" />
              <p className="min-w-0 flex-1 break-words">{error}</p>
              <button type="button" onClick={() => setError(null)} aria-label={t("edit.closeError")} className="shrink-0 rounded p-0.5 text-red-700 hover:bg-red-100">
                <X size={16} aria-hidden />
              </button>
            </div>
          )}
          {notice && (
            <div role="status" className="pointer-events-auto flex w-full max-w-xl items-start gap-3 rounded-lg border border-slate-200 bg-white px-4 py-3 text-sm text-slate-700 shadow-lg">
              <Info size={18} aria-hidden className="mt-0.5 shrink-0 text-blue-700" />
              <p className="min-w-0 flex-1 break-words">{notice}</p>
              <button type="button" onClick={() => setNotice(null)} aria-label={t("edit.closeNotice")} className="shrink-0 rounded p-0.5 text-slate-500 hover:bg-slate-100">
                <X size={16} aria-hidden />
              </button>
            </div>
          )}
          {uploading > 0 && (
            <div role="status" className="pointer-events-auto rounded-lg border border-slate-200 bg-white px-4 py-2 text-sm text-slate-600 shadow-lg">
              {t("edit.uploading", { count: uploading })}
            </div>
          )}
        </div>
      )}
      <div className={`mx-auto w-full flex-1 ${PAGE_WIDTH_CLASS[page.width_mode]}`}>
        <EditorContent editor={editor} />
        <LinkMenu editor={editor} previewOn={!!features?.link_preview} />
      </div>
      <div className="sticky bottom-0 z-10 flex items-center gap-2 border-t border-slate-200 bg-white px-10 py-3">
        <p className="flex-1 text-xs text-slate-500">{t("edit.draftHint")}</p>
        <button type="button" onClick={() => setDiscarding(true)} className="rounded px-3 py-2 text-sm text-red-700 hover:bg-red-50">
          {t("edit.discardDraft")}
        </button>
        <button type="button" onClick={leave} disabled={busy} className="rounded px-4 py-2 text-sm text-slate-700 hover:bg-slate-100 disabled:opacity-50">
          {t("edit.leave")}
        </button>
        <button
          type="button"
          onClick={save}
          disabled={busy || !ready || uploading > 0}
          className="rounded bg-blue-700 px-5 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50"
        >
          {tc("save")}
        </button>
      </div>
      <input
        ref={fileInput}
        type="file"
        accept={features?.upload_accept || undefined}
        hidden
        multiple
        onChange={(e) => {
          const files = Array.from(e.target.files ?? []);
          e.target.value = "";
          setNotice(null);
          if (files.length) insertFiles(editor, files);
        }}
      />
      {linkOpen && (
        <LinkDialog
          initialHref={(editor.getAttributes("link").href as string | undefined) ?? ""}
          onApply={applyLink}
          onRemove={() => {
            setLinkOpen(false);
            editor.chain().focus().extendMarkRange("link").unsetLink().run();
          }}
          onCancel={() => setLinkOpen(false)}
        />
      )}
      {externalImageOpen && (
        <ExternalImageDialog
          onCancel={() => setExternalImageOpen(false)}
          onApply={(image) => {
            setExternalImageOpen(false);
            const why = insertImages(editor, [image]);
            if (why) setError(why);
          }}
        />
      )}
      <input
        ref={mapFileInput}
        type="file"
        accept={IMAGE_TYPES.join(",")}
        hidden
        onChange={async (e) => {
          const file = e.target.files?.[0];
          e.target.value = "";
          const target = mapImageFor.current;
          mapImageFor.current = null;
          if (!file || !target) return;
          if (!IMAGE_TYPES.includes(file.type)) {
            setError(t("edit.imageTypesOnly"));
            return;
          }
          setUploading((n) => n + 1);
          try {
            const image = await uploadImage(pageId, file);
            applyMap(target.pos, { q: target.q, zoom: target.zoom, address: target.address, image });
          } catch (err) {
            setError(err instanceof ApiError ? err.message : t("edit.uploadFailed"));
          } finally {
            setUploading((n) => n - 1);
          }
        }}
      />
      {mapAt && (
        <MapDialog
          initial={mapAt.pos === null ? null : { q: mapAt.q, zoom: mapAt.zoom, address: mapAt.address }}
          onCancel={() => setMapAt(null)}
          // 검색한 지도로 넣으면 캡처 이미지는 뗀다 (image: null)
          onApply={(v) => {
            const { pos } = mapAt;
            setMapAt(null);
            applyMap(pos, { ...v, image: null });
          }}
          onPickImage={(v) => {
            mapImageFor.current = { pos: mapAt.pos, ...v };
            setMapAt(null);
            mapFileInput.current?.click();
          }}
        />
      )}
      {saveNotice && (
        <Modal
          title={saveNotice.state === "saving" ? t("saveNotice.titleSaving") : saveNotice.state === "done" ? t("saveNotice.titleDone") : t("saveNotice.titleFailed")}
          onClose={() => setSaveNotice(null)}
        >
          <div className="space-y-3 text-sm text-slate-700" role="status" aria-live="polite">
            {saveNotice.state === "saving" && (
              <p>
                {t.rich("saveNotice.saving", { name: saveNotice.name, b })}
              </p>
            )}
            {saveNotice.state === "done" && (
              <p>
                {t.rich("saveNotice.done", { name: saveNotice.name, version: String(saveNotice.version), b })}
              </p>
            )}
            {saveNotice.state === "failed" && (
              <p>
                {t.rich("saveNotice.failed", { name: saveNotice.name, reason: saveNotice.reason === "disconnected" ? "disconnected" : "other", b })}
              </p>
            )}
            {saveNotice.state === "timeout" && (
              <p>
                {t.rich("saveNotice.timeout", { name: saveNotice.name, seconds: SAVE_WAIT_MS / 1000, b })}
              </p>
            )}
            <p className="text-xs text-slate-500">
              {t("saveNotice.at", { time: new Date(saveNotice.at).toLocaleTimeString(locale) })}
            </p>
            <div className="flex justify-end">
              <button type="button" onClick={() => setSaveNotice(null)} className="rounded bg-blue-700 px-4 py-2 font-semibold text-white hover:bg-blue-800">
                {saveNotice.state === "saving" ? t("saveNotice.closeAndContinue") : tc("confirm")}
              </button>
            </div>
          </div>
        </Modal>
      )}
      {discarding && (
        <ConfirmDialog
          title={t("edit.discardTitle")}
          confirmLabel={t("edit.discardDraft")}
          danger
          onCancel={() => setDiscarding(false)}
          onConfirm={discardDraft}
        >
          {t("edit.discardBody")}
        </ConfirmDialog>
      )}
    </div>
  );
}
