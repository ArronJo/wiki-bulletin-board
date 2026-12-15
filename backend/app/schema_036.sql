-- 036: 사용자가 고른 화면 언어 (다국어, 2026-11-30 요청자 지시). NULL 이면 고른 적 없음 — 브라우저 언어를 따른다
ALTER TABLE users ADD COLUMN locale TEXT CHECK (locale IN ('ko', 'en'));
