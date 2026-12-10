"""Option volatility CSV operations for CSI 300 and CSI 1000."""

import csv
from io import StringIO
from pathlib import Path

import duckdb

PROJECT_ROOT = Path(__file__).resolve().parents[2]

VOLATILITY_SOURCES = {
    "io300": {
        "name": "沪深300",
        "skew_files": [
            PROJECT_ROOT / "io_300_skew_vix.csv",
            PROJECT_ROOT / "io300_skew_vix.csv",
        ],
        "vix_display_multiplier": 1,
    },
    "io1000": {
        "name": "中证1000",
        "skew_files": [
            PROJECT_ROOT / "io_1000_skew_vix.csv",
            PROJECT_ROOT / "io1000_skew_vix.csv",
        ],
        "vix_display_multiplier": 1,
    },
}


def _resolve_file(candidates: list[Path]) -> Path:
    for path in candidates:
        if path.is_file():
            return path
    return candidates[0]


def _read_csv_path(path: Path) -> str:
    if not path.is_file():
        raise FileNotFoundError(f"波动率数据文件不存在：{path.name}")
    return path.as_posix().replace("'", "''")


def _reject_duplicate_dates(conn, csv_path: str, file_name: str) -> None:
    invalid_dates = conn.execute(
        f"""
        SELECT COUNT(*)
        FROM read_csv_auto('{csv_path}')
        WHERE TRY_CAST(date AS DATE) IS NULL
        """
    ).fetchone()[0]
    if invalid_dates:
        raise ValueError(f"{file_name} 有 {invalid_dates} 行日期为空或无法解析")

    duplicate_dates = conn.execute(
        f"""
        SELECT CAST(date AS DATE) AS trade_date, COUNT(*) AS row_count
        FROM read_csv_auto('{csv_path}')
        GROUP BY trade_date
        HAVING COUNT(*) > 1
        LIMIT 5
        """
    ).fetchall()
    if duplicate_dates:
        examples = ", ".join(f"{trade_date} ({count}行)" for trade_date, count in duplicate_dates)
        raise ValueError(f"{file_name} 存在重复日期，无法按日期唯一合并：{examples}")


def load_volatility_data(index_key: str) -> dict:
    """Read date, underlying price, skew, and VIX from the index's source CSV."""
    if index_key not in VOLATILITY_SOURCES:
        raise ValueError(f"不支持的波动率标的：{index_key}")

    source = VOLATILITY_SOURCES[index_key]
    skew_file = _resolve_file(source["skew_files"])
    skew_path = _read_csv_path(skew_file)
    sql = f"""
        SELECT CAST(date AS DATE) AS date, S, rr_25, vix
        FROM read_csv_auto('{skew_path}')
        ORDER BY date
    """
    with duckdb.connect() as conn:
        _reject_duplicate_dates(conn, skew_path, skew_file.name)
        cursor = conn.execute(sql)
        columns = [column[0] for column in cursor.description]
        rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
    return {
        "data": rows,
        "vix_display_multiplier": source["vix_display_multiplier"],
    }


def export_vix_csv(index_key: str) -> str:
    """Export date, S, and VIX directly from the index's source CSV."""
    if index_key not in VOLATILITY_SOURCES:
        raise ValueError(f"不支持的波动率标的：{index_key}")

    source = VOLATILITY_SOURCES[index_key]
    skew_file = _resolve_file(source["skew_files"])
    skew_path = _read_csv_path(skew_file)
    sql = f"""
        SELECT CAST(date AS DATE) AS date, S, vix
        FROM read_csv_auto('{skew_path}')
        ORDER BY date
    """
    with duckdb.connect() as conn:
        _reject_duplicate_dates(conn, skew_path, skew_file.name)
        rows = conn.execute(sql).fetchall()

    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["date", "S", "vix"])
    for trade_date, underlying_price, vix in rows:
        date_text = trade_date.isoformat() if hasattr(trade_date, "isoformat") else str(trade_date)
        writer.writerow([date_text, underlying_price, vix])
    return output.getvalue()


def load_io300_volatility_data() -> dict:
    """Backward-compatible CSI 300 data loader."""
    return load_volatility_data("io300")


def export_io300_vix_csv() -> str:
    """Backward-compatible CSI 300 CSV exporter."""
    return export_vix_csv("io300")
