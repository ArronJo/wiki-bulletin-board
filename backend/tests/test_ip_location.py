"""IP 위치 데이터 — 넣기(초기화 후 새로 넣기 · 합치기) · 찾기 · 화면 API (FR-159-1 ~ 159-3)."""

from __future__ import annotations

import gzip
from datetime import datetime, timezone

import pytest

from app import ip_geo
from app.db import connect, migrate
from app.ip_location_load import LoadRejected, _sweep, load
from tests.helpers import login, setup_with_member, wait_job

AT = datetime(2026, 11, 24, tzinfo=timezone.utc)
FULL = """0.0.0.0,0.255.255.255,ZZ,ZZ,,,0,0
1.0.0.0,1.11.1.255,AS,KR,Seoul,"Mapo (Sangam-ro)",37.5,126.9
1.11.2.0,8.8.8.255,NA,US,California,"Mountain View",37.4,-122.0
8.8.9.0,255.255.255.255,EU,DE,Hesse,Frankfurt,50.1,8.6
::,2001:2d7:ffff:ffff:ffff:ffff:ffff:ffff,ZZ,ZZ,,,0,0
2001:2d8::,ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff,AS,KR,Seoul,"Seoul (Eulji-ro)",37.5,126.9
"""
# 일부 구간만 — 1.11.2.0 ~ 1.11.2.255 를 일본으로 (줄 순서가 섞여 있어도 받는다)
PART = """203.0.113.0,203.0.113.255,AS,JP,Tokyo,Chiyoda,0,0
1.11.2.0,1.11.2.255,AS,JP,Osaka,Kita,0,0
"""


def db(tmp_path):
    p = tmp_path / "w.sqlite3"
    migrate(p)
    return connect(p)


def write(tmp_path, text: str, name: str = "dbip-city-lite-2026-11.csv.gz"):
    f = tmp_path / name
    with gzip.open(f, "wt", encoding="utf-8") as g:
        g.write(text)
    return f


def where(conn, ip: str) -> str | None:
    return ip_geo.locate(ip, conn)["country"]


def test_sweep_cuts_boundaries():
    old = iter([(0, 1), (10, 2), (20, 3)])          # 0-9:1 · 10-19:2 · 20-99:3
    new = iter([(5, 12, 9), (30, 30, 3)])            # 5-12 → 9, 30 → 3 (같은 장소는 합친다)
    assert list(_sweep(old, new, 99, 0)) == [(0, 1), (5, 9), (13, 2), (20, 3)]
    assert list(_sweep(iter(()), iter([(5, 9, 7)]), 99, 0)) == [(0, 0), (5, 7), (10, 0)]  # 빈 곳은 미지정


def test_replace_and_locate(tmp_path):
    conn = db(tmp_path)
    assert ip_geo.locate("8.8.8.8", conn)["label"].startswith("위치 미확인")  # 넣기 전
    r = load(conn, write(tmp_path, FULL), AT, "tester")
    assert r["mode"] == "replace" and r["file_ranges"] == 6
    assert ip_geo.locate("1.11.1.200", conn)["city"] == "Mapo (Sangam-ro)"
    assert where(conn, "1.11.2.0") == "US"            # 구간 경계
    assert where(conn, "9.9.9.9") == "DE"
    assert ip_geo.locate("0.0.0.1", conn)["scope"] == "private"
    assert where(conn, "2001:2d8::1") == "KR"
    assert where(conn, "::ffff:1.2.3.4") == "KR"      # IPv4 를 담은 IPv6
    assert ip_geo.locate("10.0.0.1", conn)["scope"] == "private"  # 사설 주소는 표를 보지 않는다
    assert ip_geo.source(conn)["attribution"]["href"] == "https://db-ip.com"
    assert not conn.execute("SELECT name FROM sqlite_master WHERE name LIKE 'ip_stage%' OR name LIKE '%_new'").fetchall()


