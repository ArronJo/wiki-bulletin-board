-- 027: 페이지 별표(즐겨찾기) — 사람마다 따로 (FR-156, 2026-11-24 요청자 지시). 왼쪽 메뉴 '즐겨찾기' 에 모아 보인다.
-- 휴지통에 들어가면 목록에서만 빠지고, 되살리면 다시 보인다. 완전히 지우면 함께 사라진다.
CREATE TABLE page_stars (
  user_id    INTEGER NOT NULL REFERENCES users(id),
  page_id    INTEGER NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
  starred_at TEXT    NOT NULL,
  PRIMARY KEY (user_id, page_id)
);
CREATE INDEX page_stars_page ON page_stars(page_id);
