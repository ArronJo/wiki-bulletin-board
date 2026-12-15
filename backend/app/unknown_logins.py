"""없는 아이디의 로그인 실패 횟수 (docs/design/01 FR-68-1).

2026-12-08 부터 로그인 응답에 쓰지 않는다 (보안 점검 F5 · F29). 비밀번호가 틀리면 있는 아이디도 잠김을 드러내지 않고
'틀림' 으로 답하므로 없는 아이디가 흉내 낼 것이 없다. auth_api.login 은 fail() 을 부르지 않는다.
(main.py 가 아직 만들어 두는 것은 다른 작업 범위라 남겨 두었다.)

있는 아이디만 5번째에 '잠김'(423)이 나오면 그 차이로 아이디가 있는지 알 수 있다.
그래서 없는 아이디도 같은 횟수를 세어 같은 응답을 준다.

- 서버 메모리에만 둔다. 입력값(아이디 칸에 비밀번호를 친 경우 포함)이 디스크 · 감사 로그에 남지 않게
- 입력값 대신 SHA-256 요약만 키로 쓰고, 개수 상한을 둔다 (서로 다른 아이디를 대량으로 보내 메모리를 채우지 못하게)
- 서버를 다시 띄우면 0 부터 다시 센다
"""

from __future__ import annotations

import hashlib
import threading
from collections import OrderedDict

from .policy import LOGIN_MAX_FAILURES

MAX_ENTRIES = 10_000  # 넘으면 가장 오래 안 쓰인 것부터 버린다. 항목당 수십 바이트


class UnknownLoginFailures:
    def __init__(self) -> None:
        self._counts: OrderedDict[bytes, int] = OrderedDict()
        self._lock = threading.Lock()

    @staticmethod
    def _key(login_id: str) -> bytes:
        return hashlib.sha256(login_id.encode("utf-8", "replace")).digest()

    def fail(self, login_id: str) -> bool:
        """실패를 하나 더한다. 상한에 닿았으면 True (있는 아이디였다면 잠겼을 상태)."""
        key = self._key(login_id)
        with self._lock:
            n = self._counts.pop(key, 0) + 1
            self._counts[key] = n
            while len(self._counts) > MAX_ENTRIES:
                self._counts.popitem(last=False)
        return n >= LOGIN_MAX_FAILURES
