"""정책 값. 원본은 docs/design/01. 요구사항 정의.md §7 — 값을 바꾸면 그 표도 함께 바꾼다.

이 파일 밖에서 같은 숫자를 다시 적지 않는다.
"""

from datetime import timedelta

PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 64

SESSION_IDLE_TIMEOUT = timedelta(minutes=30)
INACTIVE_AFTER = timedelta(days=30)        # 기본값 (시스템 설정 inactive_days, account_policy.py). 장기 미사용 표시 (FR-86-1, 사용자 관리 화면)
DORMANT_LOCK_AFTER = timedelta(days=90)    # 기본값 (시스템 설정 dormant_lock_days, account_policy.py). 장기 미사용 자동 잠금 (FR-86-2). 관리자가 잠금 해제 · 비밀번호 초기화로 푼다
ADMIN_RESET_WATCH = timedelta(days=14)    # 관리자가 임시 비밀번호를 발급한 뒤 이 기간 동안 본인 개인 스페이스 열람을 기록 · 본인에게 알린다 (보안 점검 2차 F17)
SESSION_MAX_LIFETIME = timedelta(hours=8)   # 로그인한 뒤 계속 써도 이 시간이 지나면 다시 로그인 (D-23)
LOGIN_MAX_FAILURES = 5
# primary-owner 는 잠그지 않는다 (FR-68-2). 상한에 닿은 뒤로는 틀릴 때마다 기다리는 시간을 두 배로 늘린다
LOGIN_THROTTLE_FIRST = timedelta(minutes=1)
LOGIN_THROTTLE_MAX = timedelta(minutes=15)
# 로그인하지 않고 부를 수 있는 무거운 요청(로그인 · 최초 설정: 봉투 열기 + Argon2)을 같은 접속 주소에서 받는 수.
# 아이디별 실패 횟수와 따로 센다 — 아이디를 바꿔 가며 보내면 그쪽에는 걸리지 않는다. 한 사무실이 같은 주소로 나와도 닿지 않을 만큼 넉넉히
LOGIN_IP_REQUESTS = 60                          # 주소 하나의 로그인 요청 상한 (분당, 초당 1번) — 사무실 · VPN 처럼 여럿이 한 주소를 쓸 때의 받침 (보안 점검 2차 F12). 2026-12-10 요청자 지시로 300 → 60. 실측 근거 없음
LOGIN_ID_IP_REQUESTS = 10                       # 주소 + 아이디 하나의 로그인 요청 상한 (분당) — 한 계정을 맞혀 보는 속도는 이것이 정한다
LOGIN_FAIL_MIN_SECONDS = 0.3                  # 로그인 실패 응답을 이보다 일찍 주지 않는다 — 있는 아이디만 DB 쓰기를 더 해, 응답 시간으로 아이디가 있는지 알 수 있었다 (6차 F37)
LOGIN_FAIL_LOG_SECONDS = 60                     # 없는 아이디 · 잠긴 계정에 대한 로그인 실패 감사 기록은 같은 주소 · 까닭마다 이 시간에 한 줄 (보안 점검 2차 F18)
LOGIN_IP_WINDOW = timedelta(minutes=1)
PASSWORD_HASH_PARALLEL = 4                      # 동시에 도는 Argon2 수 — 하나가 메모리를 수십 MB 쓴다. 넘으면 줄을 선다
LOGIN_PARALLEL_MAX = 8                          # 동시에 처리하는 로그인 · 첫 설정 요청 수 — 넘으면 줄 세우지 않고 바로 503 (보안 점검 2차 F3).
                                                # 줄 선 로그인이 공용 작업 스레드(약 40개)를 채워 API 전체가 멈추지 않게 한다

SETUP_TOKEN_TTL = timedelta(minutes=5)
SETUP_TOKEN_LENGTH = 12
SETUP_TOKEN_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # 0/O · 1/I 제외
SETUP_TOKEN_MAX_FAILURES = 5

