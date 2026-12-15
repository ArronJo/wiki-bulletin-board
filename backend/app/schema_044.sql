-- 044: 타임라인 아래에 하위 타임라인 (2026-12-03 요청자 지시 — 페이지처럼 왼쪽 메뉴에서 접고 펴는 나무 모양).
-- parent_id 가 없으면 맨 위. 이름은 여전히 스페이스 안에서 겹치지 않는다 (timelines_name)
ALTER TABLE timelines ADD COLUMN parent_id INTEGER REFERENCES timelines(id);
CREATE INDEX timelines_parent ON timelines(parent_id);
-- 데이터 관리 가져오기가 넣는 중인 타임라인 (pages.import_job 과 같다) — 실패하면 이 표시로 찾아 지운다
ALTER TABLE timelines ADD COLUMN import_job TEXT;
