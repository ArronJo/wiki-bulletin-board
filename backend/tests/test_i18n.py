"""다국어 — 언어 고르기 · 서버 메시지 번역 (app/i18n.py)."""

from __future__ import annotations

import ast
import json
import pathlib
import re
import string

from app import i18n
from app.db import connect
from app.i18n import Msg
from app.i18n_en import EN
from tests.helpers import login, setup_with_member


def test_accept_language_picks_supported_highest():
    assert i18n.from_accept_language("en-US,en;q=0.9,ko;q=0.8") == "en"
    assert i18n.from_accept_language("ja,ko;q=0.5,en;q=0.4") == "ko"
    assert i18n.from_accept_language("ja,zh") is None
    assert i18n.from_accept_language(None) is None


def test_error_message_follows_cookie_then_browser(env):
    client, _, _ = setup_with_member(env)
    client.cookies.clear()
    r = client.put("/api/auth/locale", json={"locale": "xx"}, headers={"accept-language": "en"})
    assert r.status_code == 400 and r.json()["message"] == "This language is not supported."
    r = client.put("/api/auth/locale", json={"locale": "xx"}, headers={"accept-language": "ko"})
    assert r.json()["message"] == "지원하지 않는 언어입니다."
    client.cookies.set(i18n.COOKIE_NAME, "en")
    r = client.put("/api/auth/locale", json={"locale": "xx"}, headers={"accept-language": "ko"})
    assert r.json()["message"] == "This language is not supported."  # 쿠키가 먼저


def test_choice_is_saved_to_user_and_restored_at_login(env):
    client, _, settings = setup_with_member(env)
    login(client, "kim")
    r = client.put("/api/auth/locale", json={"locale": "en"})
    assert r.status_code == 200 and r.cookies.get(i18n.COOKIE_NAME) == "en"
    assert client.get("/api/auth/me").json()["locale"] == "en"
    c = connect(settings.db_path)
    assert c.execute("SELECT locale FROM users WHERE login_id = 'kim'").fetchone()[0] == "en"
    c.close()
    client.cookies.clear()  # 다른 기기
    login(client, "kim")
    assert client.cookies.get(i18n.COOKIE_NAME) == "en"


def test_locale_before_login_sets_cookie_only(env):
    client, _, _ = setup_with_member(env)
    client.cookies.clear()
    r = client.put("/api/auth/locale", json={"locale": "en"})
    assert r.status_code == 200 and r.cookies.get(i18n.COOKIE_NAME) == "en"


_HANGUL = re.compile("[가-힣]")


def _api_error_messages() -> list[tuple[str, str]]:
    """app/*.py 에서 화면에 나가는 원문 전부 (+ 이름 붙인 상수):
    - ApiError(상태, 코드, "원문")
    - Msg("원문") · MsgError 를 이은 예외("원문") (ImportRejected · LoadRejected · GeocodeError …) · content._reject("원문")
    - i18n.translate("원문", …) (미들웨어가 직접 만드는 응답)
    원문 자리에 f-string · 이어 붙이기가 오면 번역 열쇠가 될 수 없어 그대로 실패로 알린다."""
    files = sorted(pathlib.Path("app").glob("*.py"))
    trees = {p: ast.parse(p.read_text(encoding="utf-8")) for p in files}
    first_arg = {"Msg", "MsgError", "_reject", "translate"}
    for tree in trees.values():  # MsgError 를 이은 예외
        for n in ast.walk(tree):
            if isinstance(n, ast.ClassDef) and any(getattr(b, "id", getattr(b, "attr", None)) == "MsgError" for b in n.bases):
                first_arg.add(n.name)
    out = []
    for p, tree in trees.items():
        consts = {t.id: n.value.value for n in ast.walk(tree) if isinstance(n, ast.Assign)
                  for t in n.targets if isinstance(t, ast.Name) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)}
        for n in ast.walk(tree):
            if not isinstance(n, ast.Call):
                continue
            name = getattr(n.func, "id", None) or getattr(n.func, "attr", None)
            idx = 2 if name == "ApiError" else 0 if name in first_arg else None
            if idx is None or len(n.args) <= idx:
                continue
            m = n.args[idx]
            where = f"{p.name}:{n.lineno}"
            if isinstance(m, ast.Constant) and isinstance(m.value, str):
                out.append((where, m.value))
            elif isinstance(m, ast.Name) and m.id in consts:
                out.append((where, consts[m.id]))
            elif isinstance(m, ast.JoinedStr):
                out.append((where, "<f-string — {이름} 자리 + params 로 바꾼다>"))
            elif isinstance(m, ast.BinOp):
                out.append((where, "<이어 붙인 문자열 — {이름} 자리 + params 로 바꾼다>"))
            elif isinstance(m, (ast.BoolOp, ast.IfExp)):  # Msg(값 or "기본 문구") — 기본 문구도 번역한다
                out += [(where, c.value) for c in ast.walk(m) if isinstance(c, ast.Constant) and isinstance(c.value, str)]
    return out


