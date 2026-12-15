-- 024: 댓글의 답글 (2026-11-21 요청자 지시). 한 단계만 — 답글의 parent_id 는 최상위 댓글을 가리킨다.
-- deleted_at: 답글이 남아 있는 댓글을 지우면 내용을 비우고 자리만 남긴다. 남은 답글이 모두 지워지면 행도 지운다.
ALTER TABLE page_comments ADD COLUMN parent_id INTEGER REFERENCES page_comments(id) ON DELETE CASCADE;
ALTER TABLE page_comments ADD COLUMN deleted_at TEXT;
CREATE INDEX idx_page_comments_parent ON page_comments (parent_id);
