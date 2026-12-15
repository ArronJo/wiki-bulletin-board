-- 021: 처음 띄울 때 기본 스페이스를 두지 않는다 (2026-11-20 요청자 지시).
-- schema_009 가 만든 '기본'(id 1) 을 지운다 — 이름이 그대로이고 페이지(휴지통 포함)가 하나도 없을 때만. 쓰고 있던 서버의 것은 그대로 둔다.
-- 009 를 고치지 않는 이유: 이미 적용된 서버는 다시 돌지 않아 결과가 서버마다 달라진다.
CREATE TEMP TABLE drop_default AS
  SELECT id FROM projects
  WHERE id = 1 AND name = '기본' AND personal_of IS NULL
    AND NOT EXISTS (SELECT 1 FROM pages WHERE project_id = 1);
DELETE FROM project_editors WHERE project_id IN (SELECT id FROM drop_default);
DELETE FROM project_stars   WHERE project_id IN (SELECT id FROM drop_default);
DELETE FROM project_labels  WHERE project_id IN (SELECT id FROM drop_default);
DELETE FROM project_visits  WHERE project_id IN (SELECT id FROM drop_default);
DELETE FROM projects        WHERE id IN (SELECT id FROM drop_default);
DROP TABLE drop_default;
