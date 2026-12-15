-- 049: 개인별 유출 항목 조회 (2026-12-07 요청자 지시). 유출 안내마다 대상자별 유출 항목을 올려 두면, 대상자가 식별값 + 조회 코드로 자기 것만 본다.
-- 식별값(이메일 · 아이디 · 고객번호 등)과 조회 코드는 저장하지 않는다 — HMAC-SHA256(DB 밖 키, 안내 번호 · 식별값 · 코드) 만 둔다.
-- 이 표만 새어서는 누가 대상자인지 알 수 없고, 코드를 대입해 볼 수도 없다 (breach_notice_api.py 머리말의 세 번째 표).
CREATE TABLE breach_notice_subjects (
  id           INTEGER PRIMARY KEY,
  notice_id    INTEGER NOT NULL REFERENCES breach_notices(id) ON DELETE CASCADE,  -- 초안을 지우면 함께 지워진다
  lookup_hash  TEXT    NOT NULL UNIQUE,
  items        TEXT    NOT NULL,                 -- 이 사람의 유출 항목 (한 줄)
  created_at   TEXT    NOT NULL
);
CREATE INDEX breach_notice_subjects_notice ON breach_notice_subjects(notice_id);
