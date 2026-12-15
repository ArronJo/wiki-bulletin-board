-- 031: 장기 미사용 자동 잠금 (FR-86-2, 2026-11-26 요청자 지시).
-- reactivated_at: 관리자가 잠금 해제 · 비밀번호 초기화한 때 — 미사용 기간을 여기서부터 다시 센다 (풀자마자 다시 잠기지 않게)
-- lock_reason: 잠긴 까닭. 'dormant' = 장기 미사용 · 'too_many_failures' = 비밀번호 연속 오류. NULL = 이 칸이 생기기 전 잠금 (연속 오류)
ALTER TABLE users ADD COLUMN reactivated_at TEXT;
ALTER TABLE users ADD COLUMN lock_reason TEXT;
