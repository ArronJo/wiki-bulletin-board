-- 033: 해외 IP 차단의 예외 허용 목록 (FR-165, 2026-11-26 요청자 지시). 차단을 켜고 끄는 값은 system_settings 의 geo_block
CREATE TABLE geo_allow (
  id          INTEGER PRIMARY KEY,
  network     TEXT    NOT NULL UNIQUE,   -- 정규화한 주소 범위 (예: 203.0.113.0/24 · 2001:db8::/32). 주소 하나는 /32 · /128
  note        TEXT    NOT NULL DEFAULT '',
  created_at  TEXT    NOT NULL,
  created_by  INTEGER REFERENCES users(id)
);
