"""글자색 · 형광펜 · 글자 크기 · 문단 정렬 본문 검사 (FR-155)."""

from __future__ import annotations

import pytest

from app.content import clean_body
from app.policy import FONT_SIZES, HIGHLIGHT_COLORS, TEXT_ALIGNS, TEXT_COLORS


def _text(*marks):
    body = {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "글자", "marks": list(marks)}]}]}
    return clean_body(body)[0]["content"][0]["content"][0]


def test_allowed_values_are_kept():
    for color in TEXT_COLORS:
        for size in FONT_SIZES:
            t = _text({"type": "textStyle", "attrs": {"color": color, "fontSize": size}})
            assert t["marks"] == [{"type": "textStyle", "attrs": {"color": color, "fontSize": size}}]
    for color in HIGHLIGHT_COLORS:
        assert _text({"type": "highlight", "attrs": {"color": color}})["marks"][0]["attrs"] == {"color": color}


@pytest.mark.parametrize("bad", ["red", "#000000", "url(x)", "#dc2626;position:fixed", 1, ["#dc2626"], None])
def test_bad_color_drops_mark(bad):
    assert "marks" not in _text({"type": "textStyle", "attrs": {"color": bad}})
    assert "marks" not in _text({"type": "highlight", "attrs": {"color": bad}})


@pytest.mark.parametrize("bad", ["999px", "1em", "16px;x", 18, None])
def test_bad_size_drops_only_size(bad):
    t = _text({"type": "textStyle", "attrs": {"color": TEXT_COLORS[0], "fontSize": bad}})
    assert t["marks"][0]["attrs"] == {"color": TEXT_COLORS[0]}


def test_unknown_style_attr_is_dropped():
    t = _text({"type": "textStyle", "attrs": {"color": TEXT_COLORS[0], "fontFamily": "x", "style": "position:fixed"}})
    assert t["marks"][0]["attrs"] == {"color": TEXT_COLORS[0]}


@pytest.mark.parametrize("kind,extra", [("paragraph", {}), ("heading", {"level": 2})])
def test_text_align(kind, extra):
    for a in TEXT_ALIGNS:
        n = clean_body({"type": "doc", "content": [{"type": kind, "attrs": {**extra, "textAlign": a}}]})[0]["content"][0]
        assert n["attrs"]["textAlign"] == a
    n = clean_body({"type": "doc", "content": [{"type": kind, "attrs": {**extra, "textAlign": "justify;x"}}]})[0]["content"][0]
    assert "textAlign" not in (n.get("attrs") or {})
