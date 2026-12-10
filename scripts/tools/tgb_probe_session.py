"""登录并导出 Cookie，供题材同步的 HTTP 引擎使用（可选工具）。

平时用浏览器引擎（scripts/themes/tgb_browser_top10.py）不需要它；
只有想改用 `sync_tgb_themes.py --engine http` 的快速模式时，才需要先跑一次。

运行（你自己的终端）：
    .\\.venv\\Scripts\\python.exe scripts\\tools\\tgb_probe_session.py

流程：
1. 用 BrowserFetcher 启动 Edge（复用 .browser/edge_profile 登录态）；
2. 打开题材 290，若未登录会提示你手动登录；
3. 解析页面并导出 Cookie 到 .secrets/tgb_cookies.json（已 gitignore）；
4. 用 requests + 同一 Cookie/UA 请求榜单接口和 2 个详情页做验证。
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.services.browser_fetcher import BrowserFetcher, BrowserSettings  # noqa: E402
from app.services.tgb_page_parser import parse_detail_text  # noqa: E402

COOKIE_FILE = ROOT / ".secrets" / "tgb_cookies.json"
PROFILE = ROOT / ".browser" / "edge_profile"
DETAIL_URL = "https://www.tgb.cn/ticai/detail/290"
LIST_URL = "https://www.tgb.cn/ticai/getTiCaiList"


def main() -> int:
    settings = BrowserSettings(
        profile_dir=PROFILE,
        port=9409,
        min_interval=2.0,
        max_interval=3.0,
    )
    with BrowserFetcher(settings) as browser:
        browser.ensure_login(DETAIL_URL, lambda url: "sso.tgb.cn" not in url)
        html = browser.fetch_html(DETAIL_URL, wait_text="关联个股")
        data = parse_detail_text(html)
        print(
            f"浏览器解析: {data['name']} | 关联个股 {data['stock_count']} 只"
            f"（原始 {data['row_count']} 行）"
        )

        page = browser.page
        user_agent = page.user_agent
        cookies = page.cookies(all_info=True)
        jar = {
            cookie["name"]: cookie["value"]
            for cookie in cookies
            if "tgb.cn" in cookie.get("domain", "")
        }
        COOKIE_FILE.parent.mkdir(parents=True, exist_ok=True)
        COOKIE_FILE.write_text(
            json.dumps({"user_agent": user_agent, "cookies": jar}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"Cookie 已保存: {COOKIE_FILE}（{len(jar)} 条）")

    session = requests.Session()
    session.headers.update({"User-Agent": user_agent, "Referer": "https://www.tgb.cn/ticai/ranking"})
    for name, value in jar.items():
        session.cookies.set(name, value, domain=".tgb.cn")

    response = session.get(LIST_URL, timeout=20)
    print("榜单接口:", response.status_code)
    if response.ok:
        payload = response.json()
        themes = (payload.get("dto") or {}).get("list") or []
        print("  题材数量:", len(themes))

    for material_seq in (2, 48):
        time.sleep(2)
        response = session.get(
            f"https://www.tgb.cn/ticai/detail/{material_seq}", timeout=20, allow_redirects=True
        )
        print(
            f"\n详情 {material_seq}: status={response.status_code} "
            f"final={response.url} len={len(response.text)}"
        )
        if "sso.tgb.cn" in response.url:
            print("  -> Cookie 不足以访问详情（被跳登录）")
            continue
        detail = parse_detail_text(response.text)
        print(
            f"  -> {detail['name']} | 关联个股 {detail['stock_count']} 只 | "
            f"涨跌家数 {detail['summary'].get('涨/跌家数')}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
