-- 057: 타임라인 일정 순서 (2026-12-21 요청자 지시). 순서는 사람이 드래그로 정한다 — 시작일 순 자동 정렬을 대신한다.
-- 이미 있는 일정은 지금까지 보이던 순서(시작일 → 종료일 → 번호)대로 0 부터 번호를 매긴다
ALTER TABLE timeline_items ADD COLUMN position INTEGER NOT NULL DEFAULT 0;

UPDATE timeline_items SET position = (
  SELECT COUNT(*) FROM timeline_items o
  WHERE o.timeline_id = timeline_items.timeline_id
    AND (o.start_date, o.end_date, o.id) < (timeline_items.start_date, timeline_items.end_date, timeline_items.id));

CREATE INDEX timeline_items_order ON timeline_items(timeline_id, position);
