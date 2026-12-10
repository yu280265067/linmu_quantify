"""PCR CSV query operations."""

from pathlib import Path

import duckdb

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_FILES = {
    "mo300": PROJECT_ROOT / "pcr_mo300.csv",
    "mo1000": PROJECT_ROOT / "pcr_mo1000.csv",
}


def load_pcr_data(csv_path: Path, start: str = None, end: str = None):
    sql = f"""
        SELECT date, close, volume_pcr, oi_pcr
        FROM read_csv('{csv_path.as_posix()}')
    """
    params = []
    conditions = []
    if start:
        conditions.append("date >= ?")
        params.append(start)
    if end:
        conditions.append("date <= ?")
        params.append(end)
    if conditions:
        sql += " WHERE " + " AND ".join(conditions)
    sql += " ORDER BY date"

    with duckdb.connect() as conn:
        cursor = conn.execute(sql, params)
        columns = [column[0] for column in cursor.description]
        rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
    return {"data": rows}
