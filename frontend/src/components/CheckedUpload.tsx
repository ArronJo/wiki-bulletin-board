"use client";

import { useCallback, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { TransferDialog, type TransferState, type TransferStep } from "@/components/TransferDialog";
import { noteApiActivity } from "@/lib/api";

// 파일 올리기 + 서버 검사 진행 팝업 — 페이지 첨부 · 타임라인 문서가 함께 쓴다 (2026-12-18 요청자 지시).
// 서버는 받은 파일을 따로 띄운 프로세스에서 검사한다(형식 · 매크로 · 압축 파일 안쪽, backend/app/doc_types.py detect).
// 본문을 다 보낸 뒤에도 검사로 기다리는 시간이 있어, '올리는 중 → 검사 중 → 완료 · 거절 까닭' 을 차례로 보인다.
// 올린 양을 보이려고 fetch 대신 XMLHttpRequest — 같은 출처 · 같은 쿠키로 간다

export type UploadResult<T> = { ok: { file: File; data: T }[]; failed: { file: File; message: string }[]; cancelled: boolean };

type Sent = { status: number; data: Record<string, unknown> };

function sendOne(url: string, file: File, xhrRef: { current: XMLHttpRequest | null },
  onProgress: (loaded: number, total: number) => void, onSent: () => void): Promise<Sent> {
  return new Promise((resolve, reject) => {
    const req = new XMLHttpRequest();
    xhrRef.current = req;
    req.open("POST", url);
    req.upload.onprogress = (e) => onProgress(e.loaded, e.lengthComputable ? e.total : file.size);
    req.upload.onload = onSent; // 본문을 다 보냈다 — 이제 서버가 검사한다
    req.onload = () => {
      let data: Record<string, unknown> = {};
      try {
        data = JSON.parse(req.responseText || "{}");
      } catch {
        // 응답이 JSON 이 아니다 (프록시 오류 등) — 상태 코드로 판단한다
      }
      resolve({ status: req.status, data });
    };
    req.onerror = () => reject(new Error("network"));
    req.onabort = () => reject(new Error("abort"));
    const form = new FormData();
    form.append("file", file);
    req.send(form);
  });
}

/** upload(파일들, 파일마다 주소) — 하나씩 올리며 팝업에 진행을 보인다. dialog 를 화면에 그려 둔다 */
export function useCheckedUpload() {
  const t = useTranslations("pages.transfer");
  const [view, setView] = useState<{ fileName: string; state: TransferState; steps: TransferStep[]; checking?: boolean } | null>(null);
  const xhr = useRef<XMLHttpRequest | null>(null);
  const cancelled = useRef(false);

  const upload = useCallback(async <T,>(files: File[], urlOf: (f: File) => string, failedText: (f: File, reason: string) => string): Promise<UploadResult<T>> => {
    const out: UploadResult<T> = { ok: [], failed: [], cancelled: false };
    cancelled.current = false;
    const steps = (send: TransferStep["state"], check: TransferStep["state"], end: TransferStep["state"]): TransferStep[] => [
      { label: t("stepSend"), state: send }, { label: t("stepCheck"), state: check }, { label: t("stepDone"), state: end },
    ];
    for (const [i, f] of files.entries()) {
      if (cancelled.current) break;
      const fileName = files.length > 1 ? `${f.name} (${i + 1}/${files.length})` : f.name;
      setView({ fileName, state: { status: "running", phase: t("phaseSend"), loaded: 0, total: f.size }, steps: steps("doing", "todo", "todo") });
      try {
        const r = await sendOne(urlOf(f), f, xhr,
          (loaded, total) => setView((v) => v && { ...v, state: { status: "running", phase: t("phaseSend"), loaded, total } }),
          () => setView((v) => v && { ...v, state: { status: "running", phase: t("phaseCheck"), loaded: f.size, total: f.size }, steps: steps("done", "doing", "todo"), checking: true }));
        if (r.status >= 200 && r.status < 300) {
          noteApiActivity();
          out.ok.push({ file: f, data: r.data as T });
        } else {
          out.failed.push({ file: f, message: failedText(f, String(r.data.message ?? r.status)) });
        }
      } catch (e) {
        if (e instanceof Error && e.message === "abort") break;
        out.failed.push({ file: f, message: failedText(f, t("network")) });
      }
    }
    xhr.current = null;
    if (cancelled.current) {
      out.cancelled = true;
      setView(null);
      return out;
    }
    const last = files[files.length - 1];
    const name = files.length > 1 ? t("files", { count: files.length }) : (last?.name ?? "");
    const bytes = out.ok.reduce((n, x) => n + x.file.size, 0); // 올린 파일 크기 합 — 완료 화면의 KB
    if (out.failed.length) {
      const why = out.failed.map((x) => x.message).join(" ");
      setView({ fileName: name, state: { status: "error", message: out.ok.length ? `${t("partial", { ok: out.ok.length, failed: out.failed.length })} ${why}` : why },
        steps: steps("done", "fail", "todo") });
    } else {
      setView({ fileName: name, state: { status: "done", loaded: bytes, total: bytes, message: t("checked") }, steps: steps("done", "done", "done") });
    }
    return out;
  }, [t]);

  const dialog = view && (
    // 서버 검사 중에는 닫지 못한다 — 닫아도 서버는 검사를 마치고 통과한 파일을 저장해, 취소한 파일이 남았다 (2026-12-18 요청자 결정).
    // 브라우저 창을 닫는 것은 막지 않는다 (요청자 결정 — 그때 남는 파일은 받아들인다)
    <TransferDialog kind="upload" fileName={view.fileName} state={view.state} steps={view.steps}
      closable={!(view.checking && view.state.status === "running")} onClose={(done) => {
      if (!done && view.state.status === "running") {
        cancelled.current = true; // 진행 중에 닫으면 취소 — 보내던 것을 멈추고 남은 파일은 올리지 않는다
        xhr.current?.abort();
      }
      setView(null);
    }} />
  );
  return { upload, dialog };
}
