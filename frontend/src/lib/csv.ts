/**
 * CSV 칸 하나. 스프레드시트는 = + - @ (탭 · CR) 로 시작하는 칸을 수식으로 실행한다 — 앞에 ' 를 붙여 글자로 둔다
 * (보안 점검 2차 F11). 서버 CLI 의 같은 규칙: backend/app/cli.py csv_text
 */
export function csvCell(v: string): string {
  const safe = /^[=+\-@\t\r]/.test(v) ? `'${v}` : v;
  return `"${safe.replace(/"/g, '""')}"`;
}
