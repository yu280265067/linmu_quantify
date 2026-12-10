"""查看题材库落库结果。

    .\\.venv\\Scripts\\python.exe scripts\\themes\\inspect_themes.py
    .\\.venv\\Scripts\\python.exe scripts\\themes\\inspect_themes.py --theme 290
    .\\.venv\\Scripts\\python.exe scripts\\themes\\inspect_themes.py --stock sz002139
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import duckdb  # noqa: E402

from app.services.theme_service import DATABASE_PATH  # noqa: E402


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="查看题材库")
    parser.add_argument("--theme", help="查看某个题材的成分股")
    parser.add_argument("--stock", help="查看某个股票所属题材")
    parser.add_argument("--top", type=int, default=10, help="按成分股数量展示前 N 个题材")
    args = parser.parse_args(argv)

    if not DATABASE_PATH.exists():
        print("数据库不存在")
        return 1
    conn = duckdb.connect(str(DATABASE_PATH), read_only=True)
    try:
        tables = {row[0] for row in conn.execute(
            "SELECT table_name FROM information_schema.tables"
        ).fetchall()}
        if "theme" not in tables:
            print("还没有 theme 表，请先运行 scripts/themes/sync_tgb_themes.py")
            return 1

        theme_count, pair_count = conn.execute(
            "SELECT (SELECT count(*) FROM theme), (SELECT count(*) FROM theme_stock)"
        ).fetchone()
        snapshot_dates = conn.execute(
            "SELECT count(DISTINCT trade_date), max(trade_date) FROM theme_snapshot"
        ).fetchone()
        print(f"题材数: {theme_count} | 关系数: {pair_count} | 快照日期数: {snapshot_dates[0]} | 最近: {snapshot_dates[1]}")

        print(f"\n成分股最多的 {args.top} 个题材:")
        for row in conn.execute(
            "SELECT theme_id, name, stock_count, pct_chg, up_count, down_count, limit_up_count "
            "FROM theme ORDER BY stock_count DESC NULLS LAST LIMIT ?",
            [args.top],
        ).fetchall():
            print(f"  {row[0]:>4} {row[1]} | 成分 {row[2]} | 涨跌幅 {row[3]} | 涨/跌 {row[4]}/{row[5]} | 涨停 {row[6]}")

        if args.theme:
            print(f"\n题材 {args.theme} 的成分股（前 20）:")
            for row in conn.execute(
                "SELECT stock_code, stock_name, pct_chg, price, market_cap FROM theme_stock "
                "WHERE theme_id = ? ORDER BY pct_chg DESC NULLS LAST, stock_code LIMIT 20",
                [args.theme],
            ).fetchall():
                print(f"  {row[0]} {row[1]} | 涨跌 {row[2]} | 现价 {row[3]} | 市值 {row[4]}")

        if args.stock:
            print(f"\n股票 {args.stock} 所属题材:")
            for row in conn.execute(
                "SELECT t.theme_id, t.name FROM theme_stock ts JOIN theme t USING (theme_id) "
                "WHERE ts.stock_code = ? ORDER BY t.name",
                [args.stock],
            ).fetchall():
                print(f"  {row[0]} {row[1]}")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
