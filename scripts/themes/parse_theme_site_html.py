"""解析保存好的题材详情 HTML，打印题材/股票，可选写入独立表 theme_ext。

用法：
    .\\.venv\\Scripts\\python.exe scripts\\themes\\parse_theme_site_html.py
    .\\.venv\\Scripts\\python.exe scripts\\themes\\parse_theme_site_html.py --file data/theme_site/home.html --json
    .\\.venv\\Scripts\\python.exe scripts\\themes\\parse_theme_site_html.py --save
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.services.theme_site_parser import parse_theme_page, save_theme_pages  # noqa: E402

DEFAULT_FILE = ROOT / "data" / "theme_site" / "home.html"
DEFAULT_URL = "http://111.170.164.89:600/#/pages/ticaixiangqing/ticaixiangqing?id=9133228"
URL_SIDECAR = ROOT / "data" / "theme_site" / "clicked_url.txt"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="解析题材详情 HTML（独立表 theme_ext）")
    parser.add_argument("--file", default=str(DEFAULT_FILE), help="保存的 HTML 文件")
    parser.add_argument("--url", default=None, help="来源 URL（写库时记录；默认自动推断）")
    parser.add_argument("--json", action="store_true", help="打印完整 JSON")
    parser.add_argument("--save", action="store_true", help="写入 theme_ext 相关表（不碰现有题材表）")
    args = parser.parse_args(argv)

    path = Path(args.file)
    if not path.exists():
        print(f"文件不存在：{path}")
        return 1
    url = args.url
    if url is None:
        if URL_SIDECAR.exists():
            url = URL_SIDECAR.read_text(encoding="utf-8").strip()
        elif path.name == "home.html":
            url = DEFAULT_URL
        else:
            url = ""
    if url:
        print(f"来源 URL: {url}")
    html = path.read_text(encoding="utf-8")
    payload = parse_theme_page(html, url=url)

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        theme = payload["theme"]
        if theme:
            print(f"根题材: {theme['name']} ({theme['external_id']})")
            print(
                f"  涨跌幅: {theme['pct_chg']} | 涨停: {theme['limit_up_count']} | "
                f"上涨趋势: {theme['up_trends']} | 下跌趋势: {theme['down_trends']} | "
                f"动能: {theme['momentum']}"
            )
            if theme.get("description"):
                print(f"  描述: {theme['description'][:120]}")
        print(f"  识别层级: {payload['depth_max']} 层；题材 {len(payload['themes'])} 个，股票 {len(payload['stocks'])} 只")
        print("\n题材层级:")
        for item in payload["themes"]:
            indent = "  " * max(0, (item["depth"] - 1))
            print(
                f"{indent}[d{item['depth']}] {item['name']} ({item['external_id']}) "
                f"parent={item['parent_external_id']} 涨跌={item['pct_chg']}"
            )
        print("\n股票:")
        for stock in payload["stocks"]:
            print(
                f"  {stock['stock_code']} {stock['stock_name']} | {stock['pct_chg']} | "
                f"{stock['market_cap_text'] or '-'} | 题材={stock['theme_external_id']} | "
                f"{stock['reason'] or '-'}"
            )

    if args.save:
        saved = save_theme_pages([payload], url=url, replace=True)
        print(f"\n已写入独立表（未改动现有题材库）: {saved}")

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
