"""암호 목록(app/crypto_inventory.py)이 코드와 맞는가 — CBOM 이 실제와 어긋나지 않게 (D-30)."""

from __future__ import annotations

import re
from pathlib import Path

from app.crypto_inventory import CALL_PATTERNS, INVENTORY, SCAN_FILES

ROOT = Path(__file__).resolve().parents[2]
SELF = "backend/app/crypto_inventory.py"


def _uses() -> list[tuple[str, str, str]]:
    return [(e["id"], path, text) for e in INVENTORY for path, text in e["uses"]]


def test_every_declared_use_exists_in_code():
    missing = [(i, p, t) for i, p, t in _uses() if t not in (ROOT / p).read_text(encoding="utf-8")]
    assert not missing, f"목록에 있는데 코드에 없다 (코드가 바뀌었으면 목록을 고친다): {missing}"


def test_every_crypto_call_in_code_is_declared():
    declared: dict[str, list[str]] = {}
    for _, p, t in _uses():
        declared.setdefault(p, []).append(t)
    pattern = re.compile("|".join(CALL_PATTERNS))
    undeclared = []
    for glob in SCAN_FILES:
        for f in sorted(ROOT.glob(glob)):
            rel = f.relative_to(ROOT).as_posix()
            if rel == SELF:
                continue
            for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if pattern.search(line) and not any(t in line for t in declared.get(rel, [])):
                    undeclared.append(f"{rel}:{n}: {line.strip()}")
    assert not undeclared, "코드의 암호 호출이 목록(app/crypto_inventory.py)에 없다:\n" + "\n".join(undeclared)


def test_scan_actually_finds_calls():
    # 패턴이 틀려 아무것도 못 찾으면 위 시험이 늘 통과한다 — 그러지 않게 확인
    pattern = re.compile("|".join(CALL_PATTERNS))
    hits = sum(
        1
        for glob in SCAN_FILES
        for f in ROOT.glob(glob)
        if f.relative_to(ROOT).as_posix() != SELF
        for line in f.read_text(encoding="utf-8").splitlines()
        if pattern.search(line)
    )
    assert hits >= len({(p, t) for _, p, t in _uses()})  # 여러 항목이 같은 줄을 가리킬 수 있다 (TLS 설정 줄)


def test_entries_are_well_formed():
    ids = [e["id"] for e in INVENTORY]
    assert len(ids) == len(set(ids))
    for e in INVENTORY:
        assert e["asset"] in ("algorithm", "protocol") and e["uses"] and e["purpose"] and e["implementation"]
        status, basis = e["pqc"]  # 양자내성 판정과 근거가 빠지지 않게
        assert status in ("vulnerable", "ok", "out-of-scope") and basis
        assert (status == "vulnerable") == (e.get("pqc_level") == 0)
        if e["asset"] == "protocol":  # 프로토콜은 빨갛게 하지 않는다 — 판정은 구성 알고리즘 줄에서
            assert status != "vulnerable"


def test_every_entry_has_english_text():
    # 영어 화면에서 한글이 보이지 않게 — 영어 문구가 비지 않았고 한글이 섞이지 않았는가
    hangul = re.compile("[가-힣]")
    for e in INVENTORY:
        for key in ("purpose_en", "implementation_en", "pqc_basis_en"):
            assert isinstance(e.get(key), str) and e[key].strip(), f"{e['id']}: {key} 가 없다"
            assert not hangul.search(e[key]), f"{e['id']}: {key} 에 한글이 있다"
        name_en = e.get("name_en") or e["name"]  # 이름에 한글이 없으면 name_en 을 두지 않아도 된다
        assert not hangul.search(name_en), f"{e['id']}: 이름에 한글이 있어 name_en 이 필요하다"
