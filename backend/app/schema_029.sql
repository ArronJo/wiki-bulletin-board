-- 029: IP 위치 (디바이스 관리 FR-159-1, 2026-11-24 요청자 지시). 출처 파일을 scripts/ip-location.sh 가 넣는다 — 서버는 읽기만 한다.
-- 출처의 구간은 빈틈없이 이어진다(2026-11 판 실측: 빈틈 0) — 시작 주소만 두고 '시작 <= 주소 인 가장 큰 시작' 으로 찾는다.
CREATE TABLE ip_places (
  id      INTEGER PRIMARY KEY,
  country TEXT    NOT NULL,          -- ISO 3166-1 두 글자 (ZZ: 예약 · 미지정)
  region  TEXT    NOT NULL DEFAULT '',
  city    TEXT    NOT NULL DEFAULT ''
);
CREATE TABLE ip_v4 (
  start    INTEGER PRIMARY KEY,       -- IPv4 를 정수로 (rowid 라 따로 색인이 없다)
  place_id INTEGER NOT NULL
);
CREATE TABLE ip_v6 (
  start    BLOB    PRIMARY KEY,       -- IPv6 16바이트 (바이트 순서 = 주소 순서)
  place_id INTEGER NOT NULL
) WITHOUT ROWID;
-- 지금 들어 있는 출처 한 줄. 화면의 출처 표기(라이선스 조건)와 '언제 판' 인지를 여기서 읽는다
CREATE TABLE ip_location_source (
  id          INTEGER PRIMARY KEY CHECK (id = 1),
  provider    TEXT    NOT NULL,
  file_name   TEXT    NOT NULL,
  sha256      TEXT    NOT NULL,
  ranges      INTEGER NOT NULL,
  places      INTEGER NOT NULL,
  loaded_at   TEXT    NOT NULL,
  loaded_by   TEXT
);
