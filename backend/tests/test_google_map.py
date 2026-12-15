"""구글 지도 블록 본문 검사 (content.py googleMap)."""

import pytest

from app.content import clean_body
from app.errors import ApiError
from app.policy import MAP_QUERY_MAX_CHARS


def _doc(attrs):
    return {"type": "doc", "content": [{"type": "googleMap", "attrs": attrs}]}


def test_map_keeps_query_and_zoom_and_is_searchable():
    cleaned, _, plain = clean_body(_doc({"q": "  서울시청  ", "zoom": 16}))
    assert cleaned["content"][0]["attrs"] == {"q": "서울시청", "zoom": 16}
    assert "서울시청" in plain


def test_map_drops_bad_zoom_and_unknown_attrs():
    cleaned, _, _ = clean_body(_doc({"q": "37.5665,126.9780", "zoom": 99, "src": "https://evil.example/"}))
    assert cleaned["content"][0]["attrs"] == {"q": "37.5665,126.9780"}


@pytest.mark.parametrize("q", [None, "", "   ", "a\nb", "x" * (MAP_QUERY_MAX_CHARS + 1), 123])
def test_map_requires_valid_query(q):
    with pytest.raises(ApiError):
        clean_body(_doc({"q": q}))


def test_map_capture_image_is_kept_and_counted_as_body_image():
    from app.content import image_names
    src = "/api/images/abcdefghijklmnop.png"
    cleaned, _, _ = clean_body(_doc({"q": "서울시청", "image": src}))
    assert cleaned["content"][0]["attrs"] == {"q": "서울시청", "image": src}
    assert image_names(cleaned) == {"abcdefghijklmnop.png"}  # 정리 대상에서 빠지지 않게


@pytest.mark.parametrize("bad", ["https://evil.example/x.png", "/api/images/../x.png", "javascript:x"])
def test_map_capture_image_must_be_wiki_image(bad):
    cleaned, _, _ = clean_body(_doc({"q": "서울시청", "image": bad}))
    assert "image" not in cleaned["content"][0]["attrs"]


def test_map_capture_image_follows_page_copy_and_project_import():
    from app.access_api import _rewrite_images
    from app.project_io import _rewrite
    old, new = "abcdefghijklmnop.png", "qrstuvwxyz012345.png"
    body = {"type": "doc", "content": [{"type": "googleMap", "attrs": {"q": "서울시청", "image": f"/api/images/{old}"}}]}
    copied = _rewrite(body, {}, {old: new})  # 가져오기 — 새 본문을 돌려준다
    assert copied["content"][0]["attrs"]["image"] == f"/api/images/{new}"
    _rewrite_images(body, {old: new})  # 페이지 복사 — 그 자리에서 바꾼다
    assert body["content"][0]["attrs"]["image"] == f"/api/images/{new}"


def test_map_address_is_optional_plain_text_and_searchable():
    cleaned, _, plain = clean_body(_doc({"q": "서울시청", "address": " 서울 중구 세종대로 110 "}))
    assert cleaned["content"][0]["attrs"]["address"] == "서울 중구 세종대로 110"
    assert "세종대로 110" in plain
    for bad in ["a\nb", "x" * (MAP_QUERY_MAX_CHARS + 1), "   ", 1]:
        cleaned, _, _ = clean_body(_doc({"q": "서울시청", "address": bad}))
        assert "address" not in cleaned["content"][0]["attrs"]  # 버리고 지도는 남는다
