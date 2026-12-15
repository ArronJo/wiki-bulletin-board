-- 040: 스페이스 타임라인 (WBS, 2026-12-02 요청자 지시). 스페이스마다 일정 목록 하나 — 페이지가 아니다 (timeline_api.py)
CREATE TABLE timeline_items (
  id          INTEGER PRIMARY KEY,
  project_id  INTEGER NOT NULL REFERENCES projects(id),
  title       TEXT    NOT NULL,
  body        TEXT    NOT NULL DEFAULT '',   -- 내용 (글자만)
  start_date  TEXT    NOT NULL,              -- 'YYYY-MM-DD' (한국 날짜)
  end_date    TEXT    NOT NULL,              -- 'YYYY-MM-DD', start_date 이상
  status      TEXT    NOT NULL CHECK (status IN ('planned', 'in_progress', 'done', 'delayed', 'on_hold')),
  author_id   INTEGER NOT NULL REFERENCES users(id),
  created_at  TEXT    NOT NULL,
  updated_at  TEXT    NOT NULL,
  updated_by  INTEGER NOT NULL REFERENCES users(id),
  CHECK (end_date >= start_date)
);
CREATE INDEX timeline_items_project ON timeline_items(project_id, start_date);
