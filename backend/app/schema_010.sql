-- 010: 같은 요청 거르기 (NFR-14 · D-46). 같은 사용자의 같은 쓰기 요청이 짧은 시간(policy.REQUEST_GUARD_WINDOW_MS) 안에
-- 다시 오면 처리하지 않는다. 서버를 여럿 띄워도 같은 DB 를 보므로 함께 걸러진다 (프로세스 메모리에 두지 않는다).
-- key 는 해시 — 세션 ID · 본문 원문을 남기지 않는다. 오래된 행은 기록할 때 함께 지운다.
CREATE TABLE request_guard (
  key   TEXT    PRIMARY KEY,
  at_ms INTEGER NOT NULL
);
CREATE INDEX request_guard_at ON request_guard(at_ms);
