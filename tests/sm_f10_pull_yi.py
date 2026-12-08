"""smokedry-10 失败测乙：单杆摘除进了匣，热力页不得再把这根杆画成还在熏。

乙路径只把越带那一根原子升正为影子摘除，升正前房次阶段仍停在一段熏，不另写整房停熏。
"""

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
        }
    finally:
        conn.close()


def test_single_rod_pull_shadowed_and_leaves_heat(authed):
    """摘除进了影子匣，挂杆册热力页同步把这根杆撤下，房次册不另写停熏。"""
    client, headers = authed
    response = _choose(client, headers, choice="单杆摘除", rod_no="R1C1")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "applied"
    assert body["wrote"] is True
    assert body["result"]["choice"] == "单杆摘除"
    assert body["result"]["phase"] == "一段熏"

    shadows = client.get(
        "/api/smoke/shadow-isolates", params={"run_code": RUN}, headers=headers
    ).json()
    assert len(shadows) == 1
    assert shadows[0]["rod_no"] == "R1C1"
    assert shadows[0]["blank_lot"] == "坯-A"
    assert "越带" in shadows[0]["reason"]

    rods = client.get(f"/api/smoke/kiln-runs/{RUN}/hang-rods", headers=headers).json()
    by_no = {cell["rod_no"]: cell for cell in rods["cells"]}
    assert by_no["R1C1"]["occupied"] is False
    assert by_no["R1C1"]["lots"] == []
    assert by_no["R1C1"]["heat"] == 6.0
    assert by_no["R1C1"]["stop_marked"] is False
    assert rods["occupied_count"] == 10

    detail = client.get(f"/api/smoke/kiln-runs/{RUN}", headers=headers).json()
    assert detail["phase"] == "一段熏"
    assert detail["ended_at"] is None
    assert detail["band_disposition"]["choice"] == "单杆摘除"
    assert detail["band_disposition"]["rod_no"] == "R1C1"

    curves = client.get(f"/api/smoke/kiln-runs/{RUN}/curves", headers=headers).json()
    assert curves["halted"] is False

    counts = _table_counts()
    assert counts["dispositions"] == 1
    assert counts["stop_marks"] == 0
    assert counts["shadows"] == 1
    assert counts["hangs"] == 10


def test_pull_empty_rod_halts(authed):
    """联查挂杆册：缺了越带空桩则停，空杆没有生坯可摘。"""
    client, headers = authed
    empty = _choose(client, headers, choice="单杆摘除", rod_no="R1C3")
    assert empty.status_code == 200
    body = empty.json()
    assert body["status"] == "rejected"
    assert body["wrote"] is False
    assert "空桩" in body["observation"]["text"]

    missing = _choose(client, headers, choice="单杆摘除")
    assert missing.json()["wrote"] is False

    unknown = _choose(client, headers, choice="单杆摘除", rod_no="R9C9")
    assert unknown.status_code == 404

    counts = _table_counts()
    assert counts["dispositions"] == 0
    assert counts["shadows"] == 0
    assert counts["hangs"] == 11
    assert _run_row() == {"phase": "一段熏", "ended_at": None}


def test_pull_then_stop_same_day_refused(authed):
    """摘除落笔后当日不得再改口整房停熏。"""
    client, headers = authed
    first = _choose(client, headers, choice="单杆摘除", rod_no="R1C1")
    assert first.json()["wrote"] is True

    second = _choose(client, headers, choice="整房停熏")
    assert second.status_code == 409
    assert "不许改口" in second.json()["detail"]

    detail = client.get(f"/api/smoke/kiln-runs/{RUN}", headers=headers).json()
    assert detail["phase"] == "一段熏"
    counts = _table_counts()
    assert counts["dispositions"] == 1
    assert counts["stop_marks"] == 0
