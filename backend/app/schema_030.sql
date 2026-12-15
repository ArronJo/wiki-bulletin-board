-- 030: 마지막 로그인 시각 (사용자 관리의 장기 미사용 표시 FR-86-1, 2026-11-26 요청자 지시).
-- 로그인에 성공할 때마다 갱신한다 (auth_api.py). 이미 있던 사용자는 감사 로그의 마지막 auth.login 으로 채운다.
ALTER TABLE users ADD COLUMN last_login_at TEXT;
UPDATE users SET last_login_at = (
  SELECT MAX(a.at) FROM audit_logs a WHERE a.action = 'auth.login' AND a.actor_user_id = users.id
);
