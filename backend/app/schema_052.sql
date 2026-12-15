-- 052: 띄어쓰기 무시 검색용 색인 (2026-12-08, 보안 점검 F10).
-- 제목 · 본문에서 띄어쓰기 · 문장부호 · 기호를 뺀 글자(search_index.compact)를 저장할 때 한 번 넣는다.
-- 예전에는 검색마다 모든 본문에 파이썬 함수를 불렀다. 채우기는 파이썬이 해야 해서 기동 때 search_index.ensure 가 한다
CREATE VIRTUAL TABLE pages_compact_fts USING fts5(title, body, tokenize = 'trigram');
