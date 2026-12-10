"""纯 DrissionPage：打开题材页，点击左侧题材列表中的目标题材，保存更新后的 HTML。

用途：验证多级题材表格。脚本只点击一次（默认“密码安全”），不翻页、不批量访问。

运行（你自己的终端）：
    .\\.venv\\Scripts\\python.exe scripts\\tools\\click_theme_list.py

可选：
    --target 密码安全
    --url http://111.170.164.89:600/#/
    --save            点击后直接解析并写入 theme_ext（独立表）
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.services.browser_fetcher import (  # noqa: E402
    BrowserFetcher,
    BrowserLaunchError,
    BrowserSettings,
)
from app.services.theme_site_parser import parse_theme_page, save_theme_page  # noqa: E402

DEFAULT_URL = "http://111.170.164.89:600/#/pages/ticaixiangqing/ticaixiangqing?id=9133228"
HOME_URL = "http://111.170.164.89:600/#/"
DEFAULT_PROFILE = ROOT / ".browser" / "theme_site_profile"
OUT_DIR = ROOT / "data" / "theme_site"

# 在左侧区域按精确文本点击；点击叶子节点上方 3 层的容器，确保触发 uni-app 事件。
CLICK_JS = r"""
const target = arguments[0];
const vw = window.innerWidth;
for (const el of document.querySelectorAll('body *')) {
    if ((el.innerText || '').trim() !== target) continue;
    if (el.children.length > 0) continue;
    const rect = el.getBoundingClientRect();
    if (rect.width < 5 || rect.height < 5) continue;
    if (rect.left > vw * 0.55) continue;
    let node = el;
    for (let i = 0; i < 3 && node; i++) node = node.parentElement;
    (node || el).click();
    return true;
}
return false;
"""

LEFT_ITEMS_JS = r"""
const vw = window.innerWidth;
const seen = new Set();
const items = [];
for (const el of document.querySelectorAll('body *')) {
    const text = (el.innerText || '').trim();
    if (!text || text.length > 30) continue;
    if (el.children.length > 0) continue;
    const rect = el.getBoundingClientRect();
    if (rect.width < 8 || rect.height < 8) continue;
    if (rect.left < 0 || rect.left > vw * 0.45) continue;
    if (seen.has(text)) continue;
    seen.add(text);
    items.push({ text: text, top: Math.round(rect.top), left: Math.round(rect.left) });
}
items.sort((a, b) => a.top - b.top || a.left - b.left);
return items.slice(0, 40);
"""


def wait_login(page, timeout: float) -> bool:
    if "login" not in (page.url or "").lower():
        return True
    print("检测到登录页：请在 Edge 窗口完成登录，脚本会等待。")
    deadline = time.time() + timeout
    while time.time() < deadline and "login" in (page.url or "").lower():
        time.sleep(2)
    return "login" not in (page.url or "").lower()


def subject_name(page) -> str:
    for selector in ("css:.nav-so-name", "css:.subject-name"):
        try:
            ele = page.ele(selector, timeout=2)
            if ele is not None:
                text = (ele.text or "").strip()
                if text:
                    return text
        except Exception:  # noqa: BLE001
            continue
    return ""


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="点击题材列表中的目标题材并保存 HTML")
    parser.add_argument("--url", default=DEFAULT_URL, help="入口页面")
    parser.add_argument("--target", default="密码安全", help="要点击的题材名称")
    parser.add_argument("--profile", default=str(DEFAULT_PROFILE))
    parser.add_argument("--port", type=int, default=9411)
    parser.add_argument("--login-timeout", type=float, default=300.0)
    parser.add_argument("--wait", type=float, default=5.0, help="点击后额外等待秒数")
    parser.add_argument("--save", action="store_true", help="解析并写入 theme_ext")
    args = parser.parse_args(argv)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    settings = BrowserSettings(
        profile_dir=Path(args.profile),
        port=args.port,
        min_interval=2.0,
        max_interval=3.0,
        page_timeout=45,
        wait_timeout=20,
    )

    with BrowserFetcher(settings) as browser:
        page = browser.page
        try:
            page.set.window.size(1680, 1000)
        except Exception:  # noqa: BLE001
            pass

        print(f"打开入口页: {args.url}", flush=True)
        page.get(args.url, timeout=settings.page_timeout)
        time.sleep(3)
        if not wait_login(page, args.login_timeout):
            print("等待登录超时，停止。")
            return 2
        time.sleep(3)
        before = subject_name(page)
        before_url = page.url
        print("点击前题材:", before or "(空)")

        clicked = False
        try:
            clicked = bool(page.run_js(CLICK_JS, args.target))
        except Exception as error:  # noqa: BLE001
            print(f"JS 点击失败: {type(error).__name__}: {error}")
        if not clicked:
            print(f"没有在左侧找到“{args.target}”，当前左侧候选：")
            try:
                for item in page.run_js(LEFT_ITEMS_JS) or []:
                    print("  ", item)
            except Exception:  # noqa: BLE001
                pass
            print("如果列表在别的页面，可用 --url " + HOME_URL)
            return 2

        print(f"已点击“{args.target}”，等待表格更新 ...", flush=True)
        deadline = time.time() + 20
        changed = False
        while time.time() < deadline:
            time.sleep(1)
            current = subject_name(page)
            if page.url != before_url:
                changed = True
                print("点击后 URL:", page.url)
                print("点击后题材:", current or "(空)")
                break
            if current and current != before:
                changed = True
                print("点击后题材:", current)
                break
        if not changed:
            print("题材名没有变化，可能点击未生效；仍继续保存当前页面。")
        time.sleep(args.wait)

        html = page.html or ""
        (OUT_DIR / "clicked.html").write_text(html, encoding="utf-8")
        try:
            page.get_screenshot(path=str(OUT_DIR / "clicked.png"))
        except Exception:  # noqa: BLE001
            pass
        print(f"URL: {page.url}")
        (OUT_DIR / "clicked_url.txt").write_text(page.url, encoding="utf-8")
        print(f"HTML 已保存: {OUT_DIR / 'clicked.html'}")
        print(f"截图已保存: {OUT_DIR / 'clicked.png'}")
        print(f"URL 已保存: {OUT_DIR / 'clicked_url.txt'}")

        payload = parse_theme_page(html, url=page.url)
        print(f"\n解析：题材 {len(payload['themes'])} 个，股票 {len(payload['stocks'])} 只，最大层级 {payload['depth_max']}")
        for theme in payload["themes"]:
            print(
                f"  [题材] depth={theme['depth']} {theme['name']} ({theme['external_id']}) "
                f"parent={theme['parent_external_id']} path={theme['path']} 涨跌={theme['pct_chg']}"
            )
        for stock in payload["stocks"][:10]:
            print(
                f"  [股票] depth={stock['depth']} {stock['stock_code']} {stock['stock_name']} "
                f"{stock['pct_chg']} | {stock['market_cap_text']}"
            )
        if args.save:
            saved = save_theme_page(payload, url=page.url)
            print(f"已写入 theme_ext: {saved}")

    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except BrowserLaunchError as error:
        print(error)
        sys.exit(3)
