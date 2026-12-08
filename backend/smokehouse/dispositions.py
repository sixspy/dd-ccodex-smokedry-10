"""越带处置簿：互斥牌（当日一房一笔）和挂杆停熏标记的读写。

房次册、曲线册、挂杆册都来这里对账；落笔只走越带空桩 choices/density_band。
互斥牌靠 band_dispositions 的 UNIQUE(run_code, decided_on)：当日选定后不许改口，
两路并发只有一笔能插进去，另一笔整笔撤销。
"""

from backend.smokehouse.db import all_rows, one


def disposition_for(conn, run_code: str) -> dict | None:
    row = one(
        conn,
        """
        SELECT run_code, choice, rod_no, operator, decided_on, created_at
        FROM band_dispositions
        WHERE run_code = ?
        ORDER BY id DESC
        LIMIT 1
        """,
        (run_code,),
    )
    return None if row is None else dict(row)


def stop_marks_for(conn, run_code: str) -> set[str]:
    rows = all_rows(
        conn,
        "SELECT rod_no FROM rod_stop_marks WHERE run_code = ?",
        (run_code,),
    )
    return {row["rod_no"] for row in rows}


def lay_disposition(
    conn,
    run_code: str,
    choice: str,
    rod_no: str | None,
    operator: str,
    decided_on: str,
    moment: str,
) -> int:
    cursor = conn.execute(
        """
        INSERT INTO band_dispositions (run_code, choice, rod_no, operator, decided_on, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (run_code, choice, rod_no, operator, decided_on, moment),
    )
    return int(cursor.lastrowid)


def mark_rod_stop(conn, run_code: str, rod_no: str, moment: str) -> None:
    conn.execute(
        "INSERT INTO rod_stop_marks (run_code, rod_no, marked_at) VALUES (?, ?, ?)",
        (run_code, rod_no, moment),
    )