def test_replace_with_partial_file_leaves_rest_unknown(tmp_path):
    conn = db(tmp_path)
    load(conn, write(tmp_path, FULL), AT, "tester")
    load(conn, write(tmp_path, PART, "part.csv.gz"), AT, "tester", "replace")
    assert where(conn, "1.11.2.10") == "JP"
    assert where(conn, "8.8.8.8") is None             # 지금 데이터는 버렸다 — 파일에 없는 주소는 미확인


def test_merge_overwrites_only_file_ranges(tmp_path):
    conn = db(tmp_path)
    load(conn, write(tmp_path, FULL), AT, "tester")
    r = load(conn, write(tmp_path, PART, "part.csv.gz"), AT, "tester", "merge")
    assert r["mode"] == "merge"
    assert where(conn, "1.11.1.255") == "KR"          # 앞은 그대로
    assert ip_geo.locate("1.11.2.10", conn)["region"] == "Osaka"
    assert where(conn, "1.11.3.0") == "US"            # 잘린 뒤쪽은 원래 장소로 이어진다 (옛 경계가 새 구간을 먹지 않는다)
    assert ip_geo.locate("203.0.113.5", conn)["scope"] == "private"  # 문서용 대역 — 인터넷 주소가 아니라 표를 보지 않는다
    assert where(conn, "9.9.9.9") == "DE"
    assert where(conn, "2001:2d8::1") == "KR"         # 파일에 없는 IPv6 는 그대로


def test_merge_full_file_equals_replace(tmp_path):
    conn = db(tmp_path)
    load(conn, write(tmp_path, PART, "part.csv.gz"), AT, "tester")
    load(conn, write(tmp_path, FULL), AT, "tester", "merge")
    for ip in ("1.11.2.10", "8.8.8.8", "9.9.9.9", "2001:2d8::1"):
        assert where(conn, ip) == {"1.11.2.10": "US", "8.8.8.8": "US", "9.9.9.9": "DE", "2001:2d8::1": "KR"}[ip]


def test_merge_into_empty(tmp_path):
    conn = db(tmp_path)
    load(conn, write(tmp_path, PART), AT, "tester", "merge")
    assert where(conn, "1.11.2.10") == "JP" and where(conn, "8.8.8.8") is None


@pytest.mark.parametrize("bad, why", [
    (FULL + "1.11.1.0,1.11.3.0,AS,KR,Seoul,X,0,0\n", "겹칩니다"),
    (FULL.replace(",US,", ",USA,"), "나라 코드"),
    (FULL.replace("1.11.2.0,", "1.11.2,"), "IP 주소"),
    (FULL.replace("8.8.9.0,255.255.255.255", "255.255.255.255,8.8.9.0"), "구간이 올바르지"),
    ("", "하나도 없습니다"),
])
@pytest.mark.parametrize("mode", ["replace", "merge"])
def test_bad_file_keeps_current_data(tmp_path, bad, why, mode):
    conn = db(tmp_path)
    load(conn, write(tmp_path, FULL), AT, "tester")
    with pytest.raises(LoadRejected, match=why):
        load(conn, write(tmp_path, bad, "bad.csv.gz"), AT, "tester", mode)
    assert where(conn, "8.8.8.8") == "US"            # 지금 데이터는 그대로
    assert ip_geo.source(conn)["file"] == "dbip-city-lite-2026-11.csv.gz"
    assert not conn.execute("SELECT name FROM sqlite_master WHERE name LIKE 'ip_stage%' OR name LIKE '%_new'").fetchall()


def test_plain_csv_and_not_csv(tmp_path):
    conn = db(tmp_path)
    f = tmp_path / "x.csv"
    f.write_text(FULL, encoding="utf-8")
    assert load(conn, f, AT, None)["file_ranges"] == 6
    g = tmp_path / "x.bin"
    g.write_bytes(b"\x1f\x8b\x00garbage")
    with pytest.raises(LoadRejected, match="읽을 수 없습니다"):
        load(conn, g, AT, None)


# ---------- 화면 API ----------

