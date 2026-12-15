// 파일 관리 (FR-167) — 서버 짝: backend/app/files_api.py

/** 파일 한 줄 (files_api._out) */
export type WikiFile = {
  id: number;
  page_id: number;
  page_title: string;
  page_deleted: boolean;
  project_id: number;
  project_name: string;
  name: string;
  mime_type: string;
  size: number;
  sha256: string;
  uploaded_at: string;
  uploaded_by_name: string | null;
  deleted_at: string | null;
  deleted_by_name: string | null;
  delete_reason: string | null;
  url: string;
  purge_at?: string;
};

/** 다운로드 · 삭제 사유의 최소 글자 수 — 서버 값(backend/app/policy.py FILE_REASON_MIN)의 안내용 사본. 판정은 서버가 한다.
 * 최대 글자 수는 서버가 목록 응답의 reason_max 로 준다 */
export const REASON_MIN = 2;

/** 서버와 같게 공백을 하나로 줄인 사유 (files_api._reason) */
export function normalizeReason(raw: string): string {
  return raw.split(/\s+/).filter(Boolean).join(" ");
}

/** 글자 수 — 서버(파이썬 len)와 같게 코드 포인트로 센다 */
export function reasonLength(raw: string): number {
  return [...normalizeReason(raw)].length;
}

const UNITS = ["B", "KB", "MB", "GB", "TB"];

/** 파일 크기 — 지금 화면 언어의 숫자 표기로 (1,024 단위) */
export function formatBytes(n: number, locale: string): string {
  let v = n;
  let i = 0;
  while (v >= 1024 && i < UNITS.length - 1) {
    v /= 1024;
    i++;
  }
  const num = new Intl.NumberFormat(locale === "en" ? "en-US" : "ko-KR", { maximumFractionDigits: i === 0 ? 0 : 1 }).format(v);
  return `${num} ${UNITS[i]}`;
}
