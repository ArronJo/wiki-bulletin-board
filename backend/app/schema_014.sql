-- 014: 첫 화면 "최신 업데이트 살펴보기" — 모든 저장을 시간순으로 훑는다 (FR-137).
CREATE INDEX page_versions_created ON page_versions(created_at);
