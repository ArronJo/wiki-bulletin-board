-- 041: 타임라인 일정에 붙인 문서 (2026-12-02 요청자 지시). 파일은 uploads/spaces/<space>/timeline/<stored_name> (image_store.timeline_path)
CREATE TABLE timeline_files (
  id            INTEGER PRIMARY KEY,
  item_id       INTEGER NOT NULL REFERENCES timeline_items(id),
  project_id    INTEGER NOT NULL REFERENCES projects(id),
  stored_name   TEXT    NOT NULL UNIQUE,  -- 보안 난수 + 확장자
  original_name TEXT    NOT NULL,         -- 표시 · 내려받기 이름
  mime_type     TEXT    NOT NULL,
  size_bytes    INTEGER NOT NULL,
  sha256        TEXT    NOT NULL,
  uploaded_at   TEXT    NOT NULL,
  uploaded_by   INTEGER NOT NULL REFERENCES users(id)
);
CREATE INDEX timeline_files_item ON timeline_files(item_id);
