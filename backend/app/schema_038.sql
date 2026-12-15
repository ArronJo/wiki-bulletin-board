-- 038: 파일 삭제 (FR-167, 2026-11-30 요청자 지시). 지우면 바로 숨기고(deleted_at), 휴지통 보관 기간이 지나면
-- 정리 작업이 파일과 행을 함께 지운다. 그 사이 owner 이상이 되살릴 수 있다. 사유는 감사 로그에도 남는다
ALTER TABLE images ADD COLUMN deleted_at TEXT;
ALTER TABLE images ADD COLUMN deleted_by INTEGER REFERENCES users(id);
ALTER TABLE images ADD COLUMN delete_reason TEXT;
CREATE INDEX images_deleted ON images(deleted_at) WHERE deleted_at IS NOT NULL;
