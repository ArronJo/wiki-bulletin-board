-- 013: 첫 화면의 "최근 작업" — 내가 저장한 버전을 사람별 · 시간순으로 찾는다 (FR-136).
CREATE INDEX page_versions_author ON page_versions(created_by, created_at);
