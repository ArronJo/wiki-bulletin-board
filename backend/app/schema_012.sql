-- 012: 프로젝트 아바타 — 색 · 아이콘 고르기 (FR-132). NULL 이면 기본값(번호로 정한 색 · 이름 첫 글자).
-- 고를 수 있는 값은 project_avatar.py 한 곳에 있다.
ALTER TABLE projects ADD COLUMN avatar_color TEXT;
ALTER TABLE projects ADD COLUMN avatar_icon TEXT;