TITLE_MAX_LENGTH = 200
EXPORT_PAGES_MAX = 2000       # 전달용 내보내기 한 번에 담는 페이지 수 (감사 기록 크기 · 브라우저 메모리)
PROJECT_NAME_MAX_LENGTH = 100
PASSWORD_CHALLENGE_TTL_SECONDS = 60      # 비밀번호 봉투 challenge 유효 시간 — 받은 뒤 이 안에 보내야 한다 (FR-134)
PASSWORD_BREACH_TIMEOUT_SECONDS = 5.0  # 유출 비밀번호 확인(HIBP) 접속 · 응답 대기 상한 (pwned_check.py)
PASSWORD_CHALLENGE_USED_MAX = 100_000    # 쓴 challenge 를 만료까지 기억하는 최대 개수 — 용도(login · setup · signup · change · reauth)마다 (재전송 막기). 차면 그 용도만 503 — 오래된 것을 버리지 않는다 (보안 점검 F1, 2026-12-17)
ENVELOPE_USER_REQUESTS = 10              # 로그인한 사용자 한 명이 봉투(비밀번호 변경 · 본인 재확인)를 여는 횟수 상한 (분당) — 한 사람이 쓴 challenge 표를 채우지 못하게 (F1). 실측 근거 없음
ENVELOPE_USER_WINDOW = timedelta(minutes=1)
HEALTH_CACHE_SECONDS = 5               # 공개 상태 확인 결과를 재사용하는 시간 — 자주 불러도 DB · 동기화 서버 요청이 불지 않게 (FR-133)
REQUEST_GUARD_WINDOW_MS = 100          # 같은 사용자의 같은 쓰기 요청을 이 안에 다시 받으면 거른다 (NFR-14, 2026-11-19 요청자 지시)
REQUEST_GUARD_BODY_MAX = 1024 * 1024
DATA_JOB_KEEP = timedelta(hours=24)    # 내보낸 zip 을 서버에 두는 기간 (data/jobs/). 지나면 다시 내보내야 한다   # 이보다 큰 본문은 해시하지 않고 길이로 가른다 (파일 올리기)
BODY_MAX_BYTES = 2 * 1024 * 1024  # 본문 JSON 2MB (이미지는 파일로 따로 저장되므로 글자만)
BODY_MAX_DEPTH = 64               # 목록 · 인용을 겹쳐 쌓는 깊이 상한
PAGE_DEPTH_MAX = 50               # 페이지를 겹쳐 내리는 단계 수 (맨 위 = 1). 상한이 없으면 수만 단계로 쌓아 검색 · 트리가 깊이에 비례해 느려졌다 (6차 F10 · F11)
MAP_QUERY_MAX_CHARS = 200      # 지도 블록 검색어 글자 수
IMAGE_ROW_MAX = 12             # 이미지 나란히 블록 한 개에 넣는 이미지 수
IMAGE_CAPTION_MAX_CHARS = 300   # 이미지 아래 설명글 글자 수 (FR-143)
SOURCE_AUTHOR_MAX = 64  # 가져온 글의 원본 작성자 표시 글자 수 (D-67)
PAGE_WIDTH_MODES = ("narrow", "wide")  # 페이지 가로 폭 (FR-153). DB CHECK 와 같게 둔다
# 글자 서식 (FR-155). 정해진 값만 저장한다. 화면 짝: frontend/src/lib/textFormat.ts
TEXT_COLORS = ("#dc2626", "#ea580c", "#16a34a", "#2563eb", "#7c3aed", "#64748b")
HIGHLIGHT_COLORS = ("#fef08a", "#bbf7d0", "#bfdbfe", "#fbcfe8", "#fed7aa", "#e2e8f0")
FONT_SIZES = ("14px", "18px", "20px", "24px")
TEXT_ALIGNS = ("left", "center", "right")
IMAGE_ALIGNS = ("left", "center", "right")  # 이미지 정렬 (FR-154). 없으면 가운데
IMAGE_BORDER_COLORS = ("gray", "black", "blue", "red", "amber", "green")  # 이미지 테두리 색 (FR-152). 화면 짝: frontend/src/lib/imageBorder.ts
IMAGE_BORDER_WIDTHS = (1, 2, 4)  # 이미지 테두리 두께 px (FR-152)
CALLOUT_KINDS = ("info", "important", "warning", "danger", "tip")  # 메모 블록 종류 (FR-151). 화면 짝: frontend/src/lib/callout.ts
EXTERNAL_IMAGE_URL_MAX = 2048   # 외부 이미지 주소 길이 (FR-150)
COMMENT_MAX_CHARS = 2000        # 댓글 하나의 글자 수. 화면은 목록 응답의 max_chars 를 쓴다
COMMENT_USER_PER_MINUTE = 20    # 한 사람이 1분에 쓸 수 있는 댓글 수 — 수만 개를 쏟아부어 페이지마다 수 MB 응답을 만들 수 있었다 (6차 F40)
COMMENT_LIST_MAX = 1000         # 목록 응답에 넣는 댓글 수 (최근 것부터). 넘는 오래된 댓글은 보내지 않는다

