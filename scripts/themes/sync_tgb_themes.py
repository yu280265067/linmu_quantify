"""同步淘股吧题材库：榜单 -> 290 个详情页 -> 解析 -> 落库 DuckDB。

支持两种抓取引擎：
- browser（默认）：DrissionPage 驱动真实浏览器逐页打开，适合登录墙/风控严格的站点；
- http：复用登录 Cookie 直接 requests，速度快，但有 TLS 指纹/限流风险。

前置：
- browser 模式：首次运行会打开 Edge，需要你手动登录一次（登录态保存在 .browser/edge_profile）；
- http 模式：需要先运行 scripts/tools/tgb_probe_session.py 导出 .secrets/tgb_cookies.json。

常用命令：
    # 浏览器模式，先抓 3 个题材验证
    .\\.venv\\Scripts\\python.exe scripts\\themes\\sync_tgb_themes.py --engine browser --limit 3 --dry-run

    # 浏览器模式全量（约 20-30 分钟）
    .\\.venv\\Scripts\\python.exe scripts\\themes\\sync_tgb_themes.py --engine browser

    # HTTP 模式（约 14 分钟）
    .\\.venv\\Scripts\\python.exe scripts\\themes\\sync_tgb_themes.py --engine http
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
import time
from datetime import date, datetime
from pathlib import Path

import requests
from lxml import html as lxml_html
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.services.browser_fetcher import (  # noqa: E402
    BrowserBlockedError,
    BrowserFetcher,
    BrowserSettings,
)
from app.services.tgb_page_parser import parse_detail_text, stock_code_valid  # noqa: E402
from app.services.theme_service import save_with_retry  # noqa: E402

COOKIE_FILE = ROOT / ".secrets" / "tgb_cookies.json"
CACHE_FILE = ROOT / "data" / "tgb_theme_cache.jsonl"
SHANGHAI = ZoneInfo("Asia/Shanghai")
LIST_URL = "https://www.tgb.cn/ticai/getTiCaiList"
DETAIL_URL = "https://www.tgb.cn/ticai/detail/{theme_id}"
FAILED_HTML_DIR = ROOT / "data" / "tgb_pages" / "failed"


def save_failed_html(theme_id: str, html: str) -> Path:
    """解析失败时保存现场 HTML，方便对比页面结构变化。"""
    FAILED_HTML_DIR.mkdir(parents=True, exist_ok=True)
    path = FAILED_HTML_DIR / f"{theme_id}.html"
    path.write_text(html, encoding="utf-8")
    return path


class SessionExpired(RuntimeError):
    pass


def build_http_session() -> requests.Session:
    if not COOKIE_FILE.exists():
        raise SystemExit(
            f"没有找到 {COOKIE_FILE}，请先运行 scripts/tools/tgb_probe_session.py 完成登录并导出 Cookie"
        )
    payload = json.loads(COOKIE_FILE.read_text(encoding="utf-8"))
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": payload.get("user_agent") or "Mozilla/5.0",
            "Referer": "https://www.tgb.cn/ticai/ranking",
            "Accept-Language": "zh-CN,zh;q=0.9",
        }
    )
    for name, value in (payload.get("cookies") or {}).items():
        session.cookies.set(name, value, domain=".tgb.cn")
    return session


def fetch_theme_list(session: requests.Session, retries: int = 3) -> list[dict]:
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            response = session.get(LIST_URL, timeout=30)
            response.raise_for_status()
            payload = response.json()
            themes = (payload.get("dto") or {}).get("list") or []
            return [
                {
                    "theme_id": str(item.get("materialSeq")),
                    "name": item.get("materialName"),
                    "list_up": item.get("upNum"),
                    "list_down": item.get("downNum"),
                    "list_limit_up": item.get("limitUpStocks"),
                    "list_amount_ratio": item.get("materialAmountRatio"),
                }
                for item in themes
                if item.get("materialSeq") is not None
            ]
        except Exception as error:  # noqa: BLE001
            last_error = error
            print(f"榜单接口第 {attempt} 次失败: {type(error).__name__}: {error}")
            time.sleep(5 * attempt)
    raise RuntimeError(f"榜单接口不可用：{last_error}")


def fetch_theme_list_via_browser(fetcher: BrowserFetcher) -> list[dict]:
    """不依赖榜单接口，直接从榜单页的链接里解析题材 ID。"""
    html = fetcher.fetch_html(
        "https://www.tgb.cn/ticai/ranking",
        wait_selector='a[href*="/ticai/detail/"]',
    )
    tree = lxml_html.fromstring(html)
    seen: dict[str, str] = {}
    for anchor in tree.xpath('//a[contains(@href,"/ticai/detail/")]'):
        match = re.search(r"/ticai/detail/(\d+)", anchor.get("href", ""))
        if not match:
            continue
        theme_id = match.group(1)
        name = re.sub(r"\s+", " ", anchor.text_content()).strip()
        if theme_id not in seen or (name and not seen[theme_id]):
            seen[theme_id] = name
    return [{"theme_id": theme_id, "name": name} for theme_id, name in seen.items()]


def load_cache() -> dict[str, dict]:
    cache: dict[str, dict] = {}
    if not CACHE_FILE.exists():
        return cache
    for line in CACHE_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        theme_id = str(record.get("theme_id") or "")
        if theme_id:
            cache[theme_id] = record
    return cache


def append_cache(record: dict) -> None:
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with CACHE_FILE.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        handle.flush()


def fetch_detail_http(session: requests.Session, theme_id: str, retries: int = 3) -> str:
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            response = session.get(
                DETAIL_URL.format(theme_id=theme_id), timeout=30, allow_redirects=True
            )
            if "sso.tgb.cn" in response.url:
                raise SessionExpired("Cookie 失效，详情页被跳转到登录页")
            response.raise_for_status()
            return response.text
        except SessionExpired:
            raise
        except Exception as error:  # noqa: BLE001
            last_error = error
            print(f"  第 {attempt} 次失败: {type(error).__name__}: {error}")
            time.sleep(3 * attempt)
    raise RuntimeError(f"题材 {theme_id} 抓取失败：{last_error}")


def summarize(records: list[dict]) -> dict:
    total_stocks = sum(len(record.get("stocks") or []) for record in records)
    invalid_codes = 0
    invalid_samples: list[str] = []
    count_diffs = []
    for record in records:
        for stock in record.get("stocks") or []:
            code = stock.get("code") or ""
            if not stock_code_valid(code):
                invalid_codes += 1
                if len(invalid_samples) < 5:
                    invalid_samples.append(code)
        computed_up = sum(1 for s in record.get("stocks") or [] if (s.get("pct_value") or 0) > 0)
        computed_down = sum(1 for s in record.get("stocks") or [] if (s.get("pct_value") or 0) < 0)
        if record.get("up_count") is not None:
            count_diffs.append(abs(computed_up - record["up_count"]))
        if record.get("down_count") is not None:
            count_diffs.append(abs(computed_down - record["down_count"]))
    return {
        "themes": len(records),
        "stock_pairs": total_stocks,
        "invalid_codes": invalid_codes,
        "invalid_samples": invalid_samples,
        "count_diff_max": max(count_diffs) if count_diffs else None,
        "count_diff_avg": round(sum(count_diffs) / len(count_diffs), 2) if count_diffs else None,
    }


def main(argv: list[str]) -> int:
    global CACHE_FILE
    parser = argparse.ArgumentParser(description="同步淘股吧题材库")
    parser.add_argument("--engine", choices=("browser", "http"), default="browser")
    parser.add_argument("--allow-http-list", action="store_true",
                        help="浏览器模式下允许用 HTTP 接口取榜单（默认只用浏览器页面/缓存）")
    parser.add_argument("--limit", type=int, default=0, help="只抓前 N 个题材，0 表示全部")
    parser.add_argument("--dry-run", action="store_true", help="只抓取解析，不写数据库")
    parser.add_argument("--fresh", action="store_true", help="忽略本地缓存，重新抓取")
    parser.add_argument("--trade-date", default="", help="快照日期，默认今天（Asia/Shanghai）")
    parser.add_argument("--cache", default=str(CACHE_FILE), help="解析缓存文件")
    parser.add_argument("--shuffle", action="store_true", help="打乱题材顺序")
    parser.add_argument("--min-interval", type=float, default=2.5, help="每个请求之间的最小间隔（秒）")
    parser.add_argument("--max-interval", type=float, default=4.5, help="每个请求之间的最大间隔（秒）")
    parser.add_argument("--port", type=int, default=9410, help="浏览器调试端口")
    parser.add_argument("--headless", action="store_true", help="浏览器无头模式（登录需先用有头模式）")
    parser.add_argument("--restart-every", type=int, default=80, help="每抓 N 页重启浏览器")
    args = parser.parse_args(argv)

    CACHE_FILE = Path(args.cache)
    all_cache = load_cache()
    cache = {} if args.fresh else all_cache
    if cache:
        print(f"本地缓存已有 {len(cache)} 个题材，将跳过")
    elif all_cache:
        print(f"本地缓存有 {len(all_cache)} 个题材清单，--fresh 只重抓详情")

    plain_session = requests.Session()
    fetcher: BrowserFetcher | None = None
    http_session: requests.Session | None = None

    try:
        if args.engine == "browser":
            settings = BrowserSettings(
                profile_dir=ROOT / ".browser" / "edge_profile",
                port=args.port,
                headless=args.headless,
                min_interval=args.min_interval,
                max_interval=args.max_interval,
                restart_every=args.restart_every,
            )
            fetcher = BrowserFetcher(settings)
            fetcher.start()

        themes: list[dict] = []
        if args.engine == "browser":
            print("从榜单页解析题材链接（浏览器）...")
            try:
                themes = fetch_theme_list_via_browser(fetcher)
                print(f"浏览器解析到 {len(themes)} 个题材链接")
            except Exception as browser_error:  # noqa: BLE001
                print(f"浏览器解析榜单失败：{browser_error}")
            if not themes and args.allow_http_list:
                try:
                    themes = fetch_theme_list(plain_session)
                    print(f"HTTP 榜单接口返回 {len(themes)} 个题材")
                except RuntimeError as error:
                    print(f"HTTP 榜单接口失败：{error}")
        else:
            try:
                themes = fetch_theme_list(plain_session)
            except RuntimeError as error:
                print(f"{error}")

        if not themes and all_cache:
            print(f"改用本地缓存里的题材清单（{len(all_cache)} 个）")
            themes = [
                {"theme_id": theme_id, "name": record.get("name")}
                for theme_id, record in all_cache.items()
            ]
        if not themes:
            return 1

        print(f"榜单题材数: {len(themes)}")
        if args.shuffle:
            random.shuffle(themes)
        if args.limit:
            themes = themes[: args.limit]
            print(f"本次只处理前 {len(themes)} 个")

        if args.engine == "browser" and fetcher is not None:
            first_id = themes[0]["theme_id"] if themes else "290"
            fetcher.ensure_login(
                DETAIL_URL.format(theme_id=first_id),
                lambda url: "sso.tgb.cn" not in url,
            )
        else:
            http_session = build_http_session()

        records: list[dict] = []
        failed: list[str] = []
        consecutive_failures = 0
        started = time.time()
        for index, theme in enumerate(themes, start=1):
            theme_id = theme["theme_id"]
            if theme_id in cache:
                records.append(cache[theme_id])
                continue
            print(f"[{index}/{len(themes)}] 抓取 {theme_id} {theme.get('name') or ''}")
            try:
                if args.engine == "browser":
                    html = fetcher.fetch_html(
                        DETAIL_URL.format(theme_id=theme_id), wait_text="关联个股"
                    )
                else:
                    html = fetch_detail_http(http_session, theme_id)
            except (SessionExpired, BrowserBlockedError) as error:
                print(f"停止：{error}")
                print("本次未写库；请人工处理风控/登录后重跑（已抓结果在缓存中）。")
                return 2
            except Exception as error:  # noqa: BLE001
                consecutive_failures += 1
                print(f"  抓取失败（{theme_id}）：{type(error).__name__}: {error}")
                failed.append(theme_id)
                if consecutive_failures >= 3:
                    print("连续 3 个题材抓取失败，停止；请检查网络、登录态或风控。")
                    return 2
                continue
            consecutive_failures = 0

            # 解析失败通常是页面结构变化或解析代码有 bug，继续跑只会重复报错：
            # 立即停止、保存现场 HTML，并且不写数据库。
            try:
                parsed = parse_detail_text(html)
                if str(parsed.get("material_seq")) != str(theme_id):
                    raise ValueError(
                        f"返回 material_seq={parsed.get('material_seq')} 与请求 {theme_id} 不一致"
                    )
                if not parsed.get("stocks"):
                    raise ValueError("关联个股为空")
            except Exception as error:  # noqa: BLE001
                path = save_failed_html(theme_id, html)
                print(f"解析失败（{theme_id}）：{type(error).__name__}: {error}")
                print(f"已保存现场 HTML：{path}")
                print("这通常是页面结构变化或解析代码问题；本次停止，不写库。")
                return 3

            record = {
                "theme_id": theme_id,
                "name": parsed.get("name") or theme.get("name"),
                "pct_chg": parsed.get("pct_chg"),
                "up_count": parsed.get("up_count"),
                "down_count": parsed.get("down_count"),
                "limit_up_count": parsed.get("limit_up_count"),
                "amount_ratio": parsed.get("amount_ratio"),
                "stock_count": parsed.get("stock_count"),
                "ferment": parsed.get("ferment") or {},
                "stocks": parsed.get("stocks") or [],
                "fetched_at": datetime.now(SHANGHAI).isoformat(timespec="seconds"),
            }
            append_cache(record)
            records.append(record)
            if args.engine == "http":
                # HTTP 模式没有浏览器内部的节奏控制，这里显式限速。
                time.sleep(random.uniform(args.min_interval, args.max_interval))
            if index % 10 == 0:
                elapsed = time.time() - started
                print(f"  进度 {index}/{len(themes)}，已用 {elapsed / 60:.1f} 分钟")
    finally:
        if fetcher is not None:
            fetcher.stop()

    print()
    stats = summarize(records)
    elapsed = time.time() - started
    print(
        f"抓取完成: 题材 {stats['themes']}，关系 {stats['stock_pairs']} 条，"
        f"非A股代码 {stats['invalid_codes']}（{', '.join(stats['invalid_samples']) or '-'}），"
        f"家数偏差 max={stats['count_diff_max']} avg={stats['count_diff_avg']}，"
        f"失败 {len(failed)}，耗时 {elapsed / 60:.1f} 分钟"
    )
    if failed:
        print("失败题材:", ", ".join(failed[:20]))

    if args.dry_run or args.limit:
        print("本次为样本/dry-run，跳过覆盖率阈值检查")
        if args.dry_run:
            print("dry-run：未写入数据库")
        return 0

    success_rate = stats["themes"] / max(1, len(themes))
    if success_rate < 0.95:
        print(f"题材成功率 {success_rate:.2%} 低于 95%，不写数据库")
        return 3
    if stats["stock_pairs"] < 5000:
        print(f"股票关系只有 {stats['stock_pairs']} 条，明显偏少，不写数据库")
        return 3

    trade_date = args.trade_date or datetime.now(SHANGHAI).date().isoformat()
    run_id = datetime.now(SHANGHAI).strftime("tgb-%Y%m%d-%H%M%S")
    result = save_with_retry(records, date.fromisoformat(trade_date), run_id)
    print(f"已写入数据库: {result}，trade_date={trade_date}, run_id={run_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