def upload(client, text: str, mode: str, name: str = "dbip-city-lite-2026-11.csv.gz"):
    body = gzip.compress(text.encode())
    return client.post("/api/ip-location/upload", params={"mode": mode, "name": name}, content=body,
                       headers={"Content-Type": "application/octet-stream"})


def test_api_upload_view_lookup(env):
    client, _, settings = setup_with_member(env)
    d = client.get("/api/ip-location").json()
    assert d["source"] is None and d["can_upload"] is True and d["running_job"] is None
    r = upload(client, FULL, "replace")
    assert r.status_code == 200, r.text
    job = wait_job(client, r.json()["job_id"])
    assert job["state"] == "done", job
    r = upload(client, PART, "merge", "my-sites.csv")
    assert wait_job(client, r.json()["job_id"])["state"] == "done"

    login(client, "kim")  # 일반 사용자는 보기 · 찾기 · 올리기 모두 못 한다 (관리 메뉴로 옮김, 2026-11-30 요청자 지시)
    assert client.get("/api/ip-location").status_code == 403
    assert client.get("/api/ip-location/search", params={"q": "1.1.1.1"}).status_code == 403
    assert upload(client, FULL, "replace").status_code == 403
    login(client, "chief")
    d = client.get("/api/ip-location").json()
    assert d["can_upload"] is True and d["source"]["file"] == "my-sites.csv"
    assert sorted(c["country"] for c in d["countries"]) == ["DE", "JP", "KR", "US"]
    s = lambda **p: client.get("/api/ip-location/search", params=p).json()  # noqa: E731
    assert s(q=" 1.11.2.10 ")["ip"]["location"]["country"] == "JP"          # IP 주소면 주소 조회
    assert s(q="10.0.0.1")["ip"]["location"]["scope"] == "private"
    r = s(q="osa")                                                          # 지역 · 도시 이름 (대소문자 무시)
    assert r["ip"] is None and [x["region"] for x in r["regions"]] == ["Osaka"] and r["cities"] == []
    assert [x["city"] for x in s(q="mountain")["cities"]] == ["Mountain View"]
    assert [x["region"] for x in s(country="kr")["regions"]] == ["Seoul"]  # 나라 → 지역
    assert sorted(x["city"] for x in s(country="KR", region="Seoul")["cities"]) == ["Mapo (Sangam-ro)", "Seoul (Eulji-ro)"]
    assert s(q="%")["regions"] == [] and s(q="_")["cities"] == []           # LIKE 특수 문자는 글자 그대로
    assert s()["regions"] == [] and s()["cities"] == []
    conn = connect(settings.db_path)
    modes = [r[0] for r in conn.execute("SELECT json_extract(detail_json, '$.mode') FROM audit_logs WHERE action = 'ip_location.load' ORDER BY id")]
    assert modes == ["replace", "merge"]
    conn.close()
    client.cookies.clear()
    assert client.get("/api/ip-location").status_code == 401


def test_api_upload_rejects(env):
    client, _, settings = setup_with_member(env)
    assert upload(client, FULL, "update").status_code == 400            # 방식
    assert upload(client, FULL, "replace", "a.zip").status_code == 400  # 확장자
    r = upload(client, "garbage\n", "replace")
    job = wait_job(client, r.json()["job_id"])
    assert job["state"] == "failed" and "칸 수" in job["message"]
    conn = connect(settings.db_path)
    assert conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action = 'ip_location.load_rejected'").fetchone()[0] == 1
    conn.close()


def test_upload_is_primary_owner_only(env):
    """차단 판정에 쓰는 위치 데이터는 차단 설정과 같이 primary-owner 만 바꾼다 (F26)"""
    from tests.helpers import add_user, login
    client, _, settings = setup_with_member(env)
    add_user(settings, "boss", role="owner")
    login(client, "boss")
    assert client.get("/api/ip-location").json()["can_upload"] is False
    r = upload(client, FULL, "replace")
    assert r.status_code == 403 and r.json()["code"] == "PRIMARY_OWNER_ONLY"
