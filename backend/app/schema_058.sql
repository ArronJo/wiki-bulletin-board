-- 058: 다른 페이지가 쓰는 이미지 · 첨부 (2026-12-28). 파일은 올린 페이지(images.page_id)에 묶여 있어, 본문을 복사해 다른 페이지에
-- 붙여 넣은 뒤 원본 페이지를 지우면 그 페이지에서도 사라졌다. 저장할 때 누가 쓰는지 남기고, 원본을 비울 때 쓰는 페이지로 옮긴다
CREATE TABLE image_refs (
  image_id INTEGER NOT NULL REFERENCES images(id) ON DELETE CASCADE,
  page_id  INTEGER NOT NULL REFERENCES pages(id)  ON DELETE CASCADE,
  PRIMARY KEY (image_id, page_id)
) WITHOUT ROWID;
CREATE INDEX image_refs_page ON image_refs(page_id);

-- 이미 저장된 모든 버전에서 찾아 채운다. '/api/images/' 가 12자라 이름은 13번째 글자부터
INSERT OR IGNORE INTO image_refs (image_id, page_id)
SELECT i.id, v.page_id
FROM (SELECT page_id, CASE WHEN json_valid(body_json) THEN body_json ELSE '{}' END AS body
      FROM page_versions WHERE instr(body_json, '/api/images/') > 0) v,
     json_tree(v.body) t
JOIN images i ON i.stored_name = substr(t.value, 13)
WHERE t.key IN ('src', 'image') AND t.type = 'text' AND t.value LIKE '/api/images/%' AND i.page_id <> v.page_id;
