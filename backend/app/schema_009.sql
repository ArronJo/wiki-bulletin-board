-- 009: 프로젝트 (FR-110 ~ 116, D-36 ~ 40). 페이지를 묶는 맨 위 단위.
-- 읽기는 지금처럼 모두 (D-36). 프로젝트는 관리자가 만든다 (D-39).
CREATE TABLE projects (
  id         INTEGER PRIMARY KEY,
  name       TEXT    NOT NULL,
  created_at TEXT    NOT NULL,
  created_by INTEGER REFERENCES users(id),
  updated_at TEXT    NOT NULL
);
CREATE UNIQUE INDEX projects_name_unique ON projects(lower(name));

-- 프로젝트 편집자: 그 프로젝트의 모든 페이지를 편집한다 (D-40). 관리자가 준다
CREATE TABLE project_editors (
  project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  user_id    INTEGER NOT NULL REFERENCES users(id),
  granted_by INTEGER NOT NULL REFERENCES users(id),
  granted_at TEXT    NOT NULL,
  PRIMARY KEY (project_id, user_id)
);
CREATE INDEX project_editors_user ON project_editors(user_id);

-- 있던 페이지는 모두 프로젝트 하나에 넣는다 (D-37). 이름은 관리자가 나중에 바꾼다
INSERT INTO projects (id, name, created_at, updated_at)
VALUES (1, '기본', strftime('%Y-%m-%dT%H:%M:%SZ', 'now'), strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
ALTER TABLE pages ADD COLUMN project_id INTEGER REFERENCES projects(id);
UPDATE pages SET project_id = 1;
CREATE INDEX pages_project ON pages(project_id, parent_id);
-- ALTER 로는 NOT NULL 을 걸 수 없어 트리거로 막는다
CREATE TRIGGER pages_project_required_insert BEFORE INSERT ON pages WHEN NEW.project_id IS NULL
BEGIN SELECT RAISE(ABORT, 'pages.project_id is required'); END;
CREATE TRIGGER pages_project_required_update BEFORE UPDATE OF project_id ON pages WHEN NEW.project_id IS NULL
BEGIN SELECT RAISE(ABORT, 'pages.project_id is required'); END;

-- 같은 제목 금지는 프로젝트 안에서만 (D-38). schema_005 의 위키 전체 색인을 바꾼다
DROP INDEX pages_title_unique;
CREATE UNIQUE INDEX pages_title_unique ON pages(project_id, lower(title)) WHERE deleted_at IS NULL;
