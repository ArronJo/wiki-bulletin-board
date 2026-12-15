"""암호 목록(app/crypto_inventory.py)으로 CycloneDX CBOM 을 만든다. 빌드 때 frontend/scripts/oss-info.mjs 가 부른다.

사용: backend/.venv-build/bin/python -I backend/tools/make_cbom.py <출력 파일>
파일 형식은 직접 쓰지 않고 cyclonedx-python-lib 로 만든 뒤 CycloneDX 스키마로 검사한다 (검사 실패면 종료코드 1).
사용처마다 지금 코드의 줄 번호를 찾아 넣는다(evidence.occurrences) — 목록이 코드와 어긋나면 tests/test_crypto_inventory.py 가 먼저 막는다.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from cyclonedx.model import Property
from cyclonedx.model.bom import Bom
from cyclonedx.model.bom_ref import BomRef
from cyclonedx.model.component import Component, ComponentType
from cyclonedx.model.component_evidence import ComponentEvidence, Occurrence
from cyclonedx.model.crypto import (
    AlgorithmProperties,
    CryptoAssetType,
    CryptoFunction,
    CryptoPrimitive,
    CryptoProperties,
    ProtocolProperties,
    ProtocolPropertiesType,
)
from cyclonedx.output.json import JsonV1Dot6
from cyclonedx.schema import SchemaVersion
from cyclonedx.validation.json import JsonStrictValidator

ROOT = Path(__file__).resolve().parents[2]
PQC_SOURCE = ""


def load_inventory():
    # app 패키지 전체(FastAPI 등)를 들이지 않고 목록 파일만 읽는다 — 빌드 가상환경에는 운영 패키지가 없다
    spec = importlib.util.spec_from_file_location("crypto_inventory", ROOT / "backend/app/crypto_inventory.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    global PQC_SOURCE
    PQC_SOURCE = mod.PQC_SOURCE
    return mod.INVENTORY


def occurrences(uses):
    out = []
    for path, text in uses:
        lines = (ROOT / path).read_text(encoding="utf-8").splitlines()
        line = next((n for n, s in enumerate(lines, 1) if text in s), None)
        if line is None:
            raise SystemExit(f"[cbom] 목록의 사용처가 코드에 없다: {path} — {text!r} (tests/test_crypto_inventory.py)")
        out.append(Occurrence(location=path, line=line, additional_context=text))
    return out


def component(e) -> Component:
    if e["asset"] == "protocol":
        crypto = CryptoProperties(
            asset_type=CryptoAssetType.PROTOCOL,
            protocol_properties=ProtocolProperties(
                type=ProtocolPropertiesType[e["protocol"].upper()],
                version=", ".join(e["versions"]),
                crypto_refs=[BomRef(f"crypto:{r}") for r in ("x25519mlkem768", "ecdh-classical", "rsa-2048-sha256")],
            ),
        )
    else:
        crypto = CryptoProperties(
            asset_type=CryptoAssetType.ALGORITHM,
            algorithm_properties=AlgorithmProperties(
                primitive=CryptoPrimitive[e["primitive"].upper().replace("-", "_")],
                crypto_functions=[CryptoFunction[f.upper()] for f in e["functions"]],
                nist_quantum_security_level=e.get("pqc_level"),  # 0 = 양자 공격에 취약. 판정하지 않은 항목은 비운다
            ),
        )
    return Component(
        type=ComponentType.CRYPTOGRAPHIC_ASSET,
        name=e["name"],
        bom_ref=f"crypto:{e['id']}",
        description=e["purpose"],
        crypto_properties=crypto,
        evidence=ComponentEvidence(occurrences=occurrences(e["uses"])),
        properties=[
            Property(name="wiki:implementation", value=e["implementation"]),
            Property(name="wiki:pqc", value=e["pqc"][0]),
            Property(name="wiki:pqc-basis", value=f"{PQC_SOURCE} — {e['pqc'][1]}"),
            # 영어 화면용 문구 (도움말이 화면 언어가 en 일 때 쓴다). name 은 한글이 있을 때만 따로 둔다
            Property(name="wiki:name-en", value=e.get("name_en") or e["name"]),
            Property(name="wiki:purpose-en", value=e["purpose_en"]),
            Property(name="wiki:implementation-en", value=e["implementation_en"]),
            Property(name="wiki:pqc-basis-en", value=f"{PQC_SOURCE} — {e['pqc_basis_en']}"),
        ],
    )


def main(out: Path) -> None:
    bom = Bom(components=[component(e) for e in load_inventory()])
    bom.metadata.properties.add(Property(name="wiki:source", value="declared — backend/app/crypto_inventory.py (도구 자동 탐지 아님)"))
    text = JsonV1Dot6(bom).output_as_string(indent=2)
    errors = JsonStrictValidator(SchemaVersion.V1_6).validate_str(text)
    if errors:
        raise SystemExit(f"[cbom] CycloneDX 스키마 검사 실패: {errors}")
    out.write_text(text, encoding="utf-8")
    print(f"[cbom] {len(bom.components)} assets → {out}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("사용: make_cbom.py <출력 파일>")
    main(Path(sys.argv[1]))
