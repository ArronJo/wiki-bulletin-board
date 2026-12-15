-- 015: 스페이스 별표(즐겨찾기) — 사람마다 따로 (FR-138). 첫 화면 왼쪽 메뉴에 모아 보인다.
CREATE TABLE project_stars (
  user_id    INTEGER NOT NULL REFERENCES users(id),
  project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  starred_at TEXT    NOT NULL,
  PRIMARY KEY (user_id, project_id)
);
