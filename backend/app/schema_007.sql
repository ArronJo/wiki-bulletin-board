-- 007: 공동 편집 초안 (FR-21-2 · D-28). 동기화 서버(Hocuspocus)가 Yjs 상태를 여기에 맡긴다.
-- 버전(page_versions)은 '저장' 을 누를 때만 생긴다 — 이 표는 저장하지 않은 공동 초안이다.
-- epoch: 초안을 버리거나 지난 버전으로 되돌리면 1 올린다. 옛 epoch 로 오는 저장은 거부한다 (메모리에 남은 옛 초안이 덮어쓰지 못하게).
-- contributors: 마지막 저장 뒤 초안을 고친 사용자 id (JSON 배열). 저장할 때 감사 로그에 남기고 비운다.
CREATE TABLE page_collab (
  page_id      INTEGER PRIMARY KEY REFERENCES pages(id) ON DELETE CASCADE,
  epoch        INTEGER NOT NULL DEFAULT 0,
  state        BLOB,
  contributors TEXT    NOT NULL DEFAULT '[]',
  updated_at   TEXT
);
