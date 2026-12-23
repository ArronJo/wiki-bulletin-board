"""본문(Tiptap JSON) 검사와 검색용 평문 추출 (NFR-05 · D-03).

- 허용한 노드 · 마크 종류만 받는다. 모르는 종류가 있으면 거부한다.
- 속성은 허용 목록만 남기고 나머지는 버린다. 값도 형식을 검사한다.
- 링크는 http · https · 위키 내부 경로(/로 시작, //는 제외)만. 이미지는 /api/images/<이름> 또는 공개 https 주소(FR-150).
"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlsplit

from .errors import ApiError
from .i18n import Msg
from .policy import (
    BODY_MAX_BYTES, BODY_MAX_DEPTH, CALLOUT_KINDS, EXTERNAL_IMAGE_URL_MAX, FONT_SIZES, HIGHLIGHT_COLORS, IMAGE_ALIGNS, IMAGE_BORDER_COLORS, IMAGE_BORDER_WIDTHS, IMAGE_CAPTION_MAX_CHARS, IMAGE_ROW_MAX,
    MAP_QUERY_MAX_CHARS, TEXT_ALIGNS, TEXT_COLORS,
)

EMPTY_DOC: dict = {"type": "doc", "content": [{"type": "paragraph"}]}

_IMAGE_SRC = re.compile(r"^/api/images/[A-Za-z0-9_-]{16,64}\.(png|jpg|gif|webp)$")
# 첨부 파일 (2026-12-17) — 이미지가 아닌 올린 파일. 저장 이름은 언제나 .bin (policy.ATTACHMENT_EXT, images_api.detect_upload)
_FILE_SRC = re.compile(r"^/api/images/[A-Za-z0-9_-]{16,64}\.bin$")
_LANG = re.compile(r"^[A-Za-z0-9#+._-]{1,32}$")
# 메모 블록 안에 넣을 수 있는 것 (FR-151). 메모 안의 메모는 받지 않는다. 화면 짝: frontend/src/lib/callout.ts
CALLOUT_CHILDREN = {"paragraph", "heading", "bulletList", "orderedList", "blockquote", "codeBlock", "table", "image", "imageRow",
                    "horizontalRule", "fileAttachment"}
_INTERNAL_TLDS = {"localhost", "local", "internal", "intranet", "lan", "corp", "home", "test", "invalid", "example"}


def _safe_href(v: Any) -> str | None:
    if not isinstance(v, str) or len(v) > 2048 or any(c.isspace() or ord(c) < 32 for c in v):
        return None
    low = v.lower()
    if low.startswith(("http://", "https://")):
        return v
    if v.startswith("/") and not v.startswith("//") and not v.startswith("/\\"):
        return v
    return None


def _int_in(lo: int, hi: int):
    def check(v: Any):
        return v if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi else None
    return check


def _str_max(n: int):
    def check(v: Any):
        return v if isinstance(v, str) and len(v) <= n else None
    return check


def _px(lo: int, hi: int):
    """끌어서 바꾼 크기는 소수(320.5)로 온다 — 정수 픽셀로 반올림해 받는다."""
    def check(v: Any):
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return None
        r = round(v)
        return r if lo <= r <= hi else None
    return check


def _lang(v: Any):
    return v if isinstance(v, str) and _LANG.fullmatch(v) else None


def _one_of(allowed: tuple[str, ...]):
    """정해진 값만 받는다 — CSS 값을 그대로 저장하지 않는다 (FR-155)."""
    def check(v: Any):
        return v if isinstance(v, str) and v in allowed else None
    return check


def _image_align(v: Any):
    return v if isinstance(v, str) and v in IMAGE_ALIGNS else None


def _border_color(v: Any):
    return v if isinstance(v, str) and v in IMAGE_BORDER_COLORS else None


def _border_width(v: Any):
    return v if isinstance(v, int) and not isinstance(v, bool) and v in IMAGE_BORDER_WIDTHS else None


def _true(v: Any):
    """켬만 저장한다 — 꺼짐은 속성이 없는 것과 같다."""
    return True if v is True else None


def _callout_kind(v: Any):
    return v if v in CALLOUT_KINDS else None


def _colwidth(v: Any):
    if isinstance(v, list) and len(v) <= 64 and all(isinstance(x, int) and 0 < x < 10000 for x in v):
        return v
    return None


def _web_href(v: Any) -> str | None:
    """http · https 만 (링크 카드 — 위키 내부 경로는 카드로 만들지 않는다)."""
    h = _safe_href(v)
    return h if h and h.lower().startswith(("http://", "https://")) else None


def _image_src(v: Any):
    return v if isinstance(v, str) and _IMAGE_SRC.fullmatch(v) else None


_PLAIN_HOST = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)+")


def _external_image(v: Any) -> str | None:
    """외부 이미지 주소 (FR-150). 보는 사람의 브라우저가 직접 불러오므로, 브라우저가 사내 주소로 요청하게 만드는 값을 막는다.
    https 만 · 계정 정보 없음 · 기본 포트만 · IP 주소와 내부용 이름(localhost, .local 등) 불가."""
    if not isinstance(v, str) or len(v) > EXTERNAL_IMAGE_URL_MAX or "\\" in v or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in v):
        return None
    try:
        u = urlsplit(v)
        port = u.port
    except ValueError:
        return None
    host = (u.hostname or "").lower().rstrip(".")
    if u.scheme.lower() != "https" or u.username is not None or u.password is not None or port not in (None, 443) or "." not in host:
        return None
    # 브라우저는 주소의 %인코딩을 풀고 전각 점(．) 같은 글자를 바꾼 뒤에 IP 인지 본다 — 127.0.0.%31 · 10.0.0．1 은 IP 다.
    # 그래서 바꿀 것이 없는 이름(영문 소문자 · 숫자 · '-' · '.')만 받는다. 한글 도메인은 xn-- 형태로 적는다 (보안 점검 F32)
    if not _PLAIN_HOST.fullmatch(host):
        return None
    last = host.rsplit(".", 1)[-1]
    # 마지막 칸이 숫자 · 16진수면 브라우저가 IP 로 해석한다 (예: 127.1, 0x7f.0.0.1)
    if last in _INTERNAL_TLDS or last.isdigit() or last.startswith("0x") or ":" in host:
        return None
    return v


def _file_src(v: Any):
    return v if isinstance(v, str) and _FILE_SRC.fullmatch(v) else None


def _any_image_src(v: Any):
    """본문 이미지 — 올린 파일(/api/images/…) 또는 외부 이미지 주소."""
    return _image_src(v) or _external_image(v)


def _map_query(v: Any):
    """지도 검색어 (장소 이름 · 주소 · '위도,경도'). 1~200자, 제어 문자 없음. 주소(URL)는 받지 않는다 — 화면이 만든다."""
    if not isinstance(v, str):
        return None
    q = v.strip()
    if not 0 < len(q) <= MAP_QUERY_MAX_CHARS or any(ord(c) < 32 or ord(c) == 127 for c in q):
        return None
    return q


def _target(v: Any):
    return v if v in ("_blank", None) else None


# 노드 → {속성: 검사 함수}. 검사 함수가 None 을 돌려주면 그 속성을 버린다.
NODES: dict[str, dict] = {
    "doc": {},
    "paragraph": {"textAlign": _one_of(TEXT_ALIGNS)},
    "text": {},
    "hardBreak": {},
    "horizontalRule": {},
    "heading": {"level": _int_in(1, 3), "textAlign": _one_of(TEXT_ALIGNS)},
    "bulletList": {},
    "orderedList": {"start": _int_in(0, 100000)},
    "listItem": {},
    "blockquote": {},
    "codeBlock": {"language": _lang},
    "table": {"borderless": _true},  # 테두리 없는 표 (FR-174)
    "tableRow": {},
    "tableHeader": {"colspan": _int_in(1, 64), "rowspan": _int_in(1, 1000), "colwidth": _colwidth},
    "tableCell": {"colspan": _int_in(1, 64), "rowspan": _int_in(1, 1000), "colwidth": _colwidth},
    # width: 가로 크기 조절 (px). 세로(height)는 저장하지 않는다 — 화면이 비율로 계산한다
    # caption: 이미지 아래 설명글 (평문, 서식 없음). 검색 대상에 들어간다
    "image": {"src": _any_image_src, "alt": _str_max(500), "title": _str_max(500), "width": _px(16, 4000),
              "caption": _str_max(IMAGE_CAPTION_MAX_CHARS),
              # 테두리 (FR-152). 정해진 색 이름 · 두께만 저장한다 — CSS 값은 받지 않는다
              "borderColor": _border_color, "borderWidth": _border_width,
              # 정렬 (FR-154). 없으면 화면이 가운데로 놓는다
              "imageAlign": _image_align},
    # 하위 페이지 목록 자리표시 (FR-21-1). 속성 · 내용 없음 — 목록은 화면이 그릴 때 트리에서 뽑는다
    "childPages": {},
    # 링크 미리보기 카드 (FR-144). 주소만 저장한다 — 제목 · 설명 · 이미지는 그릴 때 서버 캐시에서 가져온다
    "linkCard": {"href": _web_href},
    # 인라인 링크 — 글줄 안에 OG 제목으로 보인다 (FR-144-1). 주소만 저장한다
    "linkInline": {"href": _web_href},
    # 구글 지도 블록. 검색어 · 확대 수준만 저장한다 — 지도 주소(iframe src)는 화면이 고정된 형식으로 만든다.
    # image: 구글 지도가 안 보이는 망에서 올린 캡처 이미지 (/api/images/… 만). 있으면 지도 대신 이 이미지를 같은 카드에 보인다
    # address: 카드에 보이는 주소 (선택, 평문 — 검색어와 같은 규칙). 검색 대상에 들어간다
    "googleMap": {"q": _map_query, "zoom": _int_in(1, 21), "image": _image_src, "address": _map_query},
    # 첨부 파일 (2026-12-17). 이름 · 크기는 표시용 — 내려받을 때는 서버의 파일 기록(images 표)을 쓴다
    "fileAttachment": {"src": _file_src, "name": _str_max(200), "size": _int_in(0, 10 ** 12)},
    # 이미지 나란히 — 안에는 이미지만 (1 ~ IMAGE_ROW_MAX 장). 폭이 모자라면 화면이 다음 줄로 넘긴다
    "imageRow": {},
    # 메모 블록 (FR-151). 종류만 저장한다 — 이름표 · 색은 화면이 고정된 표에서 정한다
    "callout": {"kind": _callout_kind},
}
MARKS: dict[str, dict] = {
    "bold": {},
    "italic": {},
    "underline": {},
    "strike": {},
    "code": {},
    "link": {"href": _safe_href, "target": _target},
    # 글자색 · 크기 · 형광펜 (FR-155)
    "textStyle": {"color": _one_of(TEXT_COLORS), "fontSize": _one_of(FONT_SIZES)},
    "highlight": {"color": _one_of(HIGHLIGHT_COLORS)},
}
REQUIRED = {"heading": "level", "image": "src", "fileAttachment": "src", "link": "href", "linkCard": "href", "linkInline": "href", "googleMap": "q", "callout": "kind"}


def _reject(text: str, /, **params) -> ApiError:
    """text 는 한국어 원문 ({이름} 자리 + params) — 번역의 열쇠 (i18n.py)"""
    return ApiError(400, "INVALID_BODY", "본문 형식이 올바르지 않습니다: {detail}", params={"detail": Msg(text, **params)})


def _clean_attrs(kind: str, spec: dict, attrs: Any) -> dict | None:
    if attrs is None:
        attrs = {}
    if not isinstance(attrs, dict):
        raise _reject("{kind} 속성", kind=kind)
    out = {}
    for key, check in spec.items():
        if key in attrs and attrs[key] is not None:
            v = check(attrs[key])
            if v is not None:
                out[key] = v
    req = REQUIRED.get(kind)
    if req and req not in out:
        raise _reject("{kind}.{req} 값이 허용되지 않습니다", kind=kind, req=req)
    return out or None


def _clean(node: Any, depth: int, texts: list[str]) -> dict:
    if depth > BODY_MAX_DEPTH:
        raise _reject("너무 깊습니다")
    if not isinstance(node, dict) or not isinstance(node.get("type"), str):
        raise _reject("노드")
    kind = node["type"]
    if kind not in NODES:
        raise _reject("허용되지 않은 요소 {kind}", kind=repr(kind))
    out: dict = {"type": kind}
    attrs = _clean_attrs(kind, NODES[kind], node.get("attrs"))
    if kind == "image" and attrs and "borderColor" not in attrs:
        attrs.pop("borderWidth", None)  # 색 없는 두께는 뜻이 없다
    if attrs:
        out["attrs"] = attrs

    if kind == "text":
        text = node.get("text")
        if not isinstance(text, str) or text == "":
            raise _reject("text")
        out["text"] = text
        texts.append(text)
        marks = node.get("marks")
        if marks is not None:
            if not isinstance(marks, list):
                raise _reject("marks")
            clean_marks = []
            for m in marks:
                if not isinstance(m, dict) or m.get("type") not in MARKS:
                    raise _reject("허용되지 않은 서식 {mark}", mark=m.get("type") if isinstance(m, dict) else repr(m))
                cm: dict = {"type": m["type"]}
                ma = _clean_attrs(m["type"], MARKS[m["type"]], m.get("attrs"))
                if ma:
                    cm["attrs"] = ma
                elif m["type"] in ("textStyle", "highlight"):
                    continue  # 허용된 값이 하나도 없으면 서식 자체를 뺀다 (붙여넣은 임의의 색 등)
                clean_marks.append(cm)
            if clean_marks:
                out["marks"] = clean_marks
        return out

    content = node.get("content")
    if kind == "imageRow" and not (
        isinstance(content, list) and 0 < len(content) <= IMAGE_ROW_MAX
        and all(isinstance(c, dict) and c.get("type") == "image" for c in content)
    ):
        raise _reject("imageRow 에는 이미지 1~{max}장만 넣을 수 있습니다", max=IMAGE_ROW_MAX)
    if kind == "callout" and not (
        isinstance(content, list) and content
        and all(isinstance(c, dict) and c.get("type") in CALLOUT_CHILDREN for c in content)
    ):
        raise _reject("callout 안에 넣을 수 없는 요소가 있습니다")
    if content is not None:
        if not isinstance(content, list):
            raise _reject("content")
        out["content"] = [_clean(c, depth + 1, texts) for c in content]
    if kind in ("paragraph", "heading", "codeBlock", "listItem", "tableCell", "tableHeader", "blockquote"):
        texts.append("\n")
    if kind == "image" and attrs and attrs.get("alt"):
        texts.append(attrs["alt"])
    if kind in ("linkCard", "linkInline") and attrs and attrs.get("href"):
        texts.append(attrs["href"])
    if kind == "image" and attrs and attrs.get("caption"):
        texts.append(attrs["caption"])
    if kind == "googleMap" and attrs and attrs.get("q"):
        texts.append(attrs["q"])
    if kind == "googleMap" and attrs and attrs.get("address"):
        texts.append(attrs["address"])
    if kind == "fileAttachment" and attrs and attrs.get("name"):
        texts.append(attrs["name"])
    return out


def clean_body(body: Any) -> tuple[dict, str, str]:
    """검사 · 정리한 본문, 그 JSON 문자열, 검색용 평문을 돌려준다."""
    if not isinstance(body, dict) or body.get("type") != "doc":
        raise _reject("최상위는 doc 이어야 합니다")
    texts: list[str] = []
    cleaned = _clean(body, 0, texts)
    raw = json.dumps(cleaned, ensure_ascii=False, separators=(",", ":"))
    if len(raw.encode("utf-8")) > BODY_MAX_BYTES:
        raise ApiError(413, "BODY_TOO_LARGE", "본문이 너무 큽니다.")
    plain = _squeeze_newlines(" ".join(texts)).strip()
    return cleaned, raw, plain


def _squeeze_newlines(s: str) -> str:
    """줄바꿈 앞의 공백 · 탭과 뒤의 모든 공백(빈 줄 포함)을 지워 줄바꿈 하나로 — re.sub(r"[ \\t]*\\n\\s*", "\\n", s) 와 결과가 같다.

    정규식으로 하면 줄바꿈 없이 이어진 긴 공백에서 자리마다 되짚어 O(N²) 이 된다 — 공백 20만 자에 수십 초,
    그동안 GIL 을 잡아 서버 전체가 멈춘다 (보안 점검 F3, 2026-12-08). 줄 단위 strip 은 C 에서 한 번씩만 훑는다.
    """
    parts = s.split("\n")
    if len(parts) == 1:
        return s
    out = [parts[0].rstrip(" \t")]
    last = len(parts) - 1
    for n in range(1, last + 1):
        p = parts[n].lstrip()  # 앞 줄바꿈 뒤의 공백 (\s — str.isspace 와 같은 묶음)
        if not p and n < last:
            continue  # 공백뿐인 줄은 앞 줄바꿈에 붙어 사라진다
        out.append(p if n == last else p.rstrip(" \t"))
    return "\n".join(out)


def external_image_srcs(body: dict) -> set[str]:
    """본문이 가리키는 외부 이미지 주소들 (FR-150-1)."""
    found: set[str] = set()

    def walk(n: dict) -> None:
        if n.get("type") == "image":
            src = (n.get("attrs") or {}).get("src", "")
            if not _IMAGE_SRC.fullmatch(src):
                found.add(src)
        for c in n.get("content", []) or []:
            walk(c)

    walk(body)
    return found


def image_names(body: dict) -> set[str]:
    """본문이 가리키는 이미지 파일 이름들."""
    found: set[str] = set()

    def walk(n: dict) -> None:
        if n.get("type") == "image":
            src = (n.get("attrs") or {}).get("src", "")
            if _IMAGE_SRC.fullmatch(src):  # 외부 이미지는 이 서버의 파일이 아니다
                found.add(src.rsplit("/", 1)[-1])
        if n.get("type") == "googleMap" and (n.get("attrs") or {}).get("image"):
            found.add(n["attrs"]["image"].rsplit("/", 1)[-1])  # 지도 캡처 이미지도 본문 이미지다
        if n.get("type") == "fileAttachment" and _FILE_SRC.fullmatch((n.get("attrs") or {}).get("src", "")):
            found.add(n["attrs"]["src"].rsplit("/", 1)[-1])  # 첨부 파일도 같은 표(images)의 파일이다
        for c in n.get("content", []) or []:
            walk(c)

    walk(body)
    return found
