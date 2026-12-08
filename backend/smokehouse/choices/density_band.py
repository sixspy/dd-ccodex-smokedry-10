"""烟密度越带要在整房停熏和单杆摘除里择一，选定即落库。

甲路径整房停熏：阶段改写、曲线停记、挂杆停熏标记用同事务整笔落下，否则整笔撤销。
乙路径单杆摘除：只把越带那一根原子升正为影子摘除，房次阶段仍停在一段熏，不另写整房停熏。
互斥牌：当日越带处置选定后不许改口，两路不得混用；并发两路只有一笔能落。
主链路联查挂杆册，缺了越带空桩则停。
"""

import sqlite3

from backend.smokehouse import dispositions
from backend.smokehouse.curves import as_of, official_points, over_band_points
from backend.smokehouse.lookup import hangs_for, require_rod, require_run
from backend.smokehouse.vocab import CHOICE_BAND, PHASE_STOP

CUT_NO = 10
TITLE = "烟密度越带须整房停熏或单杆摘除择一"
PATH = "/api/smoke/choices/density-band"

REASON_PULL = "烟密度越带，单杆摘除升正"


class Conflict(Exception):
    """当日越带处置互斥牌撞车：已有一笔落库，不许改口。"""


def _observation(operator: str, choice: str, run: dict, overs: list[dict], rod_no: str | None, decided_on: str) -> dict:
    return {
        "operator": operator,
        "choice": choice,
        "accepted_choice": choice in CHOICE_BAND,
        "choices": list(CHOICE_BAND),
        "over_count": len(overs),
        "over_points": overs,
        "rod_no": rod_no,
        "decided_on": decided_on,
        "target_density_hi": run["target_density_hi"],
    }


def _rejected(text: str, observation: dict) -> dict:
    return {
        "status": "rejected",
        "cut": CUT_NO,
        "title": TITLE,
        "wrote": False,
        "observation": {"text": text, **observation},
    }


def _applied(text: str, observation: dict, result: dict) -> dict:
    return {
        "status": "applied",
        "cut": CUT_NO,
        "title": TITLE,
        "wrote": True,
        "observation": {"text": text, **observation},
        "result": result,
    }


def choose_density_band(conn, run_code: str, choice: str, rod_no: str | None, *, operator: str) -> dict:
    run = require_run(conn, run_code)
    points = official_points(conn, run_code)
    overs = over_band_points(points, run["target_density_lo"], run["target_density_hi"])
    hangs = hangs_for(conn, run_code)
    moment = as_of(conn, run_code, run["started_at"])
    decided_on = moment[:10]
    observation = _observation(operator, choice, run, overs, rod_no, decided_on)

    if choice not in CHOICE_BAND:
        text = f"越带只能在{'或'.join(CHOICE_BAND)}里择一，{choice}不是这两条"
        return _rejected(text, observation)
    if not overs:
        text = f"房次{run_code}烟密度没有越带点，{choice}没有对象可写"
        return _rejected(text, observation)
    existing = dispositions.disposition_for(conn, run_code)
    if existing is not None and existing["decided_on"] == decided_on:
        raise Conflict(
            f"房次{run_code}当日（{decided_on}）越带处置已选定{existing['choice']}，不许改口"
        )
    if choice == "单杆摘除":
        return _pull_rod(conn, run, rod_no, overs, hangs, moment, decided_on, observation)
    return _stop_room(conn, run, overs, hangs, moment, decided_on, observation)


def _stop_room(conn, run, overs, hangs, moment, decided_on, observation) -> dict:
    """整房停熏：阶段改写、曲线停记、挂杆停熏标记同事务整笔落下。"""
    run_code = run["run_code"]
    if not hangs:
        text = f"房次{run_code}挂杆册上没有在挂生坯，缺了越带空桩，整房停熏停笔"
        return _rejected(text, observation)
    rods = sorted({hang["rod_no"] for hang in hangs})
    try:
        dispositions.lay_disposition(conn, run_code, "整房停熏", None, observation["operator"], decided_on, moment)
        conn.execute(
            "UPDATE kiln_runs SET phase = ?, ended_at = ? WHERE run_code = ?",
            (PHASE_STOP, moment, run_code),
        )
        for rod_no in rods:
            dispositions.mark_rod_stop(conn, run_code, rod_no, moment)
    except sqlite3.IntegrityError as exc:
        raise Conflict(f"房次{run_code}当日（{decided_on}）越带处置互斥牌撞车，整笔撤销") from exc
    text = (
        f"房次{run_code}烟密度越带{len(overs)}点，整房停熏同笔落下："
        f"阶段改写{PHASE_STOP}、曲线停记、{len(rods)}根挂杆停熏标记"
    )
    return _applied(
        text,
        observation,
        {
            "choice": "整房停熏",
            "applied": True,
            "phase": PHASE_STOP,
            "ended_at": moment,
            "decided_on": decided_on,
            "stop_marked_rods": rods,
        },
    )


def _pull_rod(conn, run, rod_no, overs, hangs, moment, decided_on, observation) -> dict:
    """单杆摘除：只把越带那一根原子升正为影子摘除，房次阶段仍停一段熏。"""
    run_code = run["run_code"]
    if not rod_no:
        text = f"房次{run_code}烟密度越带{len(overs)}点，单杆摘除没有指定挂杆"
        return _rejected(text, observation)
    require_rod(conn, run["room_code"], rod_no)
    hang = next((item for item in hangs if item["rod_no"] == rod_no), None)
    if hang is None:
        text = f"杆{rod_no}在房次{run_code}的挂杆册上是空桩，单杆摘除没有生坯可摘"
        return _rejected(text, observation)
    try:
        dispositions.lay_disposition(conn, run_code, "单杆摘除", rod_no, observation["operator"], decided_on, moment)
        conn.execute(
            """
            INSERT INTO shadow_isolates (run_code, rod_no, blank_lot, reason, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (run_code, rod_no, hang["blank_lot"], REASON_PULL, moment),
        )
        conn.execute(
            "DELETE FROM rod_hangs WHERE run_code = ? AND rod_no = ?",
            (run_code, rod_no),
        )
    except sqlite3.IntegrityError as exc:
        raise Conflict(f"房次{run_code}当日（{decided_on}）越带处置互斥牌撞车，整笔撤销") from exc
    text = (
        f"房次{run_code}烟密度越带{len(overs)}点，"
        f"杆{rod_no}（{hang['blank_lot']}）原子升正为影子摘除，房次阶段仍停{run['phase']}"
    )
    return _applied(
        text,
        observation,
        {
            "choice": "单杆摘除",
            "applied": True,
            "phase": run["phase"],
            "rod_no": rod_no,
            "blank_lot": hang["blank_lot"],
            "decided_on": decided_on,
        },
    )
