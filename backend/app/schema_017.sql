-- 017: 사람마다 스페이스에 마지막으로 들어간 때 (FR-142). 스페이스 팝업 메뉴의 "최근 스페이스" 용.
-- 기록(로그)이 아니라 스페이스마다 한 줄 — 들어갈 때마다 시각만 덮어쓴다.
CREATE TABLE project_visits (
  user_id    INTEGER NOT NULL REFERENCES users(id),
  project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  visited_at TEXT    NOT NULL,
  PRIMARY KEY (user_id, project_id)
);
