"""스페이스 레이블 · 소유자 (FR-139)."""

from __future__ import annotations

import io
import zipfile

from app import project_labels
from app.db import connect
from app.policy import PROJECT_LABEL_MAX_COUNT, PROJECT_LABEL_MAX_LENGTH
from tests.helpers import export_bytes, login, new_page, run_import, setup_with_member


def test_labels_admin_only_normalized_and_audited(env):
    client, _, settings = setup_with_member(env)
    r = client.put("/api/projects/1/labels", json={"labels": [" 운영 ", "Guide", "guide", "운영"]})
    assert r.status_code == 200, r.text
    assert r.json()["labels"] == ["guide", "운영"]
    assert client.get("/api/projects").json()["projects"][0]["labels"] == ["guide", "운영"]
    assert client.put("/api/projects/1/labels", json={"labels": ["두 낱말"]}).json()["code"] == "INVALID_LABEL"
    assert client.put("/api/projects/1/labels", json={"labels": ["x" * (PROJECT_LABEL_MAX_LENGTH + 1)]}).status_code == 400
    many = [f"l{i}" for i in range(PROJECT_LABEL_MAX_COUNT + 1)]
    assert client.put("/api/projects/1/labels", json={"labels": many}).json()["code"] == "TOO_MANY_LABELS"
    conn = connect(settings.db_path)
    row = conn.execute("SELECT detail_json FROM audit_logs WHERE action = 'project.labels'").fetchall()
    conn.close()
    assert len(row) == 1
    login(client, "kim")
    assert client.put("/api/projects/1/labels", json={"labels": []}).status_code == 403
    assert client.get("/api/projects/1").json()["labels"] == ["guide", "운영"]  # 읽기는 모두
    login(client, "chief")
    assert client.put("/api/projects/1/labels", json={"labels": []}).json()["labels"] == []


def test_owner_is_creator(env):
    client, _, _ = setup_with_member(env)
    pid = client.post("/api/projects", json={"name": "새 곳"}).json()["id"]
    owner = client.get(f"/api/projects/{pid}").json()["owner"]
    assert owner["name"] == "관리자" and owner["deleted"] is False


def test_labels_travel_with_export_and_lenient():
    assert project_labels.lenient(["ok", "두 낱말", 3, "OK", "x" * 99]) == ["ok"]
    assert project_labels.lenient(None) == []


def test_labels_in_export(env):
    client, _, _ = setup_with_member(env)
    pid = client.post("/api/projects", json={"name": "원본"}).json()["id"]
    client.put(f"/api/projects/{pid}/labels", json={"labels": ["보험", "상품"]})
    new_page(client, "가", project_id=pid)
    data = export_bytes(client, pid)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        folder = next(n.split("/")[1] for n in z.namelist() if n.endswith("/manifest.json"))
    r = run_import(client, [{"folder": folder, "mode": "new", "name": "사본"}], archive=data)
    assert r.status_code == 200, r.text
    got = r.json()["projects"][0]["project_id"]
    assert client.get(f"/api/projects/{got}").json()["labels"] == ["보험", "상품"]


def test_labels_bounded_and_permission_first(env):  # 보안 점검 F7
    import time
    from app.errors import ApiError
    from app.policy import PROJECT_LABEL_INPUT_MAX
    client, _, _ = setup_with_member(env)
    login(client, "kim")  # 관리자가 아니면 목록 내용과 상관없이 403
    assert client.put("/api/projects/1/labels", json={"labels": ["두 낱말"]}).status_code == 403
    login(client, "chief")
    many = [f"l{i}" for i in range(PROJECT_LABEL_INPUT_MAX + 1)]
    assert client.put("/api/projects/1/labels", json={"labels": many}).status_code == 400  # 요청 모양에서 거절
    dup = ["같음"] * PROJECT_LABEL_INPUT_MAX  # 중복은 상한 안이면 하나로
    assert client.put("/api/projects/1/labels", json={"labels": dup}).json()["labels"] == ["같음"]
    huge = [f"a{i:06d}" for i in range(200_000)]  # 예전에는 2만 개에 0.87초 — O(N²) (2026-12-08 실측)
    start = time.perf_counter()
    try:
        project_labels.check(huge)
        raise AssertionError("거절해야 한다")
    except ApiError as e:
        assert e.code == "TOO_MANY_LABELS"
    assert time.perf_counter() - start < 2
