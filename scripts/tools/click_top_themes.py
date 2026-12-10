"""纯 DrissionPage：依次点击左侧题材导航前 N 个根题材，解析并落库 theme_ext_*。

- 只点击左侧导航（根题材），不翻页、不遍历全部题材；
- 每个根题材点击后保存一份 HTML，按从左到右/从上到下的顺序；
- 股票统一映射为现有题材库的 sh/sz/bj + 6 位代码，名称优先复用 theme_stock；
- 任一步失败立即停止，不写库（避免不完整数据）。

运行（你自己的终端）：
    .\\.venv\\Scripts\\python.exe scripts\\tools\\click_top_themes.py --top 10

默认写入数据库；只想看结果不写库加 --dry-run。
"""

from __future__ import annotations

import argparse
import json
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
from app.services.theme_site_parser import parse_theme_page, save_theme_pages  # noqa: E402

DEFAULT_URL = "http://111.170.164.89:600/#/pages/ticaixiangqing/ticaixiangqing?id=9133228"
DEFAULT_PROFILE = ROOT / ".browser" / "theme_site_profile"
OUT_DIR = ROOT / "data" / "theme_site" / "roots"
RESUME_FILE = OUT_DIR / "payloads.jsonl"

NAV_LIST_JS = r"""
const limit = arguments[0] || 0;
const rows = [...document.querySelectorAll('.tsp-row')];
const picked = limit > 0 ? rows.slice(0, limit) : rows;
return picked.map((row, index) => ({
    index: index,
    name: (row.querySelector('.tsp-name')?.innerText || '').trim(),
    text: (row.innerText || '').trim().replace(/\s+/g, ' ').slice(0, 80),
}));
"""

CLICK_JS = r"""
const target = arguments[0];
for (const row of document.querySelectorAll('.tsp-row')) {
    const name = (row.querySelector('.tsp-name')?.innerText || '').trim();
    if (name === target) {
        row.scrollIntoView({ block: 'center', inline: 'nearest' });
        row.click();
        return true;
    }
}
return false;
"""

STATE_JS = r"""
const nav = (document.querySelector('.nav-so-name')?.innerText || '').trim();
const first = document.querySelector('[id^="subject-leaf-"]');
return nav + '|' + (first ? first.id : '') + '|' + (first ? (first.innerText || '').trim().slice(0, 40) : '');
"""

VIEW_MODE_JS = r"""
for (const el of document.querySelectorAll('span')) {
    const text = (el.innerText || '').trim();
    if (text === '详' || text === '缩' || text === '简') {
        return text;
    }
}
return '';
"""

CLICK_VIEW_JS = r"""
for (const el of document.querySelectorAll('span')) {
    const text = (el.innerText || '').trim();
    if (text === '详' || text === '缩' || text === '简') {
        const target = el.closest('.link-switch') || el;
        target.click();
        return text;
    }
}
return '';
"""

DETAILED_CHECK_JS = r"""
const rows = [...document.querySelectorAll('[id^="stock-leaf-"]')];
if (!rows.length) return false;
return rows.every(row =>
    (row.className || '').includes('tree-table-td1')
    && (row.querySelector('.s-name')?.innerText || '').trim().length > 0
);
"""


def safe_name(value: str, limit: int = 40) -> str:
    cleaned = re.sub(r"[\\/:*?\"<>|\s]+", "_", value).strip("_")
    return cleaned[:limit] or "theme"


HTML_INDEX_RE = re.compile(r"^(\d{3})_.*\.html$")


