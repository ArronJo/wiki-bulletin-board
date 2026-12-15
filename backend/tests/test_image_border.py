"""이미지 테두리 본문 검사 (FR-152)."""

from __future__ import annotations

import pytest

from app.content import clean_body
from app.policy import IMAGE_BORDER_COLORS, IMAGE_BORDER_WIDTHS

SRC = "/api/images/abcdefghijklmnop.png"


def _attrs(**extra):
    body = {"type": "doc", "content": [{"type": "image", "attrs": {"src": SRC, **extra}}]}
    return clean_body(body)[0]["content"][0]["attrs"]


@pytest.mark.parametrize("color", IMAGE_BORDER_COLORS)
@pytest.mark.parametrize("width", IMAGE_BORDER_WIDTHS)
def test_border_keeps_allowed_values(color, width):
    a = _attrs(borderColor=color, borderWidth=width)
    assert a["borderColor"] == color and a["borderWidth"] == width


@pytest.mark.parametrize("color", ["#ff0000", "red;position:fixed", "url(x)", 1, ["red"], {"a": 1}, True])
def test_border_drops_bad_color_and_its_width(color):
    a = _attrs(borderColor=color, borderWidth=2)
    assert "borderColor" not in a and "borderWidth" not in a


@pytest.mark.parametrize("width", [0, 3, 100, -1, "2", 2.5, True])
def test_border_drops_bad_width(width):
    a = _attrs(borderColor="red", borderWidth=width)
    assert a["borderColor"] == "red" and "borderWidth" not in a


def test_no_border_stays_clean():
    assert _attrs() == {"src": SRC}


@pytest.mark.parametrize("align", ["left", "center", "right"])
def test_align_keeps_allowed_values(align):
    assert _attrs(imageAlign=align)["imageAlign"] == align


@pytest.mark.parametrize("align", ["middle", "left;position:fixed", 1, ["left"], True])
def test_align_drops_bad_values(align):
    assert "imageAlign" not in _attrs(imageAlign=align)
