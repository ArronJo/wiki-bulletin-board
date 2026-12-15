-- 023: 페이지 댓글 (2026-11-21 요청자 지시). 글자만 저장한다 — 화면은 서식 없이 그대로 보인다.
-- 페이지가 실제로 지워지면(휴지통 비우기 · 가져오기 취소) 그 페이지의 댓글도 함께 지워진다.
CREATE TABLE page_comments (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  page_id    INTEGER NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
  author_id  INTEGER NOT NULL REFERENCES users(id),
  body       TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT
);
CREATE INDEX idx_page_comments_page ON page_comments (page_id, id);
