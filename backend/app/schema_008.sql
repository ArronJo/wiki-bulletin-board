-- 008: 감사 로그에 브라우저가 보낸 User-Agent 원문 (FR-99-1 · D-35).
-- 해석(브라우저 · OS 이름과 버전)은 저장하지 않고 볼 때 한다 — 원문이 증적이고, 해석 규칙은 패키지 갱신으로 나아진다.
-- 사슬: 값이 있는 행만 해시 본문에 user_agent 를 넣는다. 이 컬럼이 생기기 전 행(NULL)의 해시는 그대로 맞는다 (audit.py _fields_of).
ALTER TABLE audit_logs ADD COLUMN user_agent TEXT;
