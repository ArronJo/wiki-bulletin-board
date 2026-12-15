-- 050: 같은 안내에 같은 대상자를 두 번 올리지 않게 (2026-12-07 요청자 지시 — 대상자를 CSV 와 한 명씩 나눠 올린다).
-- key_hash = HMAC-SHA256(DB 밖 키, 안내 번호 · 식별값) — 식별값은 여전히 저장하지 않는다. 조회는 lookup_hash 로 한다.
-- 049 에서 이미 올린 줄은 NULL 로 남는다 (식별값을 몰라 채울 수 없다) — 그 줄과의 겹침은 확인하지 못한다
ALTER TABLE breach_notice_subjects ADD COLUMN key_hash TEXT;
CREATE UNIQUE INDEX breach_notice_subjects_key ON breach_notice_subjects(notice_id, key_hash) WHERE key_hash IS NOT NULL;
