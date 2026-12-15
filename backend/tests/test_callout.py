"""메모 블록 본문 검사 (FR-151)."""

from __future__ import annotations

import pytest

from app.content import clean_body
from app.errors import ApiError
from app.policy import CALLOUT_KINDS


def _p(text="내용"):
    return {"type": "paragraph", "content": [{"type": "text", "text": text}]}


def _doc(*nodes):
    return {"type": "doc", "content": list(nodes)}


@pytest.mark.parametrize("kind", CALLOUT_KINDS)
def test_callout_keeps_kind_and_is_searchable(kind):
    cleaned, _, plain = clean_body(_doc({"type": "callout", "attrs": {"kind": kind}, "content": [_p("점검 필요")]}))
    assert cleaned["content"][0]["attrs"] == {"kind": kind}
    assert "점검 필요" in plain


def test_callout_drops_unknown_attrs():
    cleaned, _, _ = clean_body(_doc({"type": "callout", "attrs": {"kind": "info", "style": "position:fixed", "onclick": "x"}, "content": [_p()]}))
    assert cleaned["content"][0]["attrs"] == {"kind": "info"}


@pytest.mark.parametrize("attrs", [None, {}, {"kind": "evil"}, {"kind": 1}, {"kind": ["info"]}, {"kind": "<script>"}])
def test_callout_rejects_bad_kind(attrs):
    node = {"type": "callout", "content": [_p()]}
    if attrs is not None:
        node["attrs"] = attrs
    with pytest.raises(ApiError):
        clean_body(_doc(node))


@pytest.mark.parametrize("content", [
    None,
    [],
    [{"type": "callout", "attrs": {"kind": "info"}, "content": [_p()]}],  # 메모 안의 메모
    [{"type": "childPages"}],
    ["문자열"],
])
def test_callout_rejects_bad_content(content):
    node = {"type": "callout", "attrs": {"kind": "warning"}}
    if content is not None:
        node["content"] = content
    with pytest.raises(ApiError):
        clean_body(_doc(node))
