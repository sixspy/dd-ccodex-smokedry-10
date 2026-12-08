"""smokedry-10 争用失败测：互斥牌只放一路，两套处置不得都写上。

两路同时一笔停熏、一笔摘除，正确性口径把越带处置收成单选。
"""

import threading

from backend.smokehouse.db import connect

RUN = "R-2401"
PATH = "/api/smoke/choices/density-band"


def test_concurrent_stop_and_pull_exactly_one_lands(authed):
    client, headers = authed
    barrier = threading.Barrier(2)
    results = {}

    def fire(name, body):
        barrier.wait(timeout=10)
        results[name] = client.post(PATH, json={"run_code": RUN, **body}, headers=headers)

    threads = [
        threading.Thread(target=fire, args=("stop", {"choice": "整房停熏"})),
        threading.Thread(target=fire, args=("pull", {"choice": "单杆摘除", "rod_no": "R1C1"})),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert set(results) == {"stop", "pull"}

    codes = sorted(response.status_code for response in results.values())
    assert codes == [200, 409]
    winner = next(response for response in results.values() if response.status_code == 200)
    assert winner.json()["wrote"] is True

    detail = client.get(f"/api/smoke/kiln-runs/{RUN}", headers=headers).json()
    rods = client.get(f"/api/smoke/kiln-runs/{RUN}/hang-rods", headers=headers).json()
    by_no = {cell["rod_no"]: cell for cell in rods["cells"]}
    shadows = client.get(
        "/api/smoke/shadow-isolates", params={"run_code": RUN}, headers=headers
    ).json()

    stopped = detail["phase"] == "停熏"
    pulled = len(shadows) == 1
    assert stopped != pulled
    if stopped:
        assert by_no["R1C1"]["occupied"] is True
        assert by_no["R1C1"]["stop_marked"] is True
    else:
        assert detail["phase"] == "一段熏"
        assert by_no["R1C1"]["occupied"] is False
        assert all(not cell["stop_marked"] for cell in rods["cells"])

    conn = connect()
    try:
        row = conn.execute(
            "SELECT COUNT(*) FROM band_dispositions WHERE run_code = ?", (RUN,)
        ).fetchone()
        assert row[0] == 1
    finally:
        conn.close()


def test_third_way_red_line_refused(authed):
    """不许第三种只在曲线上画一条红线、阶段和挂杆都不改的做法。"""
    client, headers = authed
    response = client.post(PATH, json={"run_code": RUN, "choice": "画红线"}, headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "rejected"
    assert body["wrote"] is False
    assert body["observation"]["accepted_choice"] is False

    detail = client.get(f"/api/smoke/kiln-runs/{RUN}", headers=headers).json()
    assert detail["phase"] == "一段熏"
    curves = client.get(f"/api/smoke/kiln-runs/{RUN}/curves", headers=headers).json()
    assert len(curves["points"]) == 14
    rods = client.get(f"/api/smoke/kiln-runs/{RUN}/hang-rods", headers=headers).json()
    assert all(not cell["stop_marked"] for cell in rods["cells"])
    assert rods["occupied_count"] == 11
