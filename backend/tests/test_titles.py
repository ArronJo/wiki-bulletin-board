"""같은 제목 금지 — 위키 전체, 살아 있는 페이지끼리 (FR-04-1)."""

from __future__ import annotations

import unicodedata

import pytest

from tests.helpers import doc, new_page, setup_with_member


@pytest.fixture
def w(env):
    return setup_with_member(env)


def create(client, title, parent_id=None):
    return client.post("/api/pages", json={"title": title, "parent_id": parent_id, "project_id": 1})


def save(client, pid, base, title):
    return client.put(f"/api/pages/{pid}", json={"base_version_no": base, "title": title, "body": doc("x")})


def test_same_title_rejected_anywhere_in_tree(w):
    client, _, _ = w
    a = new_page(client, "회의록")
    b = new_page(client, "팀A")
    for parent in (None, a, b):  # 최상위 · 같은 이름 아래 · 다른 가지
        r = create(client, "회의록", parent)
        assert r.status_code == 409 and r.json()["code"] == "DUPLICATE_TITLE"


@pytest.mark.parametrize("variant", ["  회의록  ", "회의록\t", "HELLO", "Hello"])
def test_whitespace_and_ascii_case_count_as_same(w, variant):
    client, _, _ = w
    new_page(client, "회의록")
    new_page(client, "hello")
    assert create(client, variant).status_code == 409


def test_decomposed_hangul_counts_as_same(w):
    client, _, _ = w
    new_page(client, "회의록")
    assert create(client, unicodedata.normalize("NFD", "회의록")).status_code == 409


def test_rename_to_taken_title_rejected_but_own_title_kept(w):
    client, _, _ = w
    a = new_page(client, "A")
    new_page(client, "B")
    assert save(client, a, 1, "B").status_code == 409
    assert save(client, a, 1, "A").status_code == 200  # 자기 제목 그대로 저장
    assert save(client, a, 2, "a").status_code == 200  # 자기 제목의 대소문자만 바꾸기


def test_trashed_title_is_free_and_restore_blocked_while_taken(w):
    client, _, _ = w
    a = new_page(client, "A")
    client.delete(f"/api/pages/{a}")
    b = new_page(client, "A")  # 휴지통의 제목은 다시 쓸 수 있다
    batch = client.get("/api/admin/trash").json()[0]["batch"]
    r = client.post(f"/api/admin/trash/{batch}/restore")
    assert r.status_code == 409 and r.json()["code"] == "DUPLICATE_TITLE"
    assert client.get(f"/api/pages/{a}").status_code == 404  # 일부도 돌아오지 않았다
    save(client, b, 1, "A2")
    assert client.post(f"/api/admin/trash/{batch}/restore").status_code == 200


def test_restore_blocks_whole_batch_when_child_title_taken(w):
    client, _, _ = w
    a = new_page(client, "A")
    new_page(client, "A1", a)
    client.delete(f"/api/pages/{a}?children=delete")
    new_page(client, "A1")
    batch = client.get("/api/admin/trash").json()[0]["batch"]
    r = client.post(f"/api/admin/trash/{batch}/restore")
    assert r.status_code == 409 and r.json()["titles"] == ["A1"]
    assert client.get(f"/api/pages/{a}").status_code == 404


def test_version_restore_blocked_when_old_title_taken(w):
    client, _, _ = w
    a = new_page(client, "옛 제목")
    save(client, a, 1, "새 제목")
    new_page(client, "옛 제목")
    r = client.post(f"/api/pages/{a}/versions/1/restore", json={"base_version_no": 2})
    assert r.status_code == 409 and r.json()["code"] == "DUPLICATE_TITLE"
