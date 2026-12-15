-- 035: 예외 허용 목록을 차단 목록(ip_deny)과 같은 모양으로 (FR-165 변경, 2026-11-26 요청자 지시).
-- 예외도 주소 범위 또는 장소(country [· region [· city]])를 넣을 수 있고, 어디서 넣었는지(source)를 남긴다.
-- 해외 차단만의 예외가 아니라 IP 차단 전체(차단 목록 · 해외 차단)의 예외라 이름을 geo_allow → ip_allow 로 바꾼다.
CREATE TABLE ip_allow (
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
CREATE UNIQUE INDEX ip_allow_network ON ip_allow(network) WHERE kind = 'network';
CREATE UNIQUE INDEX ip_allow_place ON ip_allow(country, region, city) WHERE kind = 'place';
INSERT INTO ip_allow (id, kind, network, note, source, created_at, created_by)
  SELECT id, 'network', network, note, 'manual', created_at, created_by FROM geo_allow ORDER BY id;
DROP TABLE geo_allow;
