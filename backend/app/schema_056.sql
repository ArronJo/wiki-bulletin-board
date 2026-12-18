-- 056: 링크 미리보기를 어느 페이지를 위해 가져왔는지 (6차 점검 F25 · F26).
-- 캐시는 주소마다 하나라 페이지와 묶지 않으면, 자기 페이지에 주소를 적어 남(개인 스페이스 포함)이 그 주소를 미리 봤는지 알 수 있었다.
-- 저장된 미리보기 · 축소본은 이 표에 그 페이지가 있을 때만 준다. 편집 화면에서 가져오거나 받은 페이지가 들어간다.
CREATE TABLE link_preview_pages (
  url     TEXT    NOT NULL,
  page_id INTEGER NOT NULL,
  PRIMARY KEY (url, page_id)
) WITHOUT ROWID;

-- 이미 쓰고 있는 미리보기 — 지금 판 본문에 그 주소가 있는 페이지와 묶는다 (보기 화면의 카드가 갑자기 비지 않게)
INSERT OR IGNORE INTO link_preview_pages (url, page_id)
  SELECT lp.url, p.id FROM link_previews lp
  JOIN pages p ON p.deleted_at IS NULL
  JOIN page_versions v ON v.id = p.current_version_id
  WHERE instr(v.body_json, lp.url) > 0;
