-- 011: 내보내기 · 가져오기를 백그라운드 작업으로 (FR-127 ~ 131, D-47 · 48).
-- 작업 중에는 해당 프로젝트를 잠근다 — 보기 · 편집 · 검색 · 트리 모두 막는다 (locks.py 한 곳에서 판정).
ALTER TABLE projects ADD COLUMN lock_job TEXT;    -- 잠근 작업 id. NULL 이면 열림
ALTER TABLE projects ADD COLUMN lock_kind TEXT;   -- 'export' · 'import' (화면 안내용)
ALTER TABLE projects ADD COLUMN import_job TEXT;  -- 새 프로젝트로 가져오는 중 — 끝나기 전에는 목록에도 없다
ALTER TABLE pages ADD COLUMN import_job TEXT;     -- 가져오는 중에 넣은 페이지 — 실패하면 이것으로 찾아 지운다

CREATE TABLE data_jobs (
  id          TEXT    PRIMARY KEY,
  kind        TEXT    NOT NULL,             -- 'export' · 'import'
  state       TEXT    NOT NULL,             -- 'running' · 'done' · 'failed'
  active      INTEGER UNIQUE,               -- 도는 동안 1, 끝나면 NULL — 한 번에 하나만 돈다
  phase       TEXT,                         -- 화면에 보일 단계
  done        INTEGER NOT NULL DEFAULT 0,
  total       INTEGER NOT NULL DEFAULT 0,
  message     TEXT,                         -- 실패 사유
  result_json TEXT,
  file_name   TEXT,                         -- 내보내기 결과 zip 이름 (data/jobs/ 아래)
  project_ids TEXT    NOT NULL DEFAULT '[]',
  created_by  INTEGER NOT NULL REFERENCES users(id),
  created_at  TEXT    NOT NULL,
  updated_at  TEXT    NOT NULL
);
