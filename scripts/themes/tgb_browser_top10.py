"""纯 DrissionPage：榜单页取前 10 个题材，逐个打开详情页，打印摘要并保存 HTML。

依赖链：本脚本 -> app.services.browser_fetcher.BrowserFetcher
        -> DrissionPage 的 ChromiumPage / ChromiumOptions（真正驱动 Edge/Chrome）。
因此脚本里不直接 import DrissionPage，而是复用封装好的浏览器抓取层。

不使用 requests，不做任何直接 HTTP 请求；所有页面都由真实 Edge/Chrome 打开。

运行（你自己的终端，可观察日志）：
    .\\.venv\\Scripts\\python.exe scripts\\themes\\tgb_browser_top10.py

流程：
1. 打开 https://www.tgb.cn/ticai/ranking，等榜单链接渲染；
2. 从 DOM 提取前 10 个题材（id、名称、所在行文本）；
3. 打印清单；
4. 同一标签页依次打开每个题材详情页，等“关联个股”，保存 HTML 并解析；
5. 每个题材打印一行摘要 + 前 3 只股票；
6. 最后打印汇总。
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from lxml import html as lxml_html  # noqa: E402

from app.services.browser_fetcher import (  # noqa: E402
    BrowserBlockedError,
    BrowserFetcher,
    BrowserLaunchError,
    BrowserSettings,
)
from app.services.tgb_page_parser import parse_detail_text  # noqa: E402
from app.services.theme_service import save_subset_with_retry  # noqa: E402

RANKING_URL = "https://www.tgb.cn/ticai/ranking"
DETAIL_URL = "https://www.tgb.cn/ticai/detail/{theme_id}"
HTML_DIR = ROOT / "data" / "tgb_pages"
FAILED_HTML_DIR = HTML_DIR / "failed"
DEFAULT_PROFILE = ROOT / ".browser" / "edge_profile"
SHANGHAI = ZoneInfo("Asia/Shanghai")


def save_failed_html(theme_id: str, html: str) -> Path:
    FAILED_HTML_DIR.mkdir(parents=True, exist_ok=True)
    path = FAILED_HTML_DIR / f"{theme_id}.html"
    path.write_text(html, encoding="utf-8")
    return path


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def parse_ranking(html: str) -> list[dict]:
    tree = lxml_html.fromstring(html)
    themes: list[dict] = []
    seen: set[str] = set()
    for anchor in tree.xpath('//a[contains(@href,"/ticai/detail/")]'):
        match = re.search(r"/ticai/detail/(\d+)", anchor.get("href", ""))
        if not match:
            continue
        theme_id = match.group(1)
        if theme_id in seen:
            continue
        seen.add(theme_id)
        name = clean(anchor.text_content())
        row_text = ""
        for level in (1, 2, 3, 4):
            nodes = anchor.xpath(f"ancestor::*[{level}]")
            if nodes:
                row_text = clean(nodes[0].text_content())
                if len(row_text) > len(name):
                    break
        if len(row_text) > 300:
            row_text = row_text[:300]
        themes.append({"theme_id": theme_id, "name": name or f"题材{theme_id}", "row_text": row_text})
    return themes


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="纯 DrissionPage 抓取榜单前 N 个题材")
    parser.add_argument("--top", type=int, default=10, help="抓取前 N 个题材")
    parser.add_argument("--port", type=int, default=9410, help="浏览器调试端口")
    parser.add_argument("--profile", default=str(DEFAULT_PROFILE), help="浏览器 profile 目录")
    parser.add_argument("--min-interval", type=float, default=2.5, help="最小间隔（秒）")
    parser.add_argument("--max-interval", type=float, default=4.5, help="最大间隔（秒）")
    parser.add_argument("--save-db", action="store_true", help="把前 N 个题材写入数据库（局部覆盖）")
    parser.add_argument("--trade-date", default="", help="快照日期，默认今天（Asia/Shanghai）")
    args = parser.parse_args(argv)

    HTML_DIR.mkdir(parents=True, exist_ok=True)
    settings = BrowserSettings(
        profile_dir=Path(args.profile),
        port=args.port,
        min_interval=args.min_interval,
        max_interval=args.max_interval,
        restart_every=80,
    )
    results: list[dict] = []
    records: list[dict] = []
    started = time.time()

    with BrowserFetcher(settings) as browser:
        print("1) 打开榜单页 ...", flush=True)
        ranking_html = browser.fetch_html(
            RANKING_URL, wait_selector='a[href*="/ticai/detail/"]'
        )
        (HTML_DIR / "_ranking.html").write_text(ranking_html, encoding="utf-8")
        themes = parse_ranking(ranking_html)[: args.top]
        if not themes:
            print("榜单页没有解析到题材链接，页面可能未渲染完成或被风控。")
            return 1

        print(f"\n2) 榜单前 {len(themes)} 个题材：")
        for index, theme in enumerate(themes, start=1):
            print(f"  {index:>2}. {theme['theme_id']:>5} {theme['name']}")
            if theme["row_text"]:
                print(f"      {theme['row_text'][:160]}")

        print("\n3) 检查登录态 ...", flush=True)
        first_url = DETAIL_URL.format(theme_id=themes[0]["theme_id"])
        try:
            browser.ensure_login(first_url, lambda url: "sso.tgb.cn" not in url)
        except BrowserBlockedError as error:
            print(f"登录检查失败：{error}")
            return 2

        print(f"\n4) 依次打开详情页（间隔 {settings.min_interval}-{settings.max_interval} 秒）：")
        for index, theme in enumerate(themes, start=1):
            theme_id = theme["theme_id"]
            url = DETAIL_URL.format(theme_id=theme_id)
            page_started = time.time()
            print(f"\n[{index}/{len(themes)}] {theme_id} {theme['name']} -> {url}", flush=True)
            try:
                html = browser.fetch_html(url, wait_text="关联个股")
            except BrowserBlockedError as error:
                print(f"  风控/登录中断：{error}")
                print("  立即停止，本次不写数据库。")
                return 2
            except Exception as error:  # noqa: BLE001
                print(f"  抓取失败：{error}")
                print("  按约定一个失败就停止，本次不写数据库。")
                return 2

            (HTML_DIR / f"{theme_id}.html").write_text(html, encoding="utf-8")
            try:
                parsed = parse_detail_text(html)
                if str(parsed.get("material_seq")) != str(theme_id):
                    raise ValueError(
                        f"material_seq={parsed.get('material_seq')} 与请求 {theme_id} 不一致"
                    )
                if not parsed.get("stocks"):
                    raise ValueError("关联个股为空")
            except Exception as error:  # noqa: BLE001
                path = save_failed_html(theme_id, html)
                print(f"  解析失败：{error}")
                print(f"  已保存现场 HTML：{path}")
                print("  这通常是页面结构变化或解析代码问题；立即停止，本次不写数据库。")
                return 3

            stocks = parsed.get("stocks") or []
            print(
                f"  题材: {parsed.get('name')} | 涨跌幅 {parsed.get('pct_chg')} | "
                f"涨/跌 {parsed.get('up_count')}/{parsed.get('down_count')} | "
                f"涨停 {parsed.get('limit_up_count')} | 成分 {parsed.get('stock_count')} | "
                f"耗时 {time.time() - page_started:.1f}s"
            )
            for stock in stocks[:3]:
                print(
                    f"    - {stock['code']} {stock['name']} | {stock['pct_chg']} | "
                    f"{stock['price']} | {stock['market_cap']}"
                )
            results.append(
                {
                    "theme_id": theme_id,
                    "name": parsed.get("name") or theme["name"],
                    "stock_count": len(stocks),
                    "up": parsed.get("up_count"),
                    "down": parsed.get("down_count"),
                    "limit_up": parsed.get("limit_up_count"),
                }
            )
            records.append(
                {
                    "theme_id": theme_id,
                    "name": parsed.get("name") or theme["name"],
                    "pct_chg": parsed.get("pct_chg"),
                    "up_count": parsed.get("up_count"),
                    "down_count": parsed.get("down_count"),
                    "limit_up_count": parsed.get("limit_up_count"),
                    "amount_ratio": parsed.get("amount_ratio"),
                    "stock_count": parsed.get("stock_count"),
                    "ferment": parsed.get("ferment") or {},
                    "stocks": stocks,
                }
            )
            print(f"  HTML 已保存: {HTML_DIR / (theme_id + '.html')}")

    print(f"\n5) 汇总（耗时 {(time.time() - started) / 60:.1f} 分钟）：")
    for item in results:
        print(
            f"  {item['theme_id']:>5} {item['name']} | 成分 {item['stock_count']} | "
            f"涨/跌 {item['up']}/{item['down']} | 涨停 {item['limit_up']}"
        )
    print(f"成功 {len(results)}")

    if args.save_db:
        if not records:
            print("没有可写库的数据")
            return 0
        trade_date = args.trade_date or datetime.now(SHANGHAI).date().isoformat()
        run_id = datetime.now(SHANGHAI).strftime("tgb-top-%Y%m%d-%H%M%S")
        try:
            saved = save_subset_with_retry(records, date.fromisoformat(trade_date), run_id)
        except Exception as error:  # noqa: BLE001
            print(f"写库失败：{error}")
            return 4
        print(f"已写入数据库（局部覆盖）: {saved}，trade_date={trade_date}, run_id={run_id}")

    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except BrowserLaunchError as error:
        print(error)
        sys.exit(3)
