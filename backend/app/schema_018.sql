-- 018: 임시 비밀번호 만료 시각 (FR-64). 관리자 등록 · 초기화 · 비상 CLI 가 발급할 때 채우고, 본인이 바꾸면 지운다.
-- must_change_password = 1 인데 이 값이 비어 있으면 예전 고정 초기 비밀번호다 — 만료로 본다 (다시 발급해야 한다).
ALTER TABLE users ADD COLUMN temp_password_expires_at TEXT;
