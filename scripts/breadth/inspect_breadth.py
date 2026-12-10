"""Inspect market breadth backfill quality and sample rows.

Usage:
    .venv\\Scripts\\python.exe scripts\\breadth\\inspect_breadth.py
    .venv\\Scripts\\python.exe scripts\\breadth\\inspect_breadth.py --bad-only
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import duckdb  # noqa: E402

from app.services.breadth_history_service import DATABASE_PATH  # noqa: E402


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="查看 market_breadth_daily 回填质量")
    parser.add_argument("--bad-only", action="store_true", help="只打印非 ok 行")
    parser.add_argument("--samples", type=int, default=5, help="抽样行数")
    parser.add_argument("--from", dest="start", help="打印该日期起的明细 YYYY-MM-DD")
    parser.add_argument("--to", dest="end", help="打印到该日期 YYYY-MM-DD")
    args = parser.parse_args(argv)

    conn = duckdb.connect(str(DATABASE_PATH), read_only=True)
    total, first, last = conn.execute(
        "SELECT count(*), min(trade_date), max(trade_date) FROM market_breadth_daily"
    ).fetchone()
    coverage_min, coverage_p50, coverage_max = conn.execute(
        "SELECT min(coverage_amount_ratio), median(coverage_amount_ratio), max(coverage_amount_ratio) "
        "FROM market_breadth_daily"
    ).fetchone()
    print(f"行数 {total}，日期 {first} .. {last}")
    print(f"覆盖率 min={coverage_min:.6f} p50={coverage_p50:.6f} max={coverage_max:.6f}")

    flags = conn.execute(
        "SELECT quality_flag, count(*) FROM market_breadth_daily GROUP BY 1 ORDER BY 2 DESC"
    ).fetchall()
    print(f"质量标记 {dict(flags)}")

    if args.samples:
        print("\n最近抽样：")
        for row in conn.execute(
            "SELECT trade_date, up_count, down_count, flat_count, total_count, suspended_count, "
            "round(total_amount / 1e8, 2), round(total_volume_hand / 1e8, 2), amount_change_pct, "
            "volume_change_pct, stock_up_count, stock_down_count, stock_flat_count, "
            "arms_volume, arms_amount, round(coverage_amount_ratio, 6), matched_stock_count, "
            "delisted_stock_count, quality_flag "
            "FROM market_breadth_daily ORDER BY trade_date DESC LIMIT ?",
            [args.samples],
        ).fetchall():
            print("  ", row)

    if args.bad_only:
        print("\n非 ok 行：")
        for row in conn.execute(
            "SELECT trade_date, round(coverage_amount_ratio, 6), matched_stock_count, "
            "delisted_stock_count, count_diff_up, count_diff_down, count_diff_flat, "
            "total_count, suspended_count, quality_flag "
            "FROM market_breadth_daily WHERE quality_flag <> 'ok' ORDER BY trade_date"
        ).fetchall():
            print("  ", row)

    if args.start or args.end:
        print("\n区间明细：")
        query = (
            "SELECT trade_date, up_count, down_count, flat_count, total_count, suspended_count, "
            "round(total_amount / 1e8, 2), round(total_volume_hand / 1e8, 2), amount_change_pct, "
            "stock_up_count, stock_down_count, stock_flat_count, "
            "round(unclassified_amount / 1e8, 2), "
            "round(coverage_amount_ratio, 6), matched_stock_count, quality_flag "
            "FROM market_breadth_daily WHERE 1 = 1"
        )
        params: list[object] = []
        if args.start:
            query += " AND trade_date >= ?"
            params.append(args.start)
        if args.end:
            query += " AND trade_date <= ?"
            params.append(args.end)
        for row in conn.execute(query + " ORDER BY trade_date", params).fetchall():
            print("  ", row)
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
