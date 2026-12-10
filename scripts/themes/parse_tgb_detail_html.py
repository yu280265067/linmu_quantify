"""解析淘股吧题材详情页 HTML，打印结构化结果（CLI 包装）。

    .\\.venv\\Scripts\\python.exe scripts\\themes\\parse_tgb_detail_html.py
    .\\.venv\\Scripts\\python.exe scripts\\themes\\parse_tgb_detail_html.py --file data/tgb_detail_last.html --limit 5 --json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.services.tgb_page_parser import parse_detail_text  # noqa: E402

DEFAULT_FILE = ROOT / "data" / "tgb_detail_last.html"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="解析淘股吧题材详情 HTML")
    parser.add_argument("--file", default=str(DEFAULT_FILE), help="HTML 文件路径")
    parser.add_argument("--limit", type=int, default=5, help="打印前 N 只股票")
    parser.add_argument("--json", action="store_true", help="输出完整 JSON")
    args = parser.parse_args(argv)

    path = Path(args.file)
    if not path.exists():
        print(f"文件不存在: {path}")
        return 1

    data = parse_detail_text(path.read_text(encoding="utf-8"))
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    print("题材:", data["name"], "| material_seq:", data["material_seq"])
    print("概览:")
    for key, value in data["summary"].items():
        print(f"  {key}: {value}")
    print("发酵:", data["ferment"])
    print(f"关联个股: 原始 {data['row_count']} 行，去重后 {data['stock_count']} 只")
    for stock in data["stocks"][: args.limit]:
        print(
            f"  {stock['code']} {stock['name']} | 现价 {stock['price']} | "
            f"涨跌 {stock['pct_chg']} | 市值 {stock['market_cap']} | 换手 {stock['turnover']}"
        )
        if stock["reason"]:
            print(f"    原因: {stock['reason'][:60]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
