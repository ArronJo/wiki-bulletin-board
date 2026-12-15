-- 020: 개인 스페이스 (FR-145). personal_of 가 있으면 그 사람의 개인 스페이스 — 본인과 primary-owner 만 볼 수 있다.
-- 한 사람에 하나. 공개 스페이스는 NULL.
ALTER TABLE projects ADD COLUMN personal_of INTEGER REFERENCES users(id);
CREATE UNIQUE INDEX projects_personal_of ON projects(personal_of) WHERE personal_of IS NOT NULL;
-- 이름은 공개 스페이스끼리만 겹치지 않으면 된다. 개인 스페이스 이름이 공개 스페이스 이름 검사에 걸리면
-- '그런 이름의 스페이스가 있다' 는 사실로 남의 개인 스페이스가 드러난다
DROP INDEX projects_name_unique;
CREATE UNIQUE INDEX projects_name_unique ON projects(lower(name)) WHERE personal_of IS NULL;