# 링크 미리보기 (FR-144). 서버가 외부 주소에 접속해 OG 정보를 읽는다 — 시스템 설정으로 켜고 끈다 (기본 켜짐)
LINK_PREVIEW_TTL = timedelta(hours=24)          # 같은 주소를 다시 가져오기까지
LINK_PREVIEW_FAIL_TTL = timedelta(hours=1)      # 못 가져온 주소를 다시 시도하기까지
LINK_PREVIEW_TIMEOUT_SECONDS = 5                # 접속 · 읽기 한 번의 제한 시간
LINK_PREVIEW_MAX_HTML_BYTES = 512 * 1024        # HTML 은 앞부분만 읽는다 (OG 는 <head> 에 있다)
LINK_PREVIEW_MAX_IMAGE_BYTES = 2 * 1024 * 1024  # 대표 이미지 원본
LINK_PREVIEW_IMAGE_BOX = 600                    # 대표 이미지 축소본의 가로 · 세로 상한 (px)
LINK_PREVIEW_MAX_REDIRECTS = 3
COLLAB_STATE_MAX_BYTES = 16 * 1024 * 1024       # 공동 초안(Yjs 상태) 하나의 상한. 본문 상한(BODY_MAX_BYTES)에 편집 이력이 더해진 크기
COLLAB_RECHECK_MAX = 2000                       # 열린 편집 연결 다시 확인 — 한 번에 묻는 연결 수 (collab/server.mjs 와 함께 본다)
LINK_PREVIEW_MAX_PIXELS = 16_000_000            # 대표 이미지 가로×세로 상한 (풀면 약 64MB). 올리는 이미지(UPLOAD_MAX_PIXELS)보다 낮게
LINK_PREVIEW_USER_PARALLEL = 2                  # 한 사람이 동시에 가져오게 할 수 있는 수
LINK_PREVIEW_PARALLEL = 8                       # 서버 전체가 동시에 가져오는 수 (요청 처리 스레드를 다 쓰지 않게)
LINK_PREVIEW_USER_FETCHES = 30                  # 한 사람이 아래 시간 안에 새로 가져오게 할 수 있는 주소 수
LINK_PREVIEW_USER_WINDOW = timedelta(minutes=10)
MAP_GEOCODE_USER_CALLS = 60                     # 한 사람이 아래 시간 안에 지도 주소 찾기를 부를 수 있는 수 (구글 과금 · 남용 방지)
MAP_GEOCODE_USER_WINDOW = timedelta(minutes=10)

