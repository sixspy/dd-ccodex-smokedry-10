"""smokedry-10 失败测甲：整房停熏要整笔落进房次册正式区。

夹具：种子房次 R-2401 烟密度带顶 26，曲线里出现过 27 和 28，杆 R1C1 仍挂着 坯-A。
甲路径把阶段改写、曲线停记、挂杆停熏标记用同事务整笔落下，否则整笔撤销。
"""

from fastapi.testclient import TestClient

from backend.smokehouse.db import connect

RUN = "R-2401"
PATH = "/api/smoke/choices/density-band"


def _choose(client, headers, **body):
    payload = {"run_code": RUN}
    payload.update(body)
    return client.post(PATH, json=payload, headers=headers)


def _run_row():
    conn = connect()
    try:
        row = conn.execute(
            "SELECT phase, ended_at FROM kiln_runs WHERE run_code = ?", (RUN,)
        ).fetchone()
        return dict(row)
    finally:
        conn.close()


def _table_counts():
    conn = connect()
    try:
        def count(sql):
            return conn.execute(sql, (RUN,)).fetchone()[0]

        return {
            "dispositions": count("SELECT COUNT(*) FROM band_dispositions WHERE run_code = ?"),
            "stop_marks": count("SELECT COUNT(*) FROM rod_stop_marks WHERE run_code = ?"),
            "shadows": count("SELECT COUNT(*) FROM shadow_isolates WHERE run_code = ?"),
            "hangs": count("SELECT COUNT(*) FROM rod_hangs WHERE run_code = ?"),
            "points": count("SELECT COUNT(*) FROM curve_points WHERE run_code = ?"),
        }
    finally:
        conn.close()


def test_fixture_seeded_over_band(authed):
    """复现夹具：带顶 26，曲线见过 27 和 28，R1C1 仍挂 坯-A，名册里有越带空桩。"""
    client, headers = authed
    cuts = client.get("/api/smoke/cuts", headers=headers).json()["cuts"]
    band = next(item for item in cuts if item["cut"] == 10)
    assert band["title"] == "烟密度越带须整房停熏或单杆摘除择一"
    assert band["path"] == PATH

    detail = client.get(f"/api/smoke/kiln-runs/{RUN}", headers=headers).json()
    assert detail["phase"] == "一段熏"
    assert detail["ended_at"] is None

    curves = client.get(f"/api/smoke/kiln-runs/{RUN}/curves", headers=headers).json()
    assert curves["target_density"] == {"lo": 16, "hi": 26}
    densities = [point["density"] for point in curves["points"]]
    assert 27 in densities and 28 in densities
    assert curves["density_band"]["越带"] == 2

    rods = client.get(f"/api/smoke/kiln-runs/{RUN}/hang-rods", headers=headers).json()
    by_no = {cell["rod_no"]: cell for cell in rods["cells"]}
    assert by_no["R1C1"]["occupied"] is True
    assert by_no["R1C1"]["lots"] == ["坯-A"]
    assert rods["occupied_count"] == 11


def test_room_stop_lands_formal_zone(authed):
    """越带之后房次册正式区不得再写一段熏未停：阶段、停记、杆标记同笔落下。"""
    client, headers = authed
    before = _table_counts()

    response = _choose(client, headers, choice="整房停熏")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "applied"
    assert body["wrote"] is True
    assert body["result"]["phase"] == "停熏"
    assert body["result"]["decided_on"] == "2026-04-11"

    detail = client.get(f"/api/smoke/kiln-runs/{RUN}", headers=headers).json()
    assert detail["phase"] == "停熏"
    assert detail["ended_at"] == "2026-04-11T09:40:00"
    assert detail["band_disposition"]["choice"] == "整房停熏"
    rail = {step["name"]: step["state"] for step in detail["phase_rail"]}
    assert rail["停熏"] == "当段"
    assert rail["一段熏"] == "已过"

    curves = client.get(f"/api/smoke/kiln-runs/{RUN}/curves", headers=headers).json()
    assert curves["halted"] is True
    assert len(curves["points"]) == 14
    assert curves["band_disposition"]["choice"] == "整房停熏"
    assert curves["over_band"]["count"] == 2
    assert [point["density"] for point in curves["over_band"]["points"]] == [27, 28]

    rods = client.get(f"/api/smoke/kiln-runs/{RUN}/hang-rods", headers=headers).json()
    marked = [cell["rod_no"] for cell in rods["cells"] if cell["stop_marked"]]
    assert len(marked) == 11
    assert rods["occupied_count"] == 11
    r1c1 = next(cell for cell in rods["cells"] if cell["rod_no"] == "R1C1")
    assert "停熏" in r1c1["caption"]

    after = _table_counts()
    assert after["dispositions"] == before["dispositions"] + 1
    assert after["stop_marks"] == before["stop_marks"] + 11
    assert after["shadows"] == before["shadows"]
    assert after["hangs"] == before["hangs"]
    assert after["points"] == before["points"]


def test_room_stop_rolls_back_whole_transaction(authed, monkeypatch):
    """挂杆停熏标记写不下去时，阶段改写和互斥牌跟着整笔撤销。"""
    client, headers = authed

    def boom(*_args, **_kwargs):
        raise RuntimeError("挂杆册落笔失败")

    monkeypatch.setattr("backend.smokehouse.dispositions.mark_rod_stop", boom)
    fragile = TestClient(client.app, raise_server_exceptions=False)
    response = fragile.post(PATH, json={"run_code": RUN, "choice": "整房停熏"}, headers=headers)
    assert response.status_code == 500

    assert _run_row() == {"phase": "一段熏", "ended_at": None}
    counts = _table_counts()
    assert counts["dispositions"] == 0
    assert counts["stop_marks"] == 0


def test_same_day_second_choice_refused(authed):
    """当日越带处置选定后不许改口，两路不得混用。"""
    client, headers = authed
    first = _choose(client, headers, choice="整房停熏")
    assert first.json()["wrote"] is True

    second = _choose(client, headers, choice="单杆摘除", rod_no="R1C1")
    assert second.status_code == 409
    assert "不许改口" in second.json()["detail"]

    detail = client.get(f"/api/smoke/kiln-runs/{RUN}", headers=headers).json()
    assert detail["phase"] == "停熏"
    rods = client.get(f"/api/smoke/kiln-runs/{RUN}/hang-rods", headers=headers).json()
    r1c1 = next(cell for cell in rods["cells"] if cell["rod_no"] == "R1C1")
    assert r1c1["occupied"] is True
    counts = _table_counts()
    assert counts["dispositions"] == 1
    assert counts["shadows"] == 0


def test_room_stop_needs_hanging_rods(authed):
    """主链路联查挂杆册：册上空桩，整房停熏停笔。"""
    client, headers = authed
    conn = connect()
    try:
        conn.execute("DELETE FROM rod_hangs WHERE run_code = ?", (RUN,))
        conn.commit()
    finally:
        conn.close()

    response = _choose(client, headers, choice="整房停熏")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "rejected"
    assert body["wrote"] is False
    assert "空桩" in body["observation"]["text"]
    assert _run_row() == {"phase": "一段熏", "ended_at": None}
    assert _table_counts()["dispositions"] == 0
