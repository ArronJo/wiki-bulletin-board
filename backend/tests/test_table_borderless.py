"""테두리 없는 표 본문 검사 (FR-174)."""

from __future__ import annotations

import pytest

from app.content import clean_body

ROWS = [{"type": "tableRow", "content": [{"type": "tableCell", "content": [{"type": "paragraph"}]}]}]


def _table(attrs):
    return clean_body({"type": "doc", "content": [{"type": "table", "attrs": attrs, "content": ROWS}]})[0]["content"][0]


def test_borderless_is_kept():
    assert _table({"borderless": True})["attrs"] == {"borderless": True}


@pytest.mark.parametrize("value", [False, None, 1, "true", "border:0", {"a": 1}])
def test_other_values_are_dropped(value):
    assert "attrs" not in _table({"borderless": value, "style": "position:fixed"})
