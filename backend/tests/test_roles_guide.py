"""도움말의 역할과 권한 (roles_guide_api.py) — 관리자만."""

from __future__ import annotations

from tests.helpers import login, setup_with_member


def test_admin_only_and_localized(env):
    client, _, _ = setup_with_member(env)
    r = client.get("/api/admin/roles-guide")
    assert r.status_code == 200
    data = r.json()
    assert [x["role"] for x in data["roles"]] == ["primary-owner", "owner", "member"]
    fail = next(m for m in data["matrix"] if m["task"] == "로그인 연속 실패")
    assert fail["member"] == "5회면 잠금" and "15분" in fail["primary_owner"]
    en = client.get("/api/admin/roles-guide", headers={"accept-language": "en"}, cookies={"wiki_locale": "en"}).json()
    assert en["roles"][0]["name"] == "Primary owner" and any(m["task"] == "Repeated sign-in failures" for m in en["matrix"])
    login(client, "kim")
    assert client.get("/api/admin/roles-guide").status_code == 403  # member 의 브라우저에는 내용이 오지 않는다
