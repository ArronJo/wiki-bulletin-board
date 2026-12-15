-- 감사 로그 사슬의 해시 방식 (docs/design/03. 아키텍처.md §7-3). 값이 없으면 옛 방식(sha256)
CREATE TABLE audit_meta (
  k TEXT PRIMARY KEY,
  v TEXT NOT NULL
);
