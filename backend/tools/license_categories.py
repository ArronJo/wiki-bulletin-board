"""SPDX 라이선스 식별자 → ScanCode LicenseDB 분류(category). 빌드 때 frontend/scripts/oss-info.mjs 가 부른다.

사용: echo '["MIT","LGPL-3.0-or-later"]' | backend/.venv-build/bin/python -I backend/tools/license_categories.py
출력: {"MIT": {"category": "Permissive", "key": "mit"}, ...}  — DB 에 없으면 category 가 null

분류는 직접 정하지 않는다 — license-expression 패키지에 들어 있는 ScanCode LicenseDB 색인을 읽는다.
분류의 뜻: https://scancode-licensedb.aboutcode.org/help.html
"""

from __future__ import annotations

import json
import sys
from importlib import resources


def main() -> None:
    ids = json.load(sys.stdin)
    index = json.loads(resources.files("license_expression").joinpath("data/scancode-licensedb-index.json").read_text(encoding="utf-8"))
    by_spdx: dict[str, dict] = {}
    for e in index:
        for k in [e.get("spdx_license_key"), *(e.get("other_spdx_license_keys") or [])]:
            if k:
                by_spdx.setdefault(k.lower(), e)
    out = {}
    for i in ids:
        e = by_spdx.get(i.lower())
        out[i] = {"category": e["category"], "key": e["license_key"]} if e else {"category": None, "key": None}
    json.dump(out, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
