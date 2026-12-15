-- 002: 페이지 · 버전 · 검색 색인 · 이미지 (docs/design/04. 데이터 모델.md §3-3 ~ 3-6)

CREATE TABLE pages (
  id                 INTEGER PRIMARY KEY,
  parent_id          INTEGER REFERENCES pages(id),
  position           INTEGER NOT NULL,
  title              TEXT    NOT NULL,
  author_id          INTEGER NOT NULL REFERENCES users(id),
  current_version_id INTEGER REFERENCES page_versions(id),
  created_at         TEXT    NOT NULL,
  updated_at         TEXT    NOT NULL,
  updated_by         INTEGER NOT NULL REFERENCES users(id),
  deleted_at         TEXT,
  deleted_by         INTEGER REFERENCES users(id),
  delete_batch_id    TEXT,
  trashed_parent_id  INTEGER,
  trashed_position   INTEGER
);
CREATE INDEX pages_parent ON pages(parent_id, position);
CREATE INDEX pages_author ON pages(author_id);
CREATE INDEX pages_deleted ON pages(deleted_at);
CREATE INDEX pages_batch ON pages(delete_batch_id);

CREATE TABLE page_versions (
  id                       INTEGER PRIMARY KEY,
  page_id                  INTEGER NOT NULL REFERENCES pages(id),
  version_no               INTEGER NOT NULL,
  title                    TEXT    NOT NULL,
  body_json                TEXT    NOT NULL,
  body_text                TEXT    NOT NULL,
  created_at               TEXT    NOT NULL,
  created_by               INTEGER NOT NULL REFERENCES users(id),
  restored_from_version_id INTEGER REFERENCES page_versions(id),
  UNIQUE (page_id, version_no)
);

CREATE VIRTUAL TABLE pages_fts USING fts5(title, body_text, tokenize = 'trigram');

CREATE TABLE images (
  id            INTEGER PRIMARY KEY,
  page_id       INTEGER NOT NULL REFERENCES pages(id),
  stored_name   TEXT    NOT NULL UNIQUE,
  original_name TEXT    NOT NULL,
  mime_type     TEXT    NOT NULL,
  size_bytes    INTEGER NOT NULL,
  sha256        TEXT    NOT NULL,
  uploaded_at   TEXT    NOT NULL,
  uploaded_by   INTEGER NOT NULL REFERENCES users(id)
);
CREATE INDEX images_page ON images(page_id);
