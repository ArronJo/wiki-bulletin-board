-- 019: 시스템 설정 (FR-144) · 링크 미리보기 캐시 (FR-144).
-- 시스템 설정: 키마다 한 줄. 바꿀 때마다 감사 로그(system.setting)에 남는다 — 이 표는 지금 값만 둔다.
CREATE TABLE system_settings (
  key        TEXT PRIMARY KEY,
  value      TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  updated_by INTEGER REFERENCES users(id)
);

-- 링크 미리보기(OG) 캐시. 같은 주소는 정해진 시간 동안 다시 가져오지 않는다 (LINK_PREVIEW_TTL).
-- ok = 0 이면 가져오지 못한 주소 — 실패도 짧게 기억해 같은 주소로 계속 나가지 않게 한다.
CREATE TABLE link_previews (
  id          INTEGER PRIMARY KEY,
  url         TEXT    NOT NULL UNIQUE,
  ok          INTEGER NOT NULL,
  title       TEXT,
  description TEXT,
  site_name   TEXT,
  image       BLOB,      -- 대표 이미지 축소본 (서버가 받아 다시 만든 것). 보는 사람의 브라우저는 외부 사이트에 접속하지 않는다
  image_type  TEXT,
  fetched_at  TEXT    NOT NULL,
  fetched_by  INTEGER REFERENCES users(id)
);
CREATE INDEX link_previews_by_user ON link_previews(fetched_by, fetched_at);