def rebuild_from_html() -> dict[int, dict]:
    """用已保存的 HTML 重建断点：只有解析有效（详视图）的页面才算完成。"""
    result: dict[int, dict] = {}
    for path in sorted(OUT_DIR.glob("*.html")):
        match = HTML_INDEX_RE.match(path.name)
        if not match:
            continue
        index = int(match.group(1)) - 1
        try:
            payload = parse_theme_page(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if payload_valid(payload):
            result[index] = payload
    return result


def wait_login(page, timeout: float) -> bool:
    if "login" not in (page.url or "").lower():
        return True
    print("检测到登录页：请在 Edge 窗口完成登录，脚本会等待。")
    deadline = time.time() + timeout
    while time.time() < deadline and "login" in (page.url or "").lower():
        time.sleep(2)
    return "login" not in (page.url or "").lower()


def ensure_detailed_view(page, timeout: float = 25.0) -> bool:
    """切到“详”视图，并以股票行是否具备树形层级/名称来确认渲染完成。"""
    deadline = time.time() + timeout
    previous = False
    while time.time() < deadline:
        current = bool(page.run_js(DETAILED_CHECK_JS))
        if current and previous:
            return True
        previous = current
        if not current:
            mode = page.run_js(VIEW_MODE_JS)
            if mode != "详":
                page.run_js(CLICK_VIEW_JS)
        time.sleep(1.0)
    return False


def payload_valid(payload: dict) -> bool:
    """简/缩视图会把股票挂到根节点、且没有名称，这类结果不能落库。"""
    stocks = payload.get("stocks") or []
    if not stocks:
        return False
    if any(not (stock.get("stock_name") or "").strip() for stock in stocks):
        return False
    parent_ids = {
        theme.get("parent_external_id")
        for theme in payload.get("themes") or []
        if theme.get("parent_external_id")
    }
    if any(stock.get("theme_external_id") in parent_ids for stock in stocks):
        return False
    return True


def load_resume() -> dict[str, dict]:
    payloads: dict[str, dict] = {}
    if not RESUME_FILE.exists():
        return payloads
    for line in RESUME_FILE.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        payload = record.get("payload")
        name = record.get("nav_name") or (payload or {}).get("theme", {}).get("name")
        if name and payload:
            payloads[name] = payload
    return payloads


def append_resume(nav_name: str, payload: dict) -> None:
    with RESUME_FILE.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"nav_name": nav_name, "payload": payload}, ensure_ascii=False) + "\n")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="点击左侧根题材并落库 theme_ext")
    parser.add_argument("--url", default=DEFAULT_URL, help="入口页面")
    parser.add_argument("--top", type=int, default=10, help="点击前 N 个根题材（--all 时忽略）")
    parser.add_argument("--all", action="store_true", help="抓取左侧全部题材")
    parser.add_argument("--fresh", action="store_true", help="忽略断点缓存，重新抓取")
    parser.add_argument("--profile", default=str(DEFAULT_PROFILE))
    parser.add_argument("--port", type=int, default=9411)
    parser.add_argument("--login-timeout", type=float, default=300.0)
    parser.add_argument("--wait", type=float, default=4.0, help="点击后等待表格刷新的秒数")
    parser.add_argument("--interval", type=float, default=2.5, help="每次点击之间的间隔秒数")
    parser.add_argument("--dry-run", action="store_true", help="只抓取解析，不写数据库")
    args = parser.parse_args(argv)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if args.fresh:
        for path in OUT_DIR.glob("*.html"):
            path.unlink()
        if RESUME_FILE.exists():
            RESUME_FILE.unlink()
    payloads: dict[int, dict] = rebuild_from_html()
    if payloads:
        print(f"从已保存 HTML 恢复 {len(payloads)} 个有效题材，将跳过", flush=True)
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
        time.sleep(2)
        if not ensure_detailed_view(page):
            print("初始页面无法切换到“详”视图，停止。")
            return 2

        targets = page.run_js(NAV_LIST_JS, 0 if args.all else args.top) or []
        targets = [item for item in targets if item.get("name")]
        if not args.all and len(targets) < args.top:
            print(f"只找到 {len(targets)} 个根题材，少于 {args.top} 个，停止。")
            return 2
        if not targets:
            print("没有找到左侧题材，停止。")
            return 2
        print(f"\n待点击的 {len(targets)} 个根题材：")
        for item in targets:
            print(f"  {item['index'] + 1:>3}. {item['name']}")

        for item in targets:
            name = item["name"]
            if item["index"] in payloads:
                print(f"\n[{item['index'] + 1}/{len(targets)}] 跳过（已完成）：{name}")
                continue
            before_state = page.run_js(STATE_JS)
            print(f"\n[{item['index'] + 1}/{len(targets)}] 点击：{name}", flush=True)
            clicked = bool(page.run_js(CLICK_JS, name))
            if not clicked:
                print(f"  没有找到导航项：{name}，停止。")
                return 2
            time.sleep(0.4)

            deadline = time.time() + 20
            changed = False
            while time.time() < deadline:
                time.sleep(1)
                state = page.run_js(STATE_JS)
                if state and state != before_state:
                    changed = True
                    break
            if not changed:
                current_state = page.run_js(STATE_JS) or ""
                current_nav = current_state.split("|", 1)[0]
                if current_nav and current_nav != name:
                    print(f"  点击后仍停留在“{current_nav}”，未切换到“{name}”，停止。")
                    return 2
                print(f"  当前就是该题材，页面无需变化：{name}")
            time.sleep(args.wait)
            if not ensure_detailed_view(page):
                debug_path = OUT_DIR / f"failed_{item['index'] + 1:03d}_{safe_name(name)}.html"
                debug_path.write_text(page.html or "", encoding="utf-8")
                print(f"  无法切换到“详”视图，已保存现场：{debug_path.name}，停止。")
                return 2
            time.sleep(0.8)

            html = page.html or ""
            path = OUT_DIR / f"{item['index'] + 1:03d}_{safe_name(name)}.html"
            path.write_text(html, encoding="utf-8")
            try:
                payload = parse_theme_page(html, url=page.url)
            except Exception as error:  # noqa: BLE001
                print(f"  解析失败：{type(error).__name__}: {error}，停止。")
                return 3
            if not payload_valid(payload):
                print("  解析结果异常（可能是简/缩视图）：股票名称为空或挂在了非叶子节点，停止。")
                return 3
            payloads[item["index"]] = payload
            append_resume(name, payload)
            print(
                f"  HTML: {path.name} | 根题材: {payload['theme']['name']} | "
                f"题材 {len(payload['themes'])} 个，股票 {len(payload['stocks'])} 只，"
                f"最大层级 {payload['depth_max']}"
            )
            time.sleep(args.interval)

    target_names = [item["name"] for item in targets]
    ordered = [payloads[item["index"]] for item in targets if item["index"] in payloads]
    missing = [
        item["name"] for item in targets if item["index"] not in payloads
    ]
    if missing:
        print(f"\n警告：{len(missing)} 个题材没有数据（{', '.join(missing[:5])}...），将只写入已完成的")

    # 股票应只挂在叶子题材下：如果某个股票直接挂在有子题材的节点上，给出提示。
    parent_ids = {theme["parent_external_id"] for theme in
                  (t for payload in ordered for t in payload["themes"])
                  if theme.get("parent_external_id")}
    bad = [
        stock for payload in ordered for stock in payload["stocks"]
        if stock["theme_external_id"] in parent_ids
    ]
    if bad:
        print(f"\n警告：{len(bad)} 条股票挂在非叶子题材下（仍会落库，但不符合“股票在叶子”的约定）")

    print(f"\n抓取完成：{len(ordered)} 个根题材，"
          f"题材 {sum(len(p['themes']) for p in ordered)} 个，"
          f"股票关系 {sum(len(p['stocks']) for p in ordered)} 条")

    if args.dry_run:
        print("dry-run：未写数据库")
        return 0

    saved = save_theme_pages(ordered, replace=True)
    print(f"已写入 theme_ext_*（未改动现有题材库）: {saved}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except BrowserLaunchError as error:
        print(error)
        sys.exit(3)