UPLOAD_MAX_BYTES = 10 * 1024 * 1024
IP_LOCATION_UPLOAD_MAX_BYTES = 1024 * 1024 * 1024  # IP 위치 CSV 업로드 (FR-159-3). 원본 .csv 가 약 700MB(2026-11 판). lib/nginx.conf.template 의 /api/ip-location/upload 와 함께 본다
SIGNUP_IP_REQUESTS = 5                      # 회원가입 요청 (FR-87) — 같은 접속 주소에서 아래 시간 동안 받는 요청 수
SIGNUP_IP_WINDOW = timedelta(hours=1)
SIGNUP_PENDING_MAX = 100                    # 처리를 기다리는 요청이 이만큼 쌓이면 더 받지 않는다 (대량 요청으로 목록을 채우지 못하게)
SIGNUP_PENDING_PER_SOURCE = 3               # 한 접속 주소가 동시에 가질 수 있는 처리 대기 요청 수 (보안 점검 F30)
SIGNUP_PENDING_EXPIRE = timedelta(days=14)  # 이만큼 처리되지 않은 요청은 자동으로 거절(만료)한다 — 대기열이 영영 차 있지 않게 (F30)
SIGNUP_DEPARTMENT_MAX = 50                  # 소속 글자 수
SIGNUP_REASON_MAX = 500                     # 요청 사유 글자 수 (필수, 2026-12-04)
SIGNUP_REJECT_REASON_MAX = 500              # 거절 사유 글자 수 (필수, 2026-12-04)
SIGNUP_EMAIL_MAX = 254                      # 이메일 주소 길이 (RFC 5321 의 경로 상한)
# 개인정보 유출 안내 게시 (2026-12-07) — breach_notice_api.py
BREACH_NOTICE_MIN_DAYS = 30                 # 게시해 둘 최소 날수 — 개인정보 보호법 시행령 제39조③ '인터넷 홈페이지에 30일 이상 게시'. 그 전에 끝내려면 따로 확인을 받는다
BREACH_NOTICE_TITLE_MAX = 100               # 제목 글자 수
BREACH_NOTICE_FIELD_MAX = 2000              # 칸 하나의 글자 수
BREACH_NOTICE_MAX = 100                     # 안내 수 (초안 · 게시 · 종료 모두)
# 인증 없이 받는 주소(GET /api/breach-notices) 보호 (2026-12-07 요청자 지시 — 1분 안에 3회 요청하면 그 IP 를 막는다)
BREACH_NOTICE_PUBLIC_REQUESTS = 3           # 로그인하지 않은 같은 접속 주소가 아래 시간 안에 이만큼 요청하면 (이 번째 요청부터) 막는다
BREACH_NOTICE_PUBLIC_WINDOW = timedelta(minutes=1)
BREACH_NOTICE_PUBLIC_BLOCK = timedelta(minutes=10)  # 막아 두는 시간. 지나면 다시 0 부터 센다
# 개인별 유출 항목 조회 (POST /api/breach-notices/{id}/lookup) — 요청 수 제한은 위 세 값을 같이 쓴다 (따로 센다)
BREACH_SUBJECT_KEY_MAX = 200                # 식별값 글자 수 (이메일 · 아이디 · 고객번호 등)
BREACH_SUBJECT_ITEMS_MAX = 500              # 한 사람의 유출 항목 글자 수
BREACH_SUBJECT_UPLOAD_MAX = 1000            # 한 번에 올리는 대상자 수
BREACH_SUBJECT_MAX = 20000                  # 안내 하나의 대상자 수
BREACH_LOOKUP_CODE_LENGTH = 12              # 조회 코드 글자 수 — 32글자 가운데서 고른다 (60비트). 화면에는 4글자씩 끊어 보인다
# IP 차단 (FR-165) — ip_block.py
GEO_ALLOWED_COUNTRIES = frozenset({"KR"})   # 해외 IP 차단이 켜져 있을 때 들어올 수 있는 나라 (IP 위치 데이터의 ISO 두 글자)
GEO_ALLOW_MAX = 200                         # 예외 허용 목록 줄 수 (차단 목록 · 해외 차단 모두의 예외)
IP_DENY_MAX = 500                           # 차단 목록 줄 수
IP_BLOCK_NOTE_MAX = 100                     # 예외 · 차단 설명 글자 수
IP_BLOCK_STATE_SECONDS = 10                 # 켜짐 · 목록을 다시 읽는 간격 (화면에서 바꾸면 바로, 비상 명령으로 바꾸면 이 안에 적용)
IP_BLOCK_LOOKUP_SECONDS = 600               # 같은 주소의 나라 판정을 다시 쓰는 시간
IP_BLOCK_LOG_SECONDS = 600                  # 막힌 접속을 같은 주소당 이 간격에 한 번만 감사 로그에 남긴다
IP_SEEN_DAYS = 30                           # 차단 목록에 고를 '접속 기록' — 최근 이 기간의 감사 로그 주소
IP_SEEN_LIMIT = 200                         # 접속 기록 목록 줄 수 (실패가 많은 순)
IP_PLACE_SEARCH_LIMIT = 200  # IP 위치 데이터 검색에서 지역 · 도시 묶음마다 돌려주는 줄 수 (FR-159-2). 넘으면 '더 있음' 을 알린다
IMPORT_MAX_BYTES = 512 * 1024 * 1024  # DB 가져오기 한 번에 올리는 폴더 전체 (JSONL + 이미지). scripts/board-ctl.sh IMPORT_BODY_MAX 와 함께 본다
IMPORT_ROWS_MAX = 300_000  # 가져오기 한 번에 읽는 JSONL 줄(페이지 · 버전 · 댓글 · 타임라인 등) 수의 합 — 짧은 줄 수백만 개로 메모리를 채우지 못하게 (보안 점검 2차 F23)
UPLOAD_MAX_PIXELS = 50_000_000    # 가로×세로. 파일은 작아도 화면이 풀 때 픽셀당 4바이트를 쓴다 (5천만 → 약 200MB)
UPLOAD_FORMATS = {"PNG": ("image/png", "png"), "JPEG": ("image/jpeg", "jpg"),
                  "GIF": ("image/gif", "gif"), "WEBP": ("image/webp", "webp")}
