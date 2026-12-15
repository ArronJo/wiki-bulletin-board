-- 026: 가져온 글의 원본 작성자 (FR-125-1, D-67, 2026-11-23 요청자 지시).
-- 가져온 글의 작성자는 가져온 사람이다. 파일에 적힌 아이디는 검증할 수 없어 권한에 쓰지 않고 표시용 글자로만 둔다.
ALTER TABLE pages ADD COLUMN source_author TEXT;
ALTER TABLE page_versions ADD COLUMN source_author TEXT;
ALTER TABLE page_comments ADD COLUMN source_author TEXT;
