"""探测另一个题材站点（纯 DrissionPage，不做任何 HTTP 请求）。

目标页面：http://111.170.164.89:600/#/pages/ticaixiangqing/ticaixiangqing?id=9133228
（SPA，hash 路由；题材详情页）

本脚本只做一件事：打开该页面一次，等页面渲染，打印页面结构（标题/表格/列表/候选元素/可见文本），
并保存 HTML / 截图供后续解析。

运行（你自己的终端）：
    .\\.venv\\Scripts\\python.exe scripts\\tools\\probe_theme_site.py

首次运行如果遇到登录页，脚本会等你手动登录（默认最多 300 秒）。

注意：
- 不 import requests，不发任何直接 HTTP 请求；
- 只导航一次，不点击、不翻页、不批量访问；
- 如果页面有登录/验证码，会提示你手动处理。
"""

from __future__ import annotations

import argparse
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

DEFAULT_URL = "http://111.170.164.89:600/#/pages/ticaixiangqing/ticaixiangqing?id=9133228"
DEFAULT_PROFILE = ROOT / ".browser" / "theme_site_profile"
OUT_DIR = ROOT / "data" / "theme_site"

# 在页面里按“位置 + 文本”找左侧候选列表；只读 DOM，不改页面。
LEFT_ITEMS_JS = r"""
const vw = window.innerWidth;
const seen = new Set();
const items = [];
for (const el of document.querySelectorAll('body *')) {
    const text = (el.innerText || '').trim();
    if (!text || text.length > 40) continue;
    if (el.children.length > 1) continue;
    const rect = el.getBoundingClientRect();
    if (rect.width < 8 || rect.height < 8) continue;
    if (rect.left < 0 || rect.left > vw * 0.40) continue;
    if (rect.top < 40 || rect.bottom > window.innerHeight + 300) continue;
    if (seen.has(text)) continue;
    seen.add(text);
    items.push({
        tag: el.tagName,
        cls: (el.className || '').toString().slice(0, 60),
        text: text,
        top: Math.round(rect.top),
        left: Math.round(rect.left),
    });
}
items.sort((a, b) => a.top - b.top || a.left - b.left);
return items.slice(0, 80);
"""

# 详情页结构扫描：标题、表格、列表、关键词元素。
STRUCT_JS = r"""
const headings = [...document.querySelectorAll('h1,h2,h3,h4')]
    .map(e => (e.innerText || '').trim()).filter(Boolean).slice(0, 30);
const tables = [...document.querySelectorAll('table')].map(t => {
    const head = t.rows.length ? [...t.rows[0].cells].map(c => (c.innerText || '').trim()) : [];
    return { rows: t.rows.length, head: head.slice(0, 12) };
}).slice(0, 10);
const lis = [...document.querySelectorAll('li')]
    .map(e => (e.innerText || '').trim().replace(/\s+/g, ' '))
    .filter(Boolean).slice(0, 60);
const keywordSel = '[class*="stock"],[class*="ticai"],[class*="detail"],[class*="list"],[class*="item"],[class*="name"],[class*="price"],[class*="percent"]';
const keywords = [...document.querySelectorAll(keywordSel)].slice(0, 80).map(e => ({
    tag: e.tagName,
    cls: (e.className || '').toString().slice(0, 70),
    text: (e.innerText || '').trim().replace(/\s+/g, ' ').slice(0, 100),
})).filter(x => x.text);
return { headings, tables, lis, keywords };
"""


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="纯 DrissionPage 探测题材站点页面结构")
    parser.add_argument("--url", default=DEFAULT_URL, help="目标页面")
    parser.add_argument("--profile", default=str(DEFAULT_PROFILE), help="浏览器 profile 目录")
    parser.add_argument("--port", type=int, default=9411, help="浏览器调试端口")
    parser.add_argument("--wait", type=float, default=6.0, help="页面加载后额外等待秒数（等 SPA 渲染）")
    parser.add_argument("--login-timeout", type=float, default=300.0, help="等待手动登录的最长秒数")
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
        print(f"打开页面（仅一次）: {args.url}", flush=True)
        try:
            page.get(args.url, timeout=settings.page_timeout)
        except Exception as error:  # noqa: BLE001
            print(f"打开页面失败：{type(error).__name__}: {error}")
            return 2

        time.sleep(2)
        if "login" in (page.url or "").lower():
            print("检测到登录页：请在打开的 Edge 窗口里完成登录（含验证码），脚本会等待。")
            deadline = time.time() + args.login_timeout
            while time.time() < deadline and "login" in (page.url or "").lower():
                time.sleep(2)
            if "login" in (page.url or "").lower():
                print(f"等待登录超过 {args.login_timeout:.0f} 秒，停止。当前地址: {page.url}")
                return 2
            print("登录完成，当前地址:", page.url)
            time.sleep(args.wait)
        else:
            time.sleep(args.wait)

        print("title:", page.title)
        print("url:", page.url)

        html = page.html or ""
        (OUT_DIR / "home.html").write_text(html, encoding="utf-8")
        print(f"HTML 已保存: {OUT_DIR / 'home.html'}（{len(html)} 字符）")

        try:
            page.get_screenshot(path=str(OUT_DIR / "home.png"))
            print(f"截图已保存: {OUT_DIR / 'home.png'}")
        except Exception as error:  # noqa: BLE001
            print(f"截图失败（不影响解析）: {type(error).__name__}: {error}")

        try:
            items = page.run_js(LEFT_ITEMS_JS) or []
        except Exception as error:  # noqa: BLE001
            print(f"执行左侧元素提取 JS 失败: {type(error).__name__}: {error}")
            items = []

        print(f"\n左侧候选元素（{len(items)} 个，按位置排序，前 40）：")
        for item in items[:40]:
            print(
                f"  {item['text']}  "
                f"[{item['tag']} .{item['cls']}] top={item['top']} left={item['left']}"
            )

        try:
            structure = page.run_js(STRUCT_JS) or {}
        except Exception as error:  # noqa: BLE001
            print(f"结构扫描 JS 失败: {type(error).__name__}: {error}")
            structure = {}

        headings = structure.get("headings") or []
        print(f"\n标题元素（{len(headings)}）：")
        for text in headings:
            print(f"  {text}")

        tables = structure.get("tables") or []
        print(f"\n表格（{len(tables)}）：")
        for index, table in enumerate(tables, start=1):
            print(f"  表{index}: 行数={table.get('rows')} 表头={table.get('head')}")

        lis = structure.get("lis") or []
        print(f"\n列表项（{len(lis)}，前 30）：")
        for text in lis[:30]:
            print(f"  {text[:120]}")

        keywords = structure.get("keywords") or []
        print(f"\n关键词元素（{len(keywords)}，前 30）：")
        for item in keywords[:30]:
            print(f"  {item['text'][:80]}  [{item['tag']} .{item['cls']}]")

        try:
            body_text = page.run_js("return document.body.innerText") or ""
        except Exception:  # noqa: BLE001
            body_text = ""
        print("\n页面可见文本（前 2500 字）：")
        print(body_text[:2500])

    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except BrowserLaunchError as error:
        print(error)
        sys.exit(3)
