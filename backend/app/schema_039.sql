-- 039: 사용자 활동 (대시보드 DAU · MAU, 2026-12-01 요청자 지시). 사용자 · 시간(UTC, 1시간 단위)마다 한 줄 —
-- 로그인한 요청이 오면 그 시간에 한 번 넣는다 (sessions.load_sid). 몇 번 썼는지는 세지 않는다 (활동한 사람 수만)
CREATE TABLE user_activity (
  user_id INTEGER NOT NULL REFERENCES users(id),
  hour    TEXT    NOT NULL,  -- 'YYYY-MM-DDTHH' (UTC)
  PRIMARY KEY (user_id, hour)
) WITHOUT ROWID;
CREATE INDEX user_activity_hour ON user_activity(hour);
-- 이전 기록 — 감사 로그에 남은 사용자 행동(로그인 · 저장 등)으로 채운다. 그 전에는 보기만 한 시간은 없다
INSERT OR IGNORE INTO user_activity (user_id, hour)
  SELECT actor_user_id, substr(at, 1, 13) FROM audit_logs WHERE actor_user_id IS NOT NULL;
