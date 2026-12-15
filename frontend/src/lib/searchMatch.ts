// 검색어 → 본문에서 칠할 정규식 (FR-92-1 · FR-163). 서버 짝: backend/app/search_api.py _skippable — 규칙을 같게 둔다.
// 건너뛰는 글자: 공백, 문장부호(\p{P}) · 기호(\p{S}), 법령의 가운뎃점 'ㆍ'(U+318D — 유니코드에서 한글 글자로 분류돼 따로 넣는다).
// 그래서 '수립운용' 이 '수립ㆍ운용' 에, '안일' 이 '보안 일치' 에 칠해진다. 대소문자는 가리지 않는다.

const SKIP = /[\s\p{P}\p{S}ㆍ]/u;
const BETWEEN = "[\\s\\p{P}\\p{S}\\u318D]*";

export function searchPattern(q: string): RegExp | null {
  const chars = [...q].filter((c) => !SKIP.test(c));
  if (!chars.length) return null;
  return new RegExp(chars.map((c) => c.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join(BETWEEN), "giu");
}
