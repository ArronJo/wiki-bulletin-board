-- 048: 개인정보 유출 안내 게시 (2026-12-07 요청자 지시). 최고 관리자가 쓰고 게시하면 로그인 화면 · 로그인 뒤 화면 위에 보인다.
-- 칸은 개인정보 보호법 제34조①1~7호의 알릴 사항과 같다 (breach_notice_api.py 머리말).
-- 게시한 안내는 지우지 않는다 — 게시를 끝내도(closed) 무엇을 언제 알렸는지 기록으로 남는다. 지울 수 있는 것은 초안뿐
CREATE TABLE breach_notices (
  id            INTEGER PRIMARY KEY AUTOINCREMENT, -- 지운 초안의 번호를 다시 쓰지 않는다 (감사 로그의 대상 번호가 다른 안내를 가리키지 않게)
  kind          TEXT    NOT NULL DEFAULT 'breach' CHECK (kind IN ('breach', 'possible')),  -- 유출 · 유출 가능성 (법 제34조① · ②)
  status        TEXT    NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'published', 'closed')),
  title         TEXT    NOT NULL,
  items         TEXT    NOT NULL DEFAULT '',       -- 1호 유출등이 된 개인정보의 항목
  occurred      TEXT    NOT NULL DEFAULT '',       -- 2호 시점과 경위
  protect       TEXT    NOT NULL DEFAULT '',       -- 3호 정보주체가 할 수 있는 방법
  response      TEXT    NOT NULL DEFAULT '',       -- 4호 대응조치 및 피해 구제절차
  contact       TEXT    NOT NULL DEFAULT '',       -- 5호 담당부서 및 연락처
  rights        TEXT    NOT NULL DEFAULT '',       -- 6호 손해배상 · 분쟁조정 등 권리와 행사 방법
  extra         TEXT    NOT NULL DEFAULT '',       -- 7호 그 밖의 사항 (선택)
  created_at    TEXT    NOT NULL,
  created_by    INTEGER REFERENCES users(id),
  updated_at    TEXT    NOT NULL,
  updated_by    INTEGER REFERENCES users(id),
  published_at  TEXT,
  closed_at     TEXT
);
CREATE INDEX breach_notices_status ON breach_notices(status, published_at);
