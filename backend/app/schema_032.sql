-- 032: 회원가입 요청 (FR-87, 2026-11-26 요청자 지시). 로그인 화면에서 요청 → primary-owner 가 승인(임시 비밀번호 발급) · 거절.
-- email · reason 은 처리(승인 · 거절)하면 지운다 — 개인정보를 필요한 동안만 둔다. 감사 로그 · 서버 로그에는 넣지 않는다
CREATE TABLE signup_requests (
  id            INTEGER PRIMARY KEY,
  login_id      TEXT    NOT NULL,                 -- 원하는 아이디. 요청 때는 겹쳐도 받는다(아이디 존재를 알려 주지 않게) — 승인 때 막는다
  display_name  TEXT    NOT NULL,
  department    TEXT    NOT NULL,
  email         TEXT,                             -- 사내 이메일. 처리하면 NULL
  reason        TEXT,                             -- 요청 사유(선택). 처리하면 NULL
  status        TEXT    NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
  requested_at  TEXT    NOT NULL,
  processed_at  TEXT,
  processed_by  INTEGER REFERENCES users(id),
  user_id       INTEGER REFERENCES users(id)      -- 승인으로 만든 계정
);
CREATE INDEX signup_requests_pending ON signup_requests(status, requested_at);
