-- 037: 작업 단계 · 실패 사유를 화면 언어로 (다국어, 2026-11-30 요청자 지시).
-- phase · message 는 지금처럼 한국어 문장, 아래 두 칸은 원문 + 자리 값(JSON, i18n.Msg) — 읽을 때 고른 언어로 바꾼다. NULL 이면 한국어 칸을 그대로
ALTER TABLE data_jobs ADD COLUMN phase_i18n TEXT;
ALTER TABLE data_jobs ADD COLUMN message_i18n TEXT;