# 첨부 파일 (2026-12-17 요청자 지시 — 이미지가 아닌 파일도 페이지에 올린다). 실행 파일만 막는다 — 확장자와 내용 둘 다 본다
# (app/attachments.py). 저장 이름은 언제나 .bin, 형식은 application/octet-stream — 내려받기(파일 관리 FR-167)로만 준다
ATTACHMENT_EXT = "bin"
ATTACHMENT_MIME = "application/octet-stream"
ATTACHMENT_BLOCKED_EXTS = frozenset({
    # Windows 실행 · 설치 · 라이브러리 · 바로가기
    "exe", "com", "scr", "pif", "cpl", "msi", "msp", "mst", "msix", "msixbundle", "appx", "appxbundle", "dll", "sys", "drv",
    "ocx", "lnk", "reg", "inf", "scf", "msc", "gadget", "application",
    # Windows 스크립트 (두 번 누르면 실행된다)
    "bat", "cmd", "ps1", "psm1", "psd1", "vbs", "vbe", "js", "jse", "wsf", "wsh", "hta",
    # macOS · Linux 실행 · 설치
    "app", "command", "pkg", "dmg", "sh", "bash", "zsh", "csh", "ksh", "run", "deb", "rpm", "so", "dylib", "elf",
    # Java · Android
    "jar", "class", "dex", "apk",
    # 열면 실행 파일이 붙는 디스크 이미지
    "iso", "img", "vhd", "vhdx",
})
TRASH_RETENTION = timedelta(days=30)        # 휴지통 · 삭제한 파일 보관 기간의 기본값. 시스템 설정 trash_retention_days 로 바꾼다 (FR-168)
TRASH_RETENTION_MIN_DAYS = 7                 # 시스템 설정에서 고를 수 있는 범위 (2026-11-30 요청자 지시)
TRASH_RETENTION_MAX_DAYS = 365
FILE_REASON_MIN = 2                          # 파일 다운로드 · 삭제 사유 글자 수 (FR-167)
FILE_REASON_MAX = 200
FILE_DOWNLOAD_TICKET_TTL = timedelta(minutes=10)  # 사유를 받은 뒤 조각 다운로드를 받는 시간
FILE_DOWNLOAD_CHUNK_BYTES = 1024 * 1024      # 화면이 한 번에 받는 조각 크기 (Range 요청)
EXPORT_DOWNLOAD_CHUNK_BYTES = 4 * 1024 * 1024  # 데이터 내보내기 zip 조각 크기 — 수백 MB 라 파일보다 크게 (요청 수를 줄인다)
FILE_LIST_LIMIT = 50                         # 파일 관리 목록 한 번에 보이는 줄 수
DASHBOARD_DAILY_DAYS = 30                    # 대시보드 일자별 차트 · 시간대별로 고를 수 있는 날 수 (오늘 포함)
DASHBOARD_MAU_DAYS = 30                      # MAU = 그날을 포함한 최근 이 날 수에 활동한 사람 수
DISK_FREE_WARN_BYTES = 5 * 1024 ** 3         # 데이터 폴더 디스크의 남은 공간이 이보다 적으면 대시보드에 경고 (감사 로그는 지울 수 없어 계속 는다, 보안 점검 F18)
UPLOAD_DISK_RESERVE_BYTES = 2 * 1024 ** 3     # 업로드 뒤 데이터 디스크에 이만큼은 남아야 받는다 — 업로드가 디스크를 채워 DB 쓰기가 멈추지 않게 (보안 점검 2차 F6)
UPLOAD_QUOTA_DEFAULT_GB = 2                   # 한 사람이 올린 파일(이미지 · 타임라인 첨부) 합계 상한 기본값 — 시스템 설정 upload_quota_gb (upload_quota.py)
UPLOAD_QUOTA_RANGE_GB = (1, 100)              # 시스템 설정 upload_quota_gb 의 범위

