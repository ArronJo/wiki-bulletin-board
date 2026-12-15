-- 034: IP 차단 목록 (FR-165 변경, 2026-11-26 요청자 지시). 'IP 차단'(ip_block) 이 켜져 있으면 언제나 막는다.
-- 한 줄은 주소 범위(network) 또는 장소(country [· region [· city]]) 중 하나 — 장소는 IP 위치 데이터로 판정한다
-- (나라 하나도 주소 구간이 수천~수만 개라 범위로 옮겨 적지 않는다). 해외 IP 차단(geo_block)의 예외 목록은 geo_allow (schema_033)
CREATE TABLE ip_deny (
  id          INTEGER PRIMARY KEY,
  kind        TEXT    NOT NULL CHECK (kind IN ('network', 'place')),
  network     TEXT,                      -- kind = network: 정규화한 범위 (주소 하나는 /32 · /128)
  country     TEXT,                      -- kind = place: ISO 두 글자
  region      TEXT    NOT NULL DEFAULT '',
  city        TEXT    NOT NULL DEFAULT '',
  note        TEXT    NOT NULL DEFAULT '',
  source      TEXT    NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'location', 'access')),  -- 직접 입력 · IP 위치 데이터 · 접속 기록
  created_at  TEXT    NOT NULL,
  created_by  INTEGER REFERENCES users(id),
  CHECK ((kind = 'network' AND network IS NOT NULL) OR (kind = 'place' AND country IS NOT NULL))
);
CREATE UNIQUE INDEX ip_deny_network ON ip_deny(network) WHERE kind = 'network';
CREATE UNIQUE INDEX ip_deny_place ON ip_deny(country, region, city) WHERE kind = 'place';
