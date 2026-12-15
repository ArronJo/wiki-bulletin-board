-- 043: 비밀번호 변경 주기 안내 (2026-12-02 요청자 지시 — 회사 내부 지침 3개월). 마지막으로 비밀번호를 바꾼 때 ·
-- 이번 로그인(세션)에서 '다음에 변경하기' 를 눌렀는지. 이전 사용자는 이 변경을 적용한 때부터 센다 (그 전 기록이 없다)
ALTER TABLE users ADD COLUMN password_changed_at TEXT;
UPDATE users SET password_changed_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE deleted_at IS NULL;
ALTER TABLE sessions ADD COLUMN password_reminder_later INTEGER NOT NULL DEFAULT 0;
