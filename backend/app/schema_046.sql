-- 046: 휴지통 묶음을 맨 위 페이지 하나씩으로 나눈다 (2026-12-04 요청자 지시 — 한 번에 지운 페이지들이 한 줄로 묶여 보였다).
-- 한 묶음(delete_batch_id)에 맨 위 페이지(같은 묶음 안에 부모가 없는 페이지)가 여럿이면, 맨 위 페이지마다
-- '<옛 묶음>-<맨 위 페이지 번호>' 로 새 묶음을 주고 그 아래 페이지가 따라간다. 맨 위가 하나인 묶음은 그대로 둔다.
-- 감사 로그에 남은 옛 묶음 번호는 새 번호의 앞부분으로 찾을 수 있다.
WITH RECURSIVE
  roots(id, batch) AS (
    SELECT p.id, p.delete_batch_id FROM pages p
    WHERE p.deleted_at IS NOT NULL AND p.delete_batch_id IS NOT NULL
      AND NOT EXISTS (SELECT 1 FROM pages q WHERE q.id = p.trashed_parent_id AND q.delete_batch_id = p.delete_batch_id)
  ),
  multi(batch) AS (SELECT batch FROM roots GROUP BY batch HAVING COUNT(*) > 1),
  tree(id, root, batch) AS (
    SELECT r.id, r.id, r.batch FROM roots r JOIN multi m ON m.batch = r.batch
    UNION ALL
    SELECT c.id, t.root, t.batch FROM pages c JOIN tree t ON c.trashed_parent_id = t.id AND c.delete_batch_id = t.batch
  )
UPDATE pages SET delete_batch_id = (SELECT t.batch || '-' || t.root FROM tree t WHERE t.id = pages.id)
WHERE id IN (SELECT id FROM tree);
