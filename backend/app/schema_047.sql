-- 047: 회원가입 요청 거절 사유 (2026-12-04 요청자 지시 — 거절할 때 사유를 반드시 적는다).
-- 요청 사유(reason)는 처리하면 지우지만(schema_032), 거절 사유는 처리한 사람이 남기는 기록이라 남긴다. 감사 로그 signup.reject 에도 들어간다
ALTER TABLE signup_requests ADD COLUMN reject_reason TEXT;
