-- 016: 스페이스 레이블 (FR-139). 관리자가 붙인다. 고를 수 있는 꼴 · 개수는 project_labels.py 한 곳.
CREATE TABLE project_labels (
  project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  label      TEXT    NOT NULL,
  PRIMARY KEY (project_id, label)
);
CREATE INDEX project_labels_label ON project_labels(label);
