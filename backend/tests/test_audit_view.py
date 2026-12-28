"""감사 로그 보기 — 관리자 전용 · 읽기만 · 열람도 기록 (FR-98 · 99)."""

from __future__ import annotations

import pytest

from app.db import connect
from tests.helpers import add_user, login, new_page, setup_with_member


@pytest.fixture
def w(env):
    client, clock, settings = setup_with_member(env)
    add_user(settings, "boss", role="owner")
    return client, settings


def test_member_cannot_view(w):
    client, _ = w
    login(client, "kim")
    assert client.get("/api/admin/audit").status_code == 403
    assert client.get("/api/admin/audit/verify").status_code == 403


def test_admins_view_newest_first_with_filters_and_paging(w):
    client, settings = w
    for i in range(60):
        new_page(client, f"글 {i}")
    login(client, "boss")  # owner 도 본다
    first = client.get("/api/admin/audit").json()
    assert len(first["items"]) == 50 and first["next_before_id"]
    ids = [r["id"] for r in first["items"]]
    assert ids == sorted(ids, reverse=True)
    assert first["items"][0]["action"] == "audit.view"  # 방금 연 것도 기록됐다
    more = client.get("/api/admin/audit", params={"before_id": first["next_before_id"]}).json()
    assert all(r["id"] < first["next_before_id"] for r in more["items"])
    only = client.get("/api/admin/audit", params={"action": "page.create", "actor": "chief"}).json()
    assert only["items"] and {r["action"] for r in only["items"]} == {"page.create"}
    assert "page.create" in only["actions"]
    assert client.get("/api/admin/audit", params={"since": "어제"}).status_code == 400


def test_paging_does_not_log_view_again(w):
    client, settings = w
    first = client.get("/api/admin/audit").json()
    c = connect(settings.db_path)
    n = c.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'audit.view'").fetchone()[0]
    client.get("/api/admin/audit", params={"before_id": first["items"][-1]["id"]})
    assert c.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'audit.view'").fetchone()[0] == n
    # 이어 보기라도 조건을 바꾸면 남긴다 — before_id 를 늘 붙여 보내 기록 없이 거르는 것을 막는다 (6차 F16)
    client.get("/api/admin/audit", params={"before_id": 2**63 - 1, "actor": "chief"})
    assert c.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'audit.view'").fetchone()[0] == n + 1
    c.close()


def test_failed_reconfirm_for_secret_and_trash_are_failures():
    from app import audit
    assert audit.outcome("system.secret_view_fail") == "failure" and audit.outcome("trash.empty_fail") == "failure"  # 6차 F17


def test_verify_detects_tampering(w):
    client, settings = w
    assert client.get("/api/admin/audit/verify").json()["ok"] is True
    c = connect(settings.db_path)
    c.execute("DROP TRIGGER audit_logs_no_update")  # 시험을 위해 보호를 풀고 한 행을 고친다
    c.execute("UPDATE audit_logs SET client_ip = '6.6.6.6' WHERE id = 2")
    c.close()
    r = client.get("/api/admin/audit/verify").json()
    assert r["ok"] is False and r["broken_at"] == 2


CHROME_MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36"
EDGE_WIN = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36 Edg/142.0.3595.53"


def test_user_agent_is_stored_and_described(w):
    client, settings = w
    client.headers["user-agent"] = EDGE_WIN
    new_page(client, "UA 시험")
    client.headers["user-agent"] = CHROME_MAC
    rows = client.get("/api/admin/audit", params={"action": "page.create"}).json()["items"]
    r = rows[0]
    assert r["user_agent"] == EDGE_WIN  # 기록한 요청의 값 (조회한 요청의 값이 아니다)
    assert (r["browser"], r["browser_version"], r["os"], r["os_version"]) == ("Edge", "142.0.3595.53", "Windows", "10")
    view = client.get("/api/admin/audit", params={"action": "audit.view"}).json()["items"][0]
    assert (view["browser"], view["os"], view["os_version"]) == ("Chrome", "Mac OS X", "10.15.7")
    assert client.get("/api/admin/audit/verify").json()["ok"] is True


def test_rows_without_user_agent_keep_their_hash(w):
    """UA 칸이 생기기 전 행(NULL)과 요청 밖 기록(CLI)이 섞여도 사슬이 맞는다."""
    client, settings = w
    from app import audit
    from app.db import tx
    from datetime import datetime, timezone
    c = connect(settings.db_path)
    with tx(c):
        audit.append(c, at=datetime.now(timezone.utc), action="backup.done")
    assert c.execute("SELECT user_agent FROM audit_logs ORDER BY id DESC LIMIT 1").fetchone()[0] is None
    c.close()
    client.headers["user-agent"] = CHROME_MAC
    new_page(client, "섞임")
    assert client.get("/api/admin/audit/verify").json()["ok"] is True


def test_long_user_agent_is_cut(w):
    client, settings = w
    client.headers["user-agent"] = "x" * 5000
    new_page(client, "긴 UA")
    c = connect(settings.db_path)
    assert len(c.execute("SELECT user_agent FROM audit_logs WHERE action = 'page.create' ORDER BY id DESC").fetchone()[0]) == 512
    c.close()


def test_outcome_column_and_filter(w):
    client, settings = w
    client.cookies.clear()
    assert client.post("/api/auth/login", json={"login_id": "kim", "password": "Wrong!pass1"}).status_code == 401
    login(client, "chief")
    rows = client.get("/api/admin/audit").json()["items"]
    by = {r["action"]: r["outcome"] for r in rows}
    assert by["auth.login_fail"] == "failure" and by["auth.login"] == "success"
    fails = client.get("/api/admin/audit", params={"outcome": "failure"}).json()["items"]
    assert fails and {r["outcome"] for r in fails} == {"failure"}
    oks = client.get("/api/admin/audit", params={"outcome": "success"}).json()["items"]
    assert oks and {r["outcome"] for r in oks} == {"success"}
    assert client.get("/api/admin/audit", params={"outcome": "maybe"}).status_code == 400


