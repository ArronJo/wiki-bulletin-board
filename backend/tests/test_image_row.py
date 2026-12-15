"""이미지 나란히 블록 본문 검사 (content.py imageRow)."""

import pytest

from app.content import clean_body, image_names
from app.errors import ApiError
from app.policy import IMAGE_ROW_MAX

SRC = "/api/images/abcdefghijklmnop.png"


def _img(caption=None):
    attrs = {"src": SRC, "width": 200}
    if caption:
        attrs["caption"] = caption
    return {"type": "image", "attrs": attrs}


def _doc(content):
    return {"type": "doc", "content": [{"type": "imageRow", "content": content}]}


def test_row_keeps_images_and_captions_are_searchable():
    cleaned, _, plain = clean_body(_doc([_img("왼쪽 사진"), _img("오른쪽 사진")]))
    row = cleaned["content"][0]
    assert row["type"] == "imageRow" and [c["type"] for c in row["content"]] == ["image", "image"]
    assert "왼쪽 사진" in plain and "오른쪽 사진" in plain
    assert image_names(cleaned) == {"abcdefghijklmnop.png"}  # 안에 든 이미지도 본문 이미지로 잡힌다


@pytest.mark.parametrize("content", [
    None,
    [],
    [{"type": "paragraph"}],
    [_img(), {"type": "paragraph", "content": [{"type": "text", "text": "x"}]}],
    [_img()] * (IMAGE_ROW_MAX + 1),
])
def test_row_accepts_only_images(content):
    with pytest.raises(ApiError):
        clean_body(_doc(content))
