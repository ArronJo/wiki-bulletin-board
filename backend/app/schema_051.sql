-- 051: 가입 요청을 보낸 주소의 해시 (2026-12-08 요청자 결정, 보안 점검 F30).
-- 한 주소가 처리 대기 요청을 SIGNUP_PENDING_PER_SOURCE 건까지만 갖게 센다 — 메모리 상한은 재기동하면 사라져 대기열을 채울 수 있었다.
-- 주소 그대로가 아니라 SHA-256 만 둔다 (주소는 이미 감사 로그에 있다 — 여기서 또 보이지 않게). 처리하면 지운다
ALTER TABLE signup_requests ADD COLUMN source_hash TEXT;
CREATE INDEX signup_requests_source ON signup_requests(source_hash) WHERE status = 'pending';
