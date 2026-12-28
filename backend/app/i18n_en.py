"""서버 메시지 영어 번역 — 열쇠는 한국어 원문 그대로 (i18n.py). {이름} 자리는 원문과 같게 둔다."""

EN: dict[str, str] = {
    # errors.py
    "입력값이 올바르지 않습니다.": "The input is not valid.",

    # breach_notice_api.py ("제목은 1~{max}자여야 합니다." 는 아래에 이미 있다)
    "칸 하나에는 {max}자까지 적을 수 있습니다.": "Each field can hold up to {max} characters.",
    "게시하려면 필수 칸을 모두 채워야 합니다.": "Fill in every required field before publishing.",
    "유출 안내를 찾을 수 없습니다.": "The breach notice was not found.",
    "대상자는 한 번에 1~{max}명까지 올릴 수 있습니다.": "You can upload 1-{max} people at a time.",
    "{line}번째 줄: 식별값은 1~{key_max}자, 유출 항목은 1~{items_max}자여야 합니다.":
        "Line {line}: the identifier must be 1-{key_max} characters and the breached items 1-{items_max} characters.",
    "{line}번째 줄: 같은 식별값이 위에 또 있습니다.": "Line {line}: the same identifier appears above.",
    "{line}번째 줄: 이미 올린 대상자입니다.": "Line {line}: this person has already been uploaded.",
    "안내 하나의 대상자는 {max}명까지 둘 수 있습니다.": "A notice can hold up to {max} people.",
    "요청이 너무 많아 이 주소의 조회를 막았습니다. {minutes}분 뒤 다시 시도하세요.":
        "Too many requests — this address has been blocked from viewing. Try again in {minutes} min.",
    "유출 안내는 {max}개까지 둘 수 있습니다. 쓰지 않는 초안을 지우세요.": "You can keep up to {max} breach notices. Delete drafts you no longer need.",
    "게시를 끝낸 안내는 고칠 수 없습니다. 새 안내를 쓰세요.": "A notice whose posting has ended cannot be edited. Write a new one.",
    "초안만 게시할 수 있습니다.": "Only drafts can be published.",
    "게시 중인 안내만 끝낼 수 있습니다.": "Only a published notice can be ended.",
    "게시한 지 {days}일입니다. {min}일이 되기 전에 끝내려면 한 번 더 확인해야 합니다.":
        "This notice has been posted for {days} days. Ending it before {min} days requires one more confirmation.",
    "초안만 지울 수 있습니다. 게시한 안내는 기록으로 남습니다.": "Only drafts can be deleted. Published notices are kept as a record.",

    # auth_api.py
    "지원하지 않는 언어입니다.": "This language is not supported.",
    "아이디는 영소문자 · 숫자 · . _ - 로 3~32자이며 영소문자나 숫자로 시작해야 합니다.":
        "The login ID must be 3-32 characters of lowercase letters, digits, '.', '_' or '-', and must start with a lowercase letter or digit.",
    "쓸 수 없는 아이디입니다 (admin · root · system 등 예약어와 그 변형).":
        "This login ID cannot be used (reserved words such as admin, root or system, and their variants).",
    "이름은 1~{max}자여야 합니다.": "The name must be 1-{max} characters.",
    "확인하는 사이 계정 상태가 바뀌어 비밀번호를 바꾸지 않았습니다. 다시 로그인하세요.":
        "Your account changed while we were checking, so the password was not changed. Sign in again.",
    "비밀번호가 규칙에 맞지 않습니다.": "The password does not meet the password rules.",
    "유출된 적 있는 비밀번호라 쓸 수 없습니다. 다른 비밀번호를 고르세요.": "This password has appeared in a data breach. Choose a different one.",
    "유출된 비밀번호인지 확인하지 못했습니다. 잠시 뒤 다시 시도하세요. 계속되면 관리자에게 알려 주세요.": "Couldn't check whether this password has been breached. Try again shortly, and tell an administrator if it keeps happening.",
    "이미 설정이 끝났습니다.": "Setup has already been completed.",
    "유효한 설정 토큰이 없습니다. 새 토큰을 발급하세요.": "There is no valid setup token. Issue a new token.",
    "설정 토큰이 맞지 않습니다.": "The setup token is incorrect.",
    "짧은 검색어 검색이 몰려 있습니다. 잠시 후 다시 시도하거나 세 글자 이상으로 검색하세요.":
        "Too many short searches are running. Try again shortly, or search with three or more characters.",
    "검색어가 짧아 시간이 너무 오래 걸립니다. 세 글자 이상으로 검색하세요.":
        "This short search is taking too long. Search with three or more characters.",
    "서버 저장 공간이 부족해 파일을 올릴 수 없습니다. 관리자에게 문의하세요.":
        "The server is low on storage, so files cannot be uploaded. Contact an administrator.",
    "올린 파일이 한 사람당 한도({limit}GB)를 넘습니다. 쓰지 않는 파일을 지우거나 관리자에게 문의하세요.":
        "Your uploaded files exceed the per-person limit ({limit} GB). Delete files you no longer need or contact an administrator.",
    "다른 사람이 쓴 댓글 · 올린 파일 · 고친 내용이 있어 개인 스페이스로 옮길 수 없습니다.":
        "It cannot be moved to a personal space because it has comments, files or edits by other people.",
    "가져오기 파일의 줄이 너무 많습니다 ({max}줄까지).": "The import files have too many lines (up to {max}).",
    "로그인 요청이 몰려 있습니다. 잠시 후 다시 시도하세요.": "Too many sign-in requests right now. Try again in a moment.",
    "아이디 또는 비밀번호가 틀렸습니다. 맞게 입력해도 계속 안 되면 관리자에게 문의하세요.":
        "The login ID or password is incorrect. If it keeps failing with the right password, contact an administrator.",
    "임시 비밀번호가 만료되었습니다. 관리자에게 다시 발급받으세요.":
        "The temporary password has expired. Ask an administrator to issue a new one.",
    "계정이 잠겼거나 로그인이 제한되었습니다. 다시 시도해도 안 되면 관리자에게 잠금 해제를 요청하세요.":
        "The account is locked or sign-in is restricted. If it still fails after trying again, ask an administrator to unlock it.",
    "현재 비밀번호가 틀렸습니다.": "The current password is incorrect.",
    "새 비밀번호가 현재 비밀번호와 같습니다.": "The new password is the same as the current password.",

    # sessions.py
    "로그인이 필요합니다.": "You need to sign in.",
    "비밀번호를 먼저 변경해야 합니다.": "You must change your password first.",
    "관리자만 쓸 수 있습니다.": "Only administrators can use this.",
    "다른 기기에서 같은 아이디로 로그인해 이 기기는 로그아웃되었습니다.":
        "You were signed out on this device because the same login ID signed in on another device.",
    "오래 사용하지 않아 로그아웃되었습니다.": "You were signed out because of inactivity.",
    "로그인 유지 시간이 지나 로그아웃되었습니다.": "You were signed out because the maximum session time has passed.",

    # password_transport.py
    "비밀번호를 읽을 수 없습니다. 화면을 새로 고친 뒤 다시 시도하세요.":
        "The password could not be read. Refresh the page and try again.",
    "보안 키가 바뀌었습니다. 다시 시도하세요.": "The security key has changed. Try again.",

    # origin_guard.py · collab.py
    "허용되지 않은 출처의 요청입니다.": "Requests from this origin are not allowed.",

    # request_guard.py
    "같은 요청이 방금 들어와 한 번만 처리했습니다.": "The same request was just received, so it was processed only once.",

    # collab.py
    "허용되지 않은 요청입니다.": "This request is not allowed.",
    "이 페이지를 편집할 권한이 없습니다.": "You do not have permission to edit this page.",
    "초안이 버려졌거나 되돌려졌습니다.": "The draft was discarded or reverted.",

    # access_api.py
    "복사본 제목을 정하지 못했습니다.": "Could not choose a title for the copy.",
    "복제는 primary-owner 만 할 수 있습니다.": "Only the primary-owner can duplicate.",
    "편집 권한은 등록자만 줄 수 있습니다.": "Only the author can grant edit permission.",
    "사용자를 찾을 수 없습니다.": "User not found.",
    "등록자는 이미 편집할 수 있습니다.": "The author can already edit.",
    "편집 권한은 등록자만 뺄 수 있습니다.": "Only the author can remove edit permission.",
    "개인 스페이스의 페이지는 복제할 수 없습니다.": "Pages in a personal space cannot be duplicated.",

    # audit_api.py
    "outcome 은 success 또는 failure 입니다.": "outcome must be success or failure.",
    "{name} 형식이 올바르지 않습니다.": "{name} is not in a valid format.",

    # branding_api.py — 앞의 {label} 에 들어가는 말까지 (로고가 → The logo)
    "{label} 설정되지 않았습니다.": "{label} is not configured.",
    "{label} 파일을 읽을 수 없습니다.": "{label} file cannot be read.",
    "로고가": "The logo",
    "파비콘이": "The favicon",
    "글꼴이": "The font",

    # comments_api.py
    "댓글은 1~{max}자여야 합니다.": "A comment must be 1-{max} characters.",
    "댓글에 쓸 수 없는 문자가 있습니다.": "The comment contains characters that are not allowed.",
    "댓글을 너무 빨리 쓰고 있습니다. 잠시 뒤 다시 시도하세요.": "You are posting comments too quickly. Try again in a moment.",
    "댓글을 찾을 수 없습니다.": "Comment not found.",
    "답글을 달 댓글을 찾을 수 없습니다.": "The comment to reply to was not found.",
    "답글에는 다시 답글을 달 수 없습니다.": "You cannot reply to a reply.",
    "이 페이지에는 댓글을 쓸 수 없습니다.": "Comments cannot be written on this page.",
    "내가 쓴 댓글만 고칠 수 있습니다.": "You can only edit your own comments.",
    "이 댓글을 지울 권한이 없습니다.": "You do not have permission to delete this comment.",

    # content.py — 'text' · 'marks' · 'content' 같은 기술 낱말은 그대로 나간다
    "본문 형식이 올바르지 않습니다: {detail}": "The body format is not valid: {detail}",
    "{kind} 속성": "{kind} attributes",
    "{kind}.{req} 값이 허용되지 않습니다": "the value of {kind}.{req} is not allowed",
    "너무 깊습니다": "nested too deeply",
    "노드": "node",
    "허용되지 않은 요소 {kind}": "element not allowed {kind}",
    "허용되지 않은 서식 {mark}": "formatting not allowed {mark}",
    "imageRow 에는 이미지 1~{max}장만 넣을 수 있습니다": "an imageRow can only hold 1-{max} images",
    "callout 안에 넣을 수 없는 요소가 있습니다": "the callout contains an element that is not allowed inside it",
    "최상위는 doc 이어야 합니다": "the top level must be doc",
    "본문이 너무 큽니다.": "The body is too large.",

    # data_jobs.py — 작업 단계 · 실패 사유 (schema_037)
    "끝": "Done",
    "실패": "Failed",
    "내보낼 스페이스를 고르세요.": "Choose the spaces to export.",
    "파일 경로가 올바르지 않습니다: {name}": "The file path is not valid: {name}",
    "가져올 폴더가 너무 큽니다.": "The folder to import is too large.",
    "작업을 찾을 수 없습니다.": "Job not found.",
    "내려받을 파일이 없습니다 (보관 기간이 지났을 수 있습니다). 다시 내보내세요.":
        "There is no file to download (the retention period may have passed). Export again.",
    "다른 내보내기 · 가져오기가 진행 중입니다. 끝난 뒤 다시 하세요.":
        "Another export or import is in progress. Try again after it finishes.",
    "스페이스를 찾을 수 없습니다.": "Space not found.",
    "작업 중인 스페이스가 있습니다. 끝난 뒤 다시 하세요.": "One of the spaces is busy with a job. Try again after it finishes.",
    "폴더마다 넣을 곳을 정해야 합니다.": "You must choose a destination for every folder.",
    "요청 길이(Content-Length)가 필요합니다.": "The request length (Content-Length) is required.",
    "내부 오류 ({error})": "Internal error ({error})",
    "plan 이 올바르지 않습니다.": "The plan is not valid.",
    "폴더와 zip 중 하나만 올리세요.": "Upload either a folder or a zip, not both.",
    "올린 파일이 없습니다.": "No file was uploaded.",
    "서버가 다시 시작되어 중단되었습니다. 다시 하세요.": "Stopped because the server restarted. Try again.",
    "내보내지 못했습니다: {error}": "Export failed: {error}",
    "추가할 스페이스가 없거나 다른 작업으로 잠겨 있습니다.":
        "The space to add to does not exist or is locked by another job.",
    "올리지 못했습니다.": "Upload failed.",
    "스페이스": "Space",

    # images_api.py
    "PNG · JPEG · GIF · WebP 이미지만 올릴 수 있습니다.": "Only PNG, JPEG, GIF and WebP images can be uploaded.",
    "이미지 해상도가 너무 큽니다.": "The image resolution is too large.",
    "이 페이지에 파일을 올릴 권한이 없습니다.": "You do not have permission to upload files to this page.",
    "실행 파일은 올릴 수 없습니다.": "Executable files cannot be uploaded.",
    "압축 파일 안의 항목이 너무 많습니다.": "The archive has too many entries.",
    "파일이 너무 큽니다.": "The file is too large.",
    "이미지를 찾을 수 없습니다.": "Image not found.",

    # ip_block.py — 막힌 접속에 돌려주는 말
    "접속이 막힌 주소입니다. 관리자에게 문의하세요.": "Access from this address is blocked. Contact an administrator.",
    "접속이 막힌 지역입니다. 관리자에게 문의하세요.": "Access from this region is blocked. Contact an administrator.",
    "해외에서는 접속할 수 없습니다.": "Access from outside the country is not allowed.",
    "위치를 확인할 수 없는 주소에서는 접속할 수 없습니다.": "Access is not allowed from an address whose location cannot be determined.",
    "접속할 수 없는 주소입니다.": "Access from this address is not allowed.",

    # ip_block.py · ip_geo.py — 위치 이름 (ip_block_api.py 의 자기 차단 경고에 들어간다)
    "주소를 읽을 수 없음": "Address could not be read",
    "이 PC": "This PC",
    "예외 허용 목록의 주소": "Address on the exception allow list",
    "차단 목록의 주소": "Address on the block list",
    "차단 목록에 없음": "Not on the block list",
    "사내망 (사설 주소)": "Internal network (private address)",
    "주소 없음": "No address",
    "위치 미확인 — 위치 데이터 없음": "Location unknown (no location data)",

    # ip_block_api.py
    "지금 접속한 주소({ip} · {label})가 막히게 됩니다. 차단 목록을 고치거나 이 주소를 예외 허용 목록에 먼저 넣으세요.":
        "Your current address ({ip} · {label}) would be blocked. Fix the block list or add this address to the exception allow list first.",
    "위치 미확인": "Location unknown",
    "설명은 {max}자 이하여야 합니다.": "The description must be {max} characters or fewer.",
    "차단 목록": "The block list",
    "예외 허용 목록": "The exception allow list",
    "{name}은 {max}개까지 둘 수 있습니다.": "{name} can hold up to {max} entries.",
    "주소 형식이 맞지 않습니다. 예) 203.0.113.7 · 203.0.113.0/24 · 2001:db8::/32":
        "The address format is not valid. e.g. 203.0.113.7 · 203.0.113.0/24 · 2001:db8::/32",
    "항목을 찾을 수 없습니다.": "Entry not found.",
    "이 PC 주소(127.0.0.0/8 · ::1)는 막을 수 없습니다 — 위키 서버끼리 쓰는 주소입니다.":
        "This PC's addresses (127.0.0.0/8 · ::1) cannot be blocked because the wiki servers use them to talk to each other.",
    "이미 있는 범위입니다: {net}": "This range already exists: {net}",
    "주소 또는 나라를 고르세요.": "Choose an address or a country.",
    "도시를 고를 때는 지역도 함께 고르세요.": "When choosing a city, choose its region as well.",
    "이미 있는 장소입니다.": "This place already exists.",

    # ip_location_api.py
    "방식은 replace(초기화 후 새로 넣기) · merge(합치기) 중 하나입니다.":
        "The mode must be replace (clear and load anew) or merge (combine).",
    ".csv 또는 .csv.gz 파일을 올리세요.": "Upload a .csv or .csv.gz file.",
    "빈 파일입니다.": "The file is empty.",

    # ip_location_load.py
    "{line}번째 줄의 {what} 값이 올바르지 않습니다.": "The {what} value on line {line} is not valid.",
    "주/도": "region",
    "도시": "city",
    "{line}번째 줄의 칸 수가 모자랍니다 (DB-IP City Lite CSV 가 맞는지 확인하세요).":
        "Line {line} has too few columns (check that it is a DB-IP City Lite CSV).",
    "{line}번째 줄의 IP 주소를 읽을 수 없습니다.": "The IP address on line {line} cannot be read.",
    "{line}번째 줄의 구간이 올바르지 않습니다.": "The range on line {line} is not valid.",
    "{line}번째 줄의 나라 코드가 올바르지 않습니다.": "The country code on line {line} is not valid.",
    "파일을 읽을 수 없습니다 ({error}). .csv 또는 .csv.gz 원본인지 확인하세요.":
        "The file cannot be read ({error}). Check that it is an original .csv or .csv.gz file.",
    "구간이 하나도 없습니다. 파일이 비었거나 다른 형식입니다.": "There are no ranges. The file is empty or in a different format.",
    "같은 시작 주소의 구간이 두 번 나옵니다 (구간이 겹칩니다).": "Two ranges have the same start address (the ranges overlap).",
    "구간이 겹칩니다: {start} 에서 시작하는 구간이 앞 구간 안에 있습니다.":
        "Ranges overlap: the range starting at {start} lies inside the previous range.",
    "파일 읽는 중": "Reading file",
    "합치는 중": "Merging",
    "바꾸는 중": "Replacing",

    # locks.py
    "이 스페이스는 {kind}이라 잠시 쓸 수 없습니다. 작업이 끝나면 다시 열립니다.":
        "This space is temporarily unavailable because {kind}. It will reopen when the job finishes.",
    "내보내는 중": "it is being exported",
    "가져오는 중": "it is being imported",
    "작업 중": "a job is running",

    # map_geocode.py
    "구글 지도 서버에 접속하지 못했습니다 ({error}).": "Could not connect to the Google Maps server ({error}).",
    "구글 지도 응답이 너무 큽니다.": "The Google Maps response is too large.",
    "구글 지도 응답을 읽지 못했습니다 (HTTP {status}).": "Could not read the Google Maps response (HTTP {status}).",
    "구글 지도가 거절했습니다 ({status}). 시스템 설정의 키와 Geocoding API 사용 설정을 확인하세요.":
        "Google Maps refused the request ({status}). Check the key in the system settings and whether the Geocoding API is enabled.",

    # pages_api.py
    "제목은 1~{max}자여야 합니다.": "The title must be 1-{max} characters.",
    "이 스페이스에 '{title}' 제목의 페이지가 이미 있습니다.": "A page titled '{title}' already exists in this space.",
    "페이지를 찾을 수 없습니다.": "Page not found.",
    "외부 이미지가 꺼져 있어 새로 넣을 수 없습니다. 관리자에게 문의하세요.":
        "External images are turned off, so new ones cannot be added. Contact an administrator.",
    "사내 주소를 가리키는 외부 이미지는 넣을 수 없습니다.": "External images that point to an internal address cannot be added.",
    "페이지 폭은 좁게 또는 넓게만 고를 수 있습니다.": "The page width can only be narrow or wide.",
    "버전을 찾을 수 없습니다.": "Version not found.",
    "내보내기 형식이 올바르지 않습니다.": "The export format is not valid.",
    "페이지는 1~{max}개를 내보낼 수 있습니다.": "You can export 1-{max} pages.",
    "다른 사람의 개인 스페이스에는 페이지를 만들 수 없습니다.": "You cannot create pages in another person's personal space.",
    "본문에 쓸 수 없는 이미지가 있습니다. 이미지를 다시 올려 주세요.":
        "The body contains an image that cannot be used. Upload the image again.",
    "다른 곳에서 먼저 저장되었습니다.": "It was saved elsewhere first.",
    "다른 사람의 개인 스페이스 페이지에는 별표를 붙일 수 없습니다.": "You cannot star pages in another person's personal space.",
    "이 페이지를 옮길 권한이 없습니다.": "You do not have permission to move this page.",
    "이 페이지를 되돌릴 권한이 없습니다.": "You do not have permission to revert this page.",
    "최상위 페이지는 스페이스를 정해야 합니다.": "A top-level page needs a space.",
    "자기 자신이나 하위 페이지 아래로는 옮길 수 없습니다.": "A page cannot be moved under itself or one of its subpages.",
    "다른 사람의 개인 스페이스로는 옮길 수 없습니다.": "You cannot move pages into another person's personal space.",
    "다른 사람이 쓴 페이지가 섞여 있어 개인 스페이스로 옮길 수 없습니다.":
        "These pages cannot be moved to a personal space because some were written by other people.",
    "옮겨 갈 스페이스에 같은 제목의 페이지가 있어 옮길 수 없습니다: {titles}":
        "Cannot move because the destination space already has pages with the same titles: {titles}",

    # privacy.py
    "개인 스페이스에는 편집 권한을 줄 수 없습니다.": "Edit permission cannot be granted in a personal space.",

    # project_avatar.py
    "고를 수 없는 색입니다.": "This color cannot be chosen.",
    "고를 수 없는 아이콘입니다.": "This icon cannot be chosen.",

    # project_labels.py
    "레이블은 띄어쓰기 없이 1~{max}자입니다: '{label}'": "A label must be 1-{max} characters without spaces: '{label}'",
    "레이블은 {max}개까지 붙일 수 있습니다.": "You can add up to {max} labels.",

    # projects_api.py
    "스페이스 이름은 1~{max}자여야 합니다.": "The space name must be 1-{max} characters.",
    "'{name}' 스페이스가 이미 있습니다.": "A space named '{name}' already exists.",
    "이 스페이스를 관리할 권한이 없습니다.": "You do not have permission to manage this space.",
    "개인 스페이스는 한 사람에 하나입니다.": "Each person can have only one personal space.",
    "입력한 이름이 스페이스 이름과 다릅니다.": "The name you entered does not match the space name.",
    "페이지가 남아 있어 지울 수 없습니다 (페이지 {live}). 페이지를 다른 스페이스로 옮기거나 지운 뒤 다시 하세요.":
        "The space cannot be deleted because pages remain (pages: {live}). Move the pages to another space or delete them, then try again.",

    # project_io.py — 가져오기를 거부한 이유 (data_jobs 의 실패 사유로 나간다)
    "푼 크기가 가져오기 상한을 넘습니다.": "The extracted size exceeds the import limit.",
    "한 줄이 너무 깁니다 (내보낸 파일이 맞는지 확인하세요).": "A line is too long (check that this is an exported file).",
    "한 줄이 너무 깁니다 (DB-IP City Lite CSV 가 맞는지 확인하세요).": "A line is too long (check that this is the DB-IP City Lite CSV).",
    "압축을 푼 크기가 너무 큽니다.": "The decompressed size is too large.",
    "초안이 너무 큽니다.": "The draft is too large.",
    "zip 파일을 열 수 없습니다.": "The zip file cannot be opened.",
    "zip 안의 파일이 너무 많습니다.": "The zip contains too many files.",
    "zip 안의 {name} 을(를) 풀 수 없습니다 (깨졌거나 암호가 걸렸습니다).":
        "{name} in the zip cannot be extracted (it is corrupted or password-protected).",
    "manifest.json 이 없습니다. 스페이스 내보내기로 만든 폴더나 zip 을 고르세요.":
        "manifest.json is missing. Choose a folder or zip created by a space export.",
    "스페이스 폴더 밖의 파일이 있습니다: {name}": "There is a file outside the space folder: {name}",
    "{path} 이 UTF-8 이 아닙니다.": "{path} is not UTF-8.",
    "{path} {line}번째 줄을 읽을 수 없습니다.": "Line {line} of {path} cannot be read.",
    "{path} {line}번째 줄 형식이 맞지 않습니다.": "Line {line} of {path} is not in the expected format.",
    "{what} 값이 올바르지 않습니다.": "The {what} value is not valid.",
    "페이지 id": "page id",
    "버전의 page_id": "version page_id",
    "이미지의 page_id": "image page_id",
    "댓글 id": "comment id",
    "댓글의 page_id": "comment page_id",
    "댓글의 parent_id": "comment parent_id",
    "manifest.json 이 너무 큽니다.": "manifest.json is too large.",
    "manifest.json 을 읽을 수 없습니다.": "manifest.json cannot be read.",
    "이 위키의 스페이스 내보내기 형식이 아닙니다.": "This is not a space export from this wiki.",
    "manifest.json 에 파일 목록이 없습니다.": "manifest.json has no file list.",
    "파일이 manifest 와 다릅니다. 빠짐: {missing} · 모름: {unknown}":
        "The files do not match the manifest. Missing: {missing} · Unknown: {unknown}",
    "빠진 파일이 있습니다: {name}": "A file is missing: {name}",
    "내용이 깨진 파일이 있습니다: {name}": "A file has corrupted content: {name}",
    "페이지 id {pid} 가 두 번 나옵니다.": "Page id {pid} appears twice.",
    "페이지가 없습니다.": "There are no pages.",
    "페이지 {pid} 의 상위 페이지가 파일에 없습니다.": "The parent of page {pid} is not in the files.",
    "페이지의 상하 관계가 고리로 이어져 있습니다.": "The page hierarchy contains a loop.",
    "버전이 없는 페이지 {pid} 를 가리킵니다.": "It points to page {pid}, which has no versions.",
    "페이지 {pid} 의 버전 {no} 가 두 번 나옵니다.": "Version {no} of page {pid} appears twice.",
    "페이지 {pid} 버전 {no}: {detail}": "Page {pid} version {no}: {detail}",
    "[{space}] 검사하는 중": "[{space}] Checking",
    "페이지 {pid} 의 현재 버전이 파일에 없습니다.": "The current version of page {pid} is not in the files.",
    "페이지 {pid} 버전 {no} 의 되돌린 원본 버전이 없습니다.": "The original version that page {pid} version {no} was reverted from is missing.",
    "파일 안에 같은 제목 '{title}' 의 페이지가 둘 있습니다.": "The files contain two pages with the same title '{title}'.",
    "이미지 목록 형식이 맞지 않습니다.": "The image list is not in the expected format.",
    "이미지 파일 {name} 이 없거나 두 번 나옵니다.": "Image file {name} is missing or appears twice.",
    "이미지 {name} 이 너무 큽니다.": "Image {name} is too large.",
    "이미지 {name}: {detail}": "Image {name}: {detail}",
    "목록에 없는 이미지 파일이 있습니다: {names}": "There are image files not in the list: {names}",
    "댓글 id {cid} 가 두 번 나옵니다.": "Comment id {cid} appears twice.",
    "댓글 {cid} 이 파일에 없는 페이지를 가리킵니다.": "Comment {cid} points to a page that is not in the files.",
    "답글 {cid} 의 원 댓글이 파일에 없습니다.": "The original comment of reply {cid} is not in the files.",
    "삭제된 댓글 {cid} 의 형식이 맞지 않습니다.": "Deleted comment {cid} is not in the expected format.",
    "댓글 {cid} 의 내용 형식이 맞지 않습니다.": "The content of comment {cid} is not in the expected format.",
    "댓글 {cid}: {detail}": "Comment {cid}: {detail}",
    "답글이 없는 삭제된 댓글이 있습니다.": "There is a deleted comment with no replies.",
    "'{name}' 스페이스가 이미 있습니다. 다른 이름을 정하세요.": "A space named '{name}' already exists. Choose another name.",
    "가져오기 방법(새 스페이스 · 있는 스페이스에 추가)을 고르세요.":
        "Choose how to import (new space or add to an existing space).",
    "추가할 스페이스를 고르세요.": "Choose the space to add to.",
    "추가할 스페이스를 찾을 수 없습니다.": "The space to add to was not found.",
    "추가할 스페이스가 다른 작업으로 잠겨 있습니다.": "The space to add to is locked by another job.",
    "이 스페이스에 같은 제목의 페이지가 있어 넣지 않았습니다: {titles}{more}":
        "Nothing was imported because this space already has pages with the same titles: {titles}{more}",
    " 외": " and more",
    "[{space}] 넣는 중": "[{space}] Importing",
    "'{title}' 버전 {no}: {detail}": "'{title}' version {no}: {detail}",

    # search_api.py
    "검색어는 {max}자까지입니다.": "Search terms can be up to {max} characters.",

    # signup_api.py
    "최고 관리자(primary-owner)만 할 수 있습니다.": "Only the top administrator (primary-owner) can do this.",
    "지금은 회원가입 요청을 받지 않습니다. 관리자에게 문의하세요.":
        "Sign-up requests are not being accepted right now. Contact an administrator.",
    "소속은 1~{max}자여야 합니다.": "The department must be 1-{max} characters.",
    "이메일 주소 형식이 맞지 않습니다.": "The email address format is not valid.",
    "요청 사유를 1~{max}자로 적어 주세요.": "Enter a reason of 1–{max} characters.",
    "거절 사유를 1~{max}자로 적어 주세요.": "Enter a rejection reason of 1–{max} characters.",
    "요청이 너무 많습니다. 잠시 뒤 다시 시도하세요.": "Too many requests. Try again in a moment.",
    "처리를 기다리는 요청이 많습니다. 관리자에게 문의하세요.": "Too many requests are waiting to be processed. Contact an administrator.",
    "가입 요청을 찾을 수 없습니다.": "Sign-up request not found.",
    "이미 처리한 요청입니다.": "This request has already been processed.",
    "이미 쓰였던 아이디입니다. 이 요청은 거절하고 다른 아이디로 다시 요청하게 하세요.":
        "This login ID has been used before. Reject this request and have them request again with a different login ID.",

    # system_api.py
    "없는 설정입니다.": "No such setting.",
    "허용되지 않는 값입니다.": "This value is not allowed.",
    "다른 사람의 개인 스페이스 페이지는 완전 삭제할 수 없습니다.": "Pages in someone else's personal space can't be permanently deleted.",
    # 업로드 파일 암호화 (file_store)
    "파일을 열 수 없습니다. 관리자에게 알려 주세요.": "The file can't be opened. Please let an administrator know.",
    "요청한 범위를 줄 수 없습니다.": "The requested range can't be served.",
    # 백업 경로 (backup_policy.check_subdir)
    "백업 경로는 절대 경로로 정할 수 없습니다. 백업 기본 폴더 아래의 상대 경로(예: daily)를 넣으세요.": "The backup path can't be an absolute path. Enter a path relative to the base backup folder (e.g. daily).",
    "백업 경로는 영문 · 숫자 · 한글과 . _ - 로 된 폴더 이름을 / 로 3단계까지 이어 씁니다. 점이나 기호로 시작할 수 없습니다.": "The backup path is up to 3 folder names joined with /, using letters, digits, Korean and . _ -. A name can't start with a dot or symbol.",
    "백업 경로가 백업 기본 폴더 밖을 가리킵니다 (링크 포함). 다른 이름을 쓰세요.": "The backup path points outside the base backup folder (links included). Use a different name.",
    "백업 경로가 DB · 업로드 · 로그 · 키 폴더와 겹칩니다. 다른 이름을 쓰세요.": "The backup path overlaps the DB, uploads, logs or keys folder. Use a different name.",
    "백업 경로에 폴더를 만들거나 파일을 쓸 수 없습니다. 서버의 폴더 권한 · 남은 공간을 확인하세요.": "Can't create the folder or write files at the backup path. Check the server's folder permissions and free space.",
    "이 설정은 최고 관리자(primary-owner)만 바꿀 수 있습니다.": "Only the top administrator (primary-owner) can change this setting.",
    "구글 API 키 형식이 아닙니다 (영문 · 숫자 · _ · - 20~100자).":
        "This is not a Google API key format (20-100 characters of letters, digits, '_' or '-').",
    "구글 지도 키가 설정되어 있지 않습니다.": "The Google Maps key is not configured.",
    "구글 지도 API 가 꺼져 있습니다.": "The Google Maps API is turned off.",
    "장소 이름이나 주소를 확인하세요.": "Check the place name or address.",
    "잠시 뒤 다시 시도하세요.": "Try again in a moment.",
    "링크 미리보기가 꺼져 있습니다.": "Link previews are turned off.",
    "미리보기를 만들 수 없는 주소입니다.": "A preview cannot be made for this address.",
    "이미지가 없습니다.": "There is no image.",

    # trash.py
    "같은 제목의 페이지가 이미 있어 복구할 수 없습니다: {titles}. 그 페이지의 제목을 바꾼 뒤 다시 복구하세요.":
        "Cannot restore because pages with the same titles already exist: {titles}. Rename those pages, then restore again.",

    # trash_api.py
    "이 페이지를 삭제할 권한이 없습니다.": "You do not have permission to delete this page.",
    "하위 페이지를 함께 지울지 골라야 합니다.": "You must choose whether to delete the subpages too.",
    "휴지통에 없는 페이지입니다.": "This page is not in the trash.",
    "휴지통에서 찾을 수 없습니다.": "Not found in the trash.",
    "다른 사람의 개인 스페이스 페이지는 복구할 수 없습니다.": "You cannot restore pages from another person's personal space.",

    # users_api.py
    "이미 삭제된 사용자입니다.": "This user has already been deleted.",
    "이 사용자를 관리할 권한이 없습니다.": "You do not have permission to manage this user.",
    "이 역할의 사용자를 만들 권한이 없습니다.": "You do not have permission to create users with this role.",
    "이미 쓰였던 아이디입니다.": "This login ID has been used before.",
    "다른 사람의 개인 스페이스 페이지는 지울 수 없습니다.": "You cannot delete pages in another person's personal space.",
    # files_api.py · images_api.py (FR-167)
    "사유를 {min}~{max}자로 적으세요.": "Enter a reason of {min}–{max} characters.",
    "파일을 찾을 수 없습니다.": "File not found.",
    "삭제된 파일입니다.": "This file has been deleted.",
    "파일 내용이 올릴 때와 달라 내려받을 수 없습니다. 관리자에게 알리세요.": "The file content differs from when it was uploaded, so it cannot be downloaded. Tell an administrator.",
    "다운로드 시간이 지났습니다. 다시 받으세요.": "The download has expired. Start the download again.",
    "이미 삭제된 파일입니다.": "This file is already deleted.",
    "이 파일을 삭제할 권한이 없습니다.": "You do not have permission to delete this file.",
    "다른 위치로 옮기는 것은 작성자나 관리자만 할 수 있습니다. 같은 위치 안의 순서는 바꿀 수 있습니다.": "Only the author or an administrator can move this page to another location. You can still change its order within the same location.",
    "다른 사람의 개인 스페이스 파일은 되살릴 수 없습니다.": "Files in someone else's personal space cannot be restored.",
    "삭제되지 않은 파일입니다.": "This file is not deleted.",
    # dashboard_api.py
    "날짜 형식이 올바르지 않습니다.": "The date format is not valid.",

    # timeline_api.py
    "내용은 {max}자까지 쓸 수 있습니다.": "The description can be up to {max} characters.",
    "종료일이 시작일보다 앞설 수 없습니다.": "The end date cannot be earlier than the start date.",
    "일정 하나는 {max}일을 넘을 수 없습니다.": "A single item cannot be longer than {max} days.",
    "일정을 찾을 수 없습니다.": "Timeline item not found.",
    "다른 사람의 개인 스페이스에는 일정을 넣을 수 없습니다.": "You cannot add items to another person's personal space.",
    "이 일정을 고칠 권한이 없습니다.": "You do not have permission to edit this item.",
    "이 일정을 지울 권한이 없습니다.": "You do not have permission to delete this item.",
    "이 일정에 문서를 올릴 권한이 없습니다.": "You do not have permission to upload documents to this item.",
    "빈 파일은 올릴 수 없습니다.": "An empty file cannot be uploaded.",
    "문서는 일정 하나에 {max}개까지 올릴 수 있습니다.": "An item can have up to {max} documents.",
    "문서를 찾을 수 없습니다.": "Document not found.",
    "파일이 올린 뒤 바뀌어 내려받을 수 없습니다. 관리자에게 알려 주세요.": "The file has changed since it was uploaded, so it cannot be downloaded. Tell an administrator.",
    "이 일정의 문서를 지울 권한이 없습니다.": "You do not have permission to delete documents of this item.",
    "이 타임라인의 일정 순서를 바꿀 권한이 없습니다.": "You do not have permission to reorder the items of this timeline.",
    "그사이 일정이 바뀌었습니다. 새로 고친 뒤 다시 옮겨 주세요.": "The items changed in the meantime. Refresh and move them again.",

    # doc_types.py
    "받지 않는 파일 형식이거나, 확장자와 내용이 다른 파일입니다. 매크로가 든 문서는 받지 않습니다.":
        "This file type is not accepted, or the file's content does not match its extension. Documents with macros are not accepted.",
    "압축 파일 안에 다른 압축 파일이 있으면 받지 않습니다 (안쪽을 검사할 수 없습니다).":
        "Archives that contain another archive are not accepted (the inner archive cannot be checked).",
    "타임라인을 찾을 수 없습니다.": "Timeline not found.",
    "타임라인 이름은 1~{max}자여야 합니다.": "The timeline name must be 1-{max} characters.",
    "'{name}' 타임라인이 이미 있습니다.": "A timeline named '{name}' already exists.",
    "타임라인은 스페이스 하나에 {max}개까지 만들 수 있습니다.": "A space can have up to {max} timelines.",
    "권한 목록이 너무 깁니다 ({max}줄까지).": "The permission list is too long (up to {max} lines).",
    "타임라인은 {max}단계까지 내려 만들 수 있습니다.": "Timelines can be nested up to {max} levels.",
    "페이지는 {max}단계까지 내려 만들 수 있습니다.": "Pages can be nested up to {max} levels.",
    "타임라인은 1~{max}개를 내보낼 수 있습니다.": "You can export 1 to {max} timelines.",
    "넣을 내용(페이지 · 타임라인)을 하나 이상 고르세요.": "Choose at least one of pages and timelines.",
    "가져올 페이지 · 타임라인이 없습니다.": "There are no pages or timelines to import.",
    "목록에 없는 타임라인 문서 파일이 있습니다: {names}": "There are timeline document files not in the list: {names}",
    "고른 내용(페이지 · 타임라인)이 파일에 없습니다.": "The chosen content (pages, timelines) is not in the file.",
    "타임라인 id": "timeline id",
    "타임라인 id {tid} 가 두 번 나옵니다.": "Timeline id {tid} appears twice.",
    "파일 안에 같은 이름 '{name}' 의 타임라인이 둘 있습니다.": "The file has two timelines named '{name}'.",
    "일정 id": "item id",
    "일정의 timeline_id": "item timeline_id",
    "일정 id {iid} 가 두 번 나옵니다.": "Item id {iid} appears twice.",
    "일정 {iid} 이 파일에 없는 타임라인을 가리킵니다.": "Item {iid} refers to a timeline that is not in the file.",
    "타임라인 하나에 일정은 {max}개까지 넣을 수 있습니다.": "A timeline can have up to {max} items.",
    "타임라인 문서 목록 형식이 맞지 않습니다.": "The timeline document list is not in the right format.",
    "타임라인 문서 파일 {name} 이 없거나 두 번 나옵니다.": "Timeline document file {name} is missing or appears twice.",
    "타임라인 문서 {name} 의 크기가 맞지 않습니다.": "Timeline document {name} has an invalid size.",
    "타임라인 {tid}: {detail}": "Timeline {tid}: {detail}",
    "타임라인의 상하 관계가 고리로 이어져 있습니다.": "The timeline hierarchy forms a loop.",
    "타임라인 {tid} 의 상위 타임라인이 파일에 없습니다.": "The parent of timeline {tid} is not in the file.",
    "일정 {iid}: {detail}": "Item {iid}: {detail}",
    "문서의 item_id": "document item_id",
    "타임라인 문서 {name}: {detail}": "Timeline document {name}: {detail}",
    "이 스페이스에 같은 이름의 타임라인이 있어 넣지 않았습니다: {names}{more}": "Not imported because this space already has timelines with the same names: {names}{more}",
    "하위 타임라인이 있어 지울 수 없습니다. 하위 타임라인을 먼저 지우세요.": "This timeline has sub-timelines. Delete the sub-timelines first.",
    "이 타임라인을 고칠 권한이 없습니다.": "You do not have permission to edit this timeline.",
    "이 타임라인을 지울 권한이 없습니다.": "You do not have permission to delete this timeline.",
    "일정은 타임라인 하나에 {max}개까지 넣을 수 있습니다.": "A timeline can have up to {max} items.",
    "장기 미사용 표시 기간은 자동 잠금 기간보다 짧아야 합니다.": "The inactive mark period must be shorter than the auto-lock period.",

    # roles_guide_api.py
    "최고 관리자": "Primary owner",
    "관리자": "Administrator",
    "일반 사용자": "Member",
    "위키를 처음 설정할 때 만든 계정. 한 명뿐이며 삭제 · 초기화할 수 없습니다.": "The account created at initial setup. There is only one, and it cannot be deleted or reset.",
    "최고 관리자가 지정한 관리자. 관리 메뉴를 쓰고 member 를 관리합니다.": "An administrator appointed by the primary owner. Uses the Admin menu and manages members.",
    "페이지를 읽고 쓰는 사용자. 관리 메뉴는 보이지 않습니다.": "A user who reads and writes pages. The Admin menu is not shown.",
    "공개 스페이스의 페이지 보기": "View pages in shared spaces",
    "페이지 만들기 · 댓글 · 타임라인 일정 넣기": "Create pages · comment · add timeline items",
    "페이지 편집": "Edit pages",
    "내 글 · 권한 받은 글 · 편집자인 스페이스": "Own pages · pages shared for editing · spaces where they are an editor",
    "모든 페이지": "All pages",
    "페이지 삭제 · 이동": "Delete · move pages",
    "지난 버전 되돌리기 · 편집 권한 주고 빼기": "Restore old versions · grant or revoke edit access",
    "등록한 글만": "Only pages they created",
    "페이지 복제": "Duplicate pages",
    "남의 개인 스페이스": "Other people's personal spaces",
    "읽기만 (볼 때 감사 로그)": "Read only (viewing is audit-logged)",
    "스페이스 만들기 · 이름 바꾸기 · 지우기 · 편집자 지정": "Create · rename · delete spaces · assign editors",
    "관리 메뉴 (사용자 · 휴지통 · 파일 · 감사 로그 · 데이터 · 대시보드 · IP 위치 · 시스템 설정)": "Admin menu (users · trash · files · audit log · data · dashboard · IP location · system settings)",
    "사용자 등록 · 비밀번호 초기화 · 잠금 해제 · 삭제": "Register users · reset passwords · unlock · delete",
    "member 만": "Members only",
    "owner · member": "Owners · members",
    "회원가입 요청 승인 · 거절": "Approve · reject sign-up requests",
    "시스템 설정 — 링크 미리보기 · 외부 이미지 · 구글 지도": "System settings — link previews · external images · Google Maps",
    "시스템 설정 — 회원가입 요청 · IP 차단 · 휴지통 보관 기간 · 계정 보안 정책": "System settings — sign-up requests · IP blocking · trash retention · account security policy",
    "보기만": "View only",
    "장기 미사용 자동 잠금": "Inactive auto-lock",
    "대상": "Applies",
    "제외": "Exempt",
    "개인정보 유출 안내 — 쓰기 · 게시 · 게시 끝내기": "Data breach notices — write · publish · end posting",
    "로그인 연속 실패": "Repeated sign-in failures",
    "{n}회면 잠금": "Locked after {n}",
    "잠그지 않고 기다리게 함 ({first}분부터 두 배, 최대 {max}분)": "Not locked; must wait ({first} min, doubling, up to {max} min)",
    "개인 스페이스는 위 표보다 앞섭니다 — 주인만 편집 · 삭제 · 이동하고, 최고 관리자도 읽기만 합니다.": "Personal spaces override this table — only the owner edits, deletes or moves; even the primary owner can only read.",
    "owner 는 권한을 받거나 스페이스 편집자로 지정되어야 남의 글을 편집합니다. 삭제 · 이동은 권한 없이 합니다.": "Owners can edit other people's pages only when granted access or assigned as a space editor. They can delete or move pages without that.",
    "등록한 사람이 삭제된 글은 읽기 전용이 되고, 최고 관리자만 편집합니다.": "Pages whose creator was deleted become read-only; only the primary owner can edit them.",
    "이 안내는 관리자에게만 보입니다. 다만 매뉴얼의 '8. 역할과 권한' 은 모든 사용자가 볼 수 있습니다.": "This guide is shown only to administrators. However, chapter '8. Roles and permissions' of the manual is visible to all users.",
}