def test_every_server_message_has_english():
    # 한글이 없는 원문(기술 낱말 'text' · '[{space}] {detail}' 같은 틀)은 번역할 것이 없다
    missing = [f"{where} {msg}" for where, msg in _api_error_messages() if msg not in EN and (_HANGUL.search(msg) or msg.startswith("<"))]
    assert not missing, "\n".join(missing)


def test_english_keeps_same_placeholders():
    def names(s: str) -> set[str]:
        return {f for _, f, _, _ in string.Formatter().parse(s) if f}
    bad = [k for k, v in EN.items() if names(k) != names(v)]
    assert not bad, bad


def test_nested_message_renders_in_both_languages_and_survives_json():
    """가져오기 실패 사유처럼 문장 안에 문장이 든 것 — data_jobs 가 JSON 으로 남겼다가 읽을 때 언어를 고른다"""
    m = Msg("[{space}] {detail}", space=Msg("스페이스"),
            detail=Msg("페이지 {pid} 의 상위 페이지가 파일에 없습니다.", pid=3))
    assert str(m) == "[스페이스] 페이지 3 의 상위 페이지가 파일에 없습니다."
    assert m.render("en") == "[Space] The parent of page 3 is not in the files."
    assert Msg.from_json(json.loads(json.dumps(m.to_json()))) == m


def test_location_label_follows_locale():
    assert i18n.localized_location({"scope": "local", "label": "이 PC"}, "en")["label"] == "This PC"
    assert i18n.localized_location({"scope": "local", "label": "이 PC"}, "ko")["label"] == "이 PC"
    assert i18n.localized_location({"scope": "public", "label": "KR · Seoul"}, "en")["label"] == "KR · Seoul"


def test_stored_dict_param_is_not_a_format_template():
    """가져오기 파일의 사전 값이 저장됐다 읽힐 때 서식 틀이 되지 않는다 (보안 점검 2차 F2).
    예전에는 {'text': '{a:>2000000000}', 'params': {'a': 'x'}} 가 문장으로 되살아나 수 GB 글자를 만들었다."""
    from app.i18n import Msg

    evil = {"text": "{a:>2000000000}", "params": {"a": "x"}}
    m = Msg("[{space}] '{name}' 스페이스가 이미 있습니다", space=evil, name="x")
    assert isinstance(m.params["space"], str) and len(m.params["space"]) <= 200
    # 저장된 행을 직접 고쳐 넣어도(표시 없음 · 번역표에 없는 원문) 문장으로 되살리지 않는다
    stored = {"text": "{space}", "params": {"space": evil}}
    out = Msg.from_json(stored).render("ko")
    assert len(out) < 1000
    # 코드가 만든 안의 문장은 저장 · 읽기를 거쳐도 그대로 번역된다
    back = Msg.from_json(json.loads(json.dumps(Msg("[{space}]", space=Msg("스페이스")).to_json())))
    assert back.render("en") == "[Space]"
    # 표시 전에 저장된 행도 원문이 번역표에 있으면 문장으로 읽는다
    assert Msg.from_json({"text": "[{space}]", "params": {"space": {"text": "스페이스", "params": {}}}}).render("en") == "[Space]"
