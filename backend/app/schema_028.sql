-- 028: 한 사람 한 세션 (FR-158) · 디바이스 관리 (FR-159), 2026-11-24 요청자 지시
-- 세션마다 로그인한 기기의 접속 주소와 브라우저 정보를 둔다 — 디바이스 관리 화면이 보여 준다
ALTER TABLE sessions ADD COLUMN client_ip TEXT;
ALTER TABLE sessions ADD COLUMN user_agent TEXT;
ALTER TABLE sessions ADD COLUMN ua_platform_version TEXT;
-- 다른 기기의 새 로그인에 밀려 끊긴 세션. 그 쿠키로 다시 오면 '다른 기기에서 로그인' 을 알려 준다 (그냥 '로그인 필요' 가 아니라).
-- 세션 최대 수명(SESSION_MAX_LIFETIME)이 지나면 정리 작업이 지운다 — 그 뒤에는 어차피 만료된 쿠키다
CREATE TABLE sessions_replaced (
  id_hash     TEXT    PRIMARY KEY,
  user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  replaced_at TEXT    NOT NULL
);
CREATE INDEX sessions_replaced_at ON sessions_replaced(replaced_at);