# 관리자가 만든 · 초기화한 계정의 임시 비밀번호 (FR-64). 고정값을 쓰지 않는다 —
# 모두가 아는 값이면 아이디를 아는 다른 사람이 본인보다 먼저 로그인해 계정을 가져갈 수 있다.
TEMP_PASSWORD_LENGTH = 16              # 난수로 만든다 (passwords.generate_temp_password)
# 비밀번호 변경 주기 안내 (2026-12-02 요청자 지시). 근거는 회사 내부 지침(3개월) — NIST SP 800-63B Rev.4 §3.1.1.2 는
# 주기적 변경 요구를 금지한다("SHALL NOT require ... periodically"). 그래서 막지 않고 안내만 한다 — 로그인 뒤 팝업, '다음에 변경하기' 는 그 로그인 동안만
PASSWORD_CHANGE_REMIND_AFTER = timedelta(days=90)  # 기본값. 시스템 설정 password_remind_days 로 바꾼다 (account_policy.py)
PASSWORD_REMIND_RANGE = (30, 365)
INACTIVE_RANGE = (7, 365)        # 장기 미사용 표시 — 시스템 설정 inactive_days 의 범위
DORMANT_LOCK_RANGE = (30, 365)   # 장기 미사용 자동 잠금 — 시스템 설정 dormant_lock_days 의 범위
TEMP_PASSWORD_TTL = timedelta(hours=24)  # 발급부터 이 시간이 지나면 로그인을 거절한다. 다시 발급해야 한다

