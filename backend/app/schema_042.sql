-- 042: 스페이스 하나에 타임라인 여러 개 (2026-12-02 요청자 지시). 일정(timeline_items)은 타임라인 하나에 속한다
CREATE TABLE timelines (
  id          INTEGER PRIMARY KEY,
  project_id  INTEGER NOT NULL REFERENCES projects(id),
  name        TEXT    NOT NULL,
  position    INTEGER NOT NULL DEFAULT 0,  -- 왼쪽 메뉴 순서 (만든 순서)
  created_by  INTEGER NOT NULL REFERENCES users(id),
  created_at  TEXT    NOT NULL,
  updated_at  TEXT    NOT NULL
);
CREATE UNIQUE INDEX timelines_name ON timelines(project_id, lower(name));
ALTER TABLE timeline_items ADD COLUMN timeline_id INTEGER REFERENCES timelines(id);
-- 이미 있던 일정 — 스페이스마다 '타임라인' 하나를 만들어 옮긴다
INSERT INTO timelines (project_id, name, position, created_by, created_at, updated_at)
  SELECT project_id, '타임라인', 0, (SELECT author_id FROM timeline_items i2 WHERE i2.project_id = i.project_id ORDER BY id LIMIT 1),
         MIN(created_at), MAX(updated_at)
  FROM timeline_items i GROUP BY project_id;
UPDATE timeline_items SET timeline_id = (SELECT t.id FROM timelines t WHERE t.project_id = timeline_items.project_id);
CREATE INDEX timeline_items_timeline ON timeline_items(timeline_id, start_date);
