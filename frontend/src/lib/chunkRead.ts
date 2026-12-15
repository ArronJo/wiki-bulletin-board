// 파일을 조각(청크)으로 나눠 읽는다 (FR-162-1) — 서버로 보내지 않는다. 조각마다 진행 상황을 알린다.
// 글자 해석은 브라우저 표준 TextDecoder 가 한다 ({ stream: true } — 조각 경계에 걸친 한글(UTF-8 여러 바이트)을 이어 붙인다).
import { clientMessages } from "@/lib/api";

export const READ_CHUNK_BYTES = 64 * 1024; // 화면 표시용 — 진행 막대가 움직이는 단위

export async function readTextInChunks(
  file: Blob,
  onProgress: (loaded: number, total: number) => void,
  signal?: AbortSignal,
): Promise<string> {
  const decoder = new TextDecoder("utf-8");
  let text = "";
  onProgress(0, file.size);
  for (let at = 0; at < file.size; at += READ_CHUNK_BYTES) {
    if (signal?.aborted) throw new DOMException(clientMessages().editor.chunkRead.cancelled, "AbortError");
    const end = Math.min(at + READ_CHUNK_BYTES, file.size);
    text += decoder.decode(await file.slice(at, end).arrayBuffer(), { stream: true });
    onProgress(end, file.size);
  }
  return text + decoder.decode();
}
