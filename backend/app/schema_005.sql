-- 005: 살아 있는 페이지의 제목은 위키 전체에서 하나뿐이다 (FR-04-1, D-26)
-- 대소문자만 다른 영문 제목도 같은 것으로 본다 (SQLite lower 는 ASCII 만 바꾼다).
-- 휴지통에 있는 페이지는 세지 않는다 — 복구할 때 검사한다.
CREATE UNIQUE INDEX pages_title_unique ON pages(lower(title)) WHERE deleted_at IS NULL;
