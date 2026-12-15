-- 025: 페이지 가로 폭 (FR-153, 2026-11-23 요청자 지시). 보기 · 편집이 같은 값을 쓴다. 기본은 지금 보기 화면 폭(좁게).
ALTER TABLE pages ADD COLUMN width_mode TEXT NOT NULL DEFAULT 'narrow' CHECK (width_mode IN ('narrow', 'wide'));
