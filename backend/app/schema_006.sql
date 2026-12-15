-- 006: 페이지별 편집 권한 (FR-51-1 · D-27). 등록자가 사용자에게 준다.
-- 상위 페이지에 준 권한은 모든 하위 페이지에 이어진다 — 저장은 준 페이지에만 하고 판정 때 상위를 거슬러 본다.
CREATE TABLE page_editors (
  page_id    INTEGER NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
  user_id    INTEGER NOT NULL REFERENCES users(id),
  granted_by INTEGER NOT NULL REFERENCES users(id),
  granted_at TEXT    NOT NULL,
  PRIMARY KEY (page_id, user_id)
);
CREATE INDEX page_editors_user ON page_editors(user_id);
