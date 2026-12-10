"""Backfill market breadth history into ``data/market_data.duckdb``.

Examples
--------
    .venv\\Scripts\\python.exe scripts\\breadth\\backfill_breadth.py --start 2024-01-01
    .venv\\Scripts\\python.exe scripts\\breadth\\backfill_breadth.py --start 2024-01-01 --end 2026-12-08 --dry-run

The window is computed in memory first; nothing is written unless the run
succeeds. Re-running the same window is idempotent (upsert by trade_date).
"""

import argparse
import sys
from datetime import date, datetime
from pathlib import Path
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.services.breadth_history_service import (  # noqa: E402
    COUNT_DIFF_TOLERANCE,
    DATABASE_PATH,
    compute_breadth_window,
    summarize_rows,
    upsert_breadth_rows,
)


def _parse_date(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()


def _print_summary(summary: dict) -> None:
    print(
        f"日期范围 : {summary['start']} .. {summary['end']}  ({summary['rows']} 个交易日)"
    )
    print(
        "覆盖率   : min={:.6f}  p50={:.6f}  max={:.6f}".format(
            summary["coverage_min"], summary["coverage_p50"], summary["coverage_max"]
        )
    )
    print(
        f"家数偏差 : 最大 {summary['count_diff_max']} 家；"
        f"{summary['dates_with_small_diff']}/{summary['rows']} 天在 ±{COUNT_DIFF_TOLERANCE} 家以内"
    )
    print(f"退市补全 : 最多 {summary['delisted_codes']} 只退市股参与当日聚合")
    print(f"质量标记 : {summary['quality_flags']}")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="回填历史市场宽度数据到 duckdb")
    parser.add_argument("--start", required=True, type=_parse_date, help="起始日期 YYYY-MM-DD")
    parser.add_argument("--end", type=_parse_date, default=date.today(), help="结束日期 YYYY-MM-DD")
    parser.add_argument("--dry-run", action="store_true", help="只计算并打印质量，不写库")
    parser.add_argument("--show", type=int, default=3, help="额外打印最近 N 行明细")
    args = parser.parse_args(argv)

    started = perf_counter()
    rows = compute_breadth_window(args.start, args.end)
    computed = perf_counter() - started
    summary = summarize_rows(rows)
    _print_summary(summary)

    for row in rows[-args.show:] if args.show > 0 else []:
        print(
            f"  {row['trade_date']} 涨/跌/平={row['up_count']}/{row['down_count']}/{row['flat_count']} "
            f"总额={row['total_amount'] / 1e8:.2f}亿 量={row['total_volume_hand'] / 1e8:.2f}亿手 "
            f"环比={row['amount_change_pct']}% 覆盖={row['coverage_amount_ratio']} "
            f"TRIN量/额={row['arms_volume']}/{row['arms_amount']} [{row['quality_flag']}]"
        )

    if args.dry_run:
        print(f"dry-run：未写入数据库（计算耗时 {computed:.1f}s）")
        return 0

    write_started = perf_counter()
    saved = upsert_breadth_rows(rows)
    print(
        f"已写入 {saved} 行 -> {DATABASE_PATH}"
        f"（计算 {computed:.1f}s，写库 {perf_counter() - write_started:.2f}s）"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