def test_failure_actions_exist_in_code():
    """실패 목록의 이름이 코드에서 실제로 쓰이는 행위인지 — 오타로 실패가 '성공' 으로 보이지 않게."""
    import pathlib
    import re
    from app import audit
    src = "".join(p.read_text() for p in pathlib.Path("app").glob("*.py"))
    used = set(re.findall(r'"((?:auth|audit|user|setup|backup|db|project|ip|file|breach_notice|system|trash)\.[a-z_]+)"', src))
    missing = audit.FAILURE_ACTIONS - used - audit.RETIRED_ACTIONS
    assert not missing, missing
    # 본인 재확인(confirm_password)이 남기는 실패 이름은 모두 실패로 보인다 (6차 F17)
    fails = set(re.findall(r'confirm_password\([^)]*"([a-z_]+\.[a-z_]+)"\)', src))
    assert fails and fails <= audit.FAILURE_ACTIONS, fails - audit.FAILURE_ACTIONS


def test_platform_version_hint_tells_windows_11(w):
    """UA 는 11 도 "Windows NT 10.0". Sec-CH-UA-Platform-Version 13 이상이면 11 (schema_022, D-35 변경)."""
    client, settings = w
    client.headers["user-agent"] = EDGE_WIN
    for title, hint in (("윈11", '"19.0.0"'), ("윈10", '"10.0.0"'), ("힌트없음", None), ("엉뚱한값", "x<script>")):
        if hint is None:
            client.headers.pop("sec-ch-ua-platform-version", None)
        else:
            client.headers["sec-ch-ua-platform-version"] = hint
        new_page(client, title)
    client.headers.pop("sec-ch-ua-platform-version", None)
    rows = client.get("/api/admin/audit", params={"action": "page.create"}).json()["items"]
    got = {json_title(r): (r["ua_platform_version"], r["os"], r["os_version"]) for r in rows}
    assert got["윈11"] == ("19.0.0", "Windows", "11")
    assert got["윈10"] == ("10.0.0", "Windows", "10")
    assert got["힌트없음"] == (None, "Windows", "10")
    assert got["엉뚱한값"] == (None, "Windows", "10")  # 형식이 다르면 저장하지 않는다
    assert client.get("/api/admin/audit/verify").json()["ok"] is True  # 힌트도 사슬에 들어간다


def test_platform_version_hint_is_in_chain(w):
    """힌트 값을 고치면 사슬이 끊긴다."""
    client, settings = w
    client.headers["user-agent"] = EDGE_WIN
    client.headers["sec-ch-ua-platform-version"] = '"19.0.0"'
    new_page(client, "사슬")
    client.headers.pop("sec-ch-ua-platform-version", None)
    conn = connect(settings.db_path)
    conn.execute("DROP TRIGGER audit_logs_no_update")
    conn.execute("UPDATE audit_logs SET ua_platform_version = '10.0.0' WHERE ua_platform_version IS NOT NULL")
    conn.close()
    assert client.get("/api/admin/audit/verify").json()["ok"] is False


def json_title(r):
    return (r["detail"] or {}).get("title")


LINUX_CHROME = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36"
WIN_FIREFOX = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:145.0) Gecko/20100101 Firefox/145.0"


@pytest.mark.parametrize("ua, hint, os_name, os_version", [
    (EDGE_WIN, "19.0.0", "Windows", "11"),        # 13 이상 → 11
    (EDGE_WIN, "15.0.0", "Windows", "11"),
    (EDGE_WIN, "10.0.0", "Windows", "10"),        # 1~10 → 10
    (EDGE_WIN, "0.3.0", "Windows", "10"),         # 8.1 이하(0.x)는 판을 모른다 → UA 값
    (EDGE_WIN, None, "Windows", "10"),            # 힌트 없음 → UA 값
    (WIN_FIREFOX, None, "Windows", "10"),         # Firefox 는 힌트를 보내지 않는다
    (CHROME_MAC, "15.1.0", "Mac OS X", "15.1"),   # macOS 는 힌트가 OS 버전 그대로
    (CHROME_MAC, "26.0.0", "Mac OS X", "26"),
    (CHROME_MAC, None, "Mac OS X", "10.15.7"),    # 힌트 없음 → UA 고정값
    (LINUX_CHROME, None, "Linux", None),          # Linux 는 빈 힌트(저장 안 함) → 버전 모름
])
def test_os_version_rule_per_os(ua, hint, os_name, os_version):
    from app.audit_api import describe_ua
    d = describe_ua(ua, hint)
    assert (d["os"], d["os_version"]) == (os_name, os_version)


def test_empty_linux_hint_is_not_stored(w):
    client, settings = w
    client.headers["user-agent"] = LINUX_CHROME
    client.headers["sec-ch-ua-platform-version"] = '""'
    new_page(client, "리눅스")
    client.headers.pop("sec-ch-ua-platform-version", None)
    r = client.get("/api/admin/audit", params={"action": "page.create"}).json()["items"][0]
    assert (r["ua_platform_version"], r["os"], r["os_version"]) == (None, "Linux", None)


def test_since_with_offset_is_converted_to_utc():
    from app.audit_api import _iso
    assert _iso("2026-11-12T00:00:00+09:00", "since") == "2026-11-11T15:00:00Z"
    assert _iso("2026-11-12T00:00:00Z", "since") == _iso("2026-11-12T00:00:00", "since") == "2026-11-12T00:00:00Z"
