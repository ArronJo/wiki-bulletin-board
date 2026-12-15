-- 022: 감사 로그에 OS 버전 Client Hint (Sec-CH-UA-Platform-Version) 원문을 남긴다 (2026-11-20 요청자 지시, D-35 변경).
-- 데스크톱 User-Agent 의 OS 부분은 고정값이다 (Windows 11 도 "Windows NT 10.0", macOS 는 늘 10_15_7). 이 값으로 OS 버전을 바로잡는다
-- OS 별 해석: backend/app/audit_api.py _os_version_from_hint. Linux 는 빈 값, 보내지 않는 브라우저도 있다.
-- 사슬: user_agent 와 같이 값이 있는 행만 해시 본문에 넣는다 — 그 전 행의 해시는 그대로 맞는다 (audit.py _fields_of).
ALTER TABLE audit_logs ADD COLUMN ua_platform_version TEXT;
