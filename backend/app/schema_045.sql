-- 045: 로그인 때 유출된 비밀번호로 확인된 때 (2026-12-03 요청자 지시 — 시스템 설정 password_breach_login).
-- 값이 있으면 비밀번호를 바꾸기 전에는 다른 기능을 쓸 수 없다 (must_change_password 와 같은 막기).
-- must_change_password 를 쓰지 않는 까닭: 그 칸은 임시 비밀번호 만료(temp_password_expires_at)와 짝이라, 켜면 만료로 읽혀 로그인이 막힌다.
-- 본인 변경 · 관리자 초기화 · CLI 초기화가 비운다.
ALTER TABLE users ADD COLUMN password_breached_at TEXT;