SEARCH_INDEX_MIN_CHARS = 3   # FTS5 trigram 이 색인으로 찾는 최소 글자 수 (docs/design/01 §3-10)
SEARCH_QUERY_MAX_CHARS = 100
SEARCH_LIMIT = 50
SEARCH_SHORT_PARALLEL = 2    # 색인을 못 쓰는 짧은 검색(1~2글자)을 동시에 몇 개까지 — 넘으면 바로 503 (보안 점검 2차 F5)
SEARCH_SHORT_SECONDS = 3     # 짧은 검색 한 번이 쓸 수 있는 시간(초) — 넘으면 멈추고 503
RECENT_WORK_LIMIT = 9  # 첫 화면 "최근 작업" 에 보이는 페이지 수 (FR-136)
PROJECT_LABEL_MAX_LENGTH = 20  # 스페이스 레이블 하나의 글자 수 (FR-139)
PROJECT_LABEL_MAX_COUNT = 5  # 스페이스 하나에 붙이는 레이블 수 (FR-139)
PROJECT_LABEL_INPUT_MAX = PROJECT_LABEL_MAX_COUNT * 2  # 레이블 저장 요청 한 번에 받는 목록 길이 (중복 포함). 넘으면 판정 없이 거절 (보안 점검 F7)
STARRED_PAGES_LIMIT = 200  # 왼쪽 메뉴 "즐겨찾기" 에 보이는 페이지 수, 최근 별표 순 (FR-156)
DEVICE_HISTORY_LIMIT = 20  # 디바이스 관리에 보이는 최근 로그인 기록 수 (FR-159)
RECENT_UPDATES_LIMIT = 12  # 첫 화면 "최신 업데이트 살펴보기" · 스페이스 대시보드 "최근 업데이트" 에 보이는 페이지 수 (FR-137 · FR-173)

JOB_INTERVAL = timedelta(hours=1)          # 휴지통 비우기 · 세션 정리 주기 (docs/design/03 §5)
ORPHAN_FILE_MIN_AGE = timedelta(days=1)    # 이보다 오래된 고아 업로드 파일만 지운다
# DB 백업 (D-20). 시스템 설정에서 바꾼다 — backup_policy.py (2026-12-04 요청자 지시: 1시간 · 30일 → 1일 · 15일.
# 1시간마다 통째로 복사하고 30일 두면 백업 하나 1.4GB 기준 약 1TB 라 디스크(460GB)를 넘었다)
BACKUP_INTERVAL_DEFAULT_HOURS = 24
BACKUP_INTERVAL_CHOICES_HOURS = (1, 6, 12, 24, 48, 168)  # 화면의 고르기 칸 — 1시간 · 6시간 · 12시간 · 1일 · 2일 · 7일
BACKUP_RETENTION_DEFAULT_DAYS = 15
BACKUP_RETENTION_MIN_DAYS = 1
BACKUP_RETENTION_MAX_DAYS = 365

# 스페이스 타임라인 (WBS, 2026-12-02)
TIMELINE_BODY_MAX_CHARS = 2000   # 일정 내용 글자 수
TIMELINE_ITEMS_MAX = 500         # 타임라인 하나의 일정 수 (한 화면에 그리는 줄 수)
TIMELINES_PER_SPACE = 100        # 스페이스 하나의 타임라인 수 (왼쪽 메뉴에 늘어서는 줄 수)
TIMELINE_NAME_MAX_LENGTH = 100   # 타임라인 이름 글자 수
TIMELINE_DEPTH_MAX = 5           # 타임라인을 겹쳐 내리는 단계 수 (맨 위 = 1) — 왼쪽 메뉴 폭 안에 이름이 보이게
TIMELINE_UPCOMING_DAYS = 7       # 왼쪽 메뉴에 '곧 시작' 수를 띄우는 기간 — 오늘(한국 날짜)부터 N일 뒤까지 시작하는 일정 (끝남 제외)
TIMELINE_FILES_PER_ITEM = 20    # 일정 하나에 붙이는 문서 수. 한 파일 크기는 UPLOAD_MAX_BYTES
TIMELINE_SPAN_MAX_DAYS = 3660    # 일정 하나의 길이 (약 10년) — 잘못 친 연도로 차트가 늘어나지 않게
