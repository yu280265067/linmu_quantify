# 浏览器抓取层（DrissionPage）使用说明

`app/services/browser_fetcher.py` 是一个与站点无关的浏览器抓取封装，用于**登录墙、验证码、前端渲染、接口签名/加密**等无法用纯 HTTP 稳定获取的页面。题材库同步（`scripts/sync_tgb_themes.py --engine browser`）就是它的第一个使用者。

## 设计要点

| 能力 | 说明 |
|---|---|
| 持久化登录 | `profile_dir` 指向本地浏览器 profile，人工登录一次，之后复用 |
| 人工登录兜底 | `ensure_login(url, is_logged_in)`：被跳登录时提示人工完成验证码，轮询等待 |
| 页面就绪等待 | 支持 `wait_text` / `wait_selector`，避免拿到未渲染完的 HTML |
| 拟人节奏 | 每页随机 `min_interval` ~ `max_interval` 秒 |
| 自动重启 | 每 `restart_every` 页重启浏览器，避免内存/句柄增长 |
| 风控识别 | 跳登录、`sso.`、验证码/限流关键字 → 抛 `BrowserBlockedError`，调用方立即停止 |
| 失败重试 | 单页失败重试并退避，连续失败重启浏览器 |

## 基本用法

```python
from pathlib import Path
from app.services.browser_fetcher import BrowserFetcher, BrowserSettings

settings = BrowserSettings(
    profile_dir=Path(".browser/edge_profile"),
    port=9410,
    headless=False,
    min_interval=2.5,
    max_interval=4.5,
    restart_every=80,
)

with BrowserFetcher(settings) as browser:
    browser.ensure_login(
        "https://example.com/list",
        lambda url: "login" not in url,
    )
    html = browser.fetch_html(
        "https://example.com/detail/1",
        wait_text="关联个股",            # 等页面出现某段文字
        # wait_selector="div.stock-table",  # 或者等 CSS 选择器
    )
```

## 接入一个新站点的步骤

1. 确定入口 URL 和登录判断（URL 是否包含 `login`/`sso`）。
2. 用 `ensure_login()` 处理一次性人工登录，profile 持久化。
3. 找到列表页/详情页的 URL 规律；列表页如果没有 API，可直接抓 HTML 解析链接。
4. `fetch_html()` 取页面，`lxml` 解析目标字段。
5. 加校验：解析条数、字段格式、与页面汇总值对比。
6. 落库用单事务 + 覆盖率阈值，失败不覆盖旧数据。
7. 控制节奏，遵守站点 robots 与 ToS；被风控立即停止，不要硬刷。

## 什么时候用浏览器、什么时候用 HTTP

| 场景 | 建议 |
|---|---|
| 服务端渲染 + 登录只靠 Cookie | 可先用 HTTP（快），但注意 TLS 指纹差异 |
| 前端渲染 / 接口签名 / 严格风控 | 浏览器模式 |
| 页面需要点击/翻页/懒加载 | 浏览器模式 |
| 大批量、低频、公开数据 | HTTP + 限速 |

## 每日热门题材（推荐日常用法）

```powershell
.\.venv\Scripts\python.exe scripts\themes\tgb_browser_top10.py --save-db
```

只抓榜单前 10 个题材并局部覆盖，约 2-3 分钟；其余题材的成分关系保持不变。

## 题材库的两种引擎

```powershell
# 浏览器模式（默认）：真实浏览器逐页打开，约 20-30 分钟
.\.venv\Scripts\python.exe scripts\themes\sync_tgb_themes.py --engine browser

# 先抓 3 个验证
.\.venv\Scripts\python.exe scripts\themes\sync_tgb_themes.py --engine browser --limit 3 --dry-run

# HTTP 模式：复用 Cookie，约 14 分钟
.\.venv\Scripts\python.exe scripts\themes\sync_tgb_themes.py --engine http
```

浏览器模式不需要 `.secrets/tgb_cookies.json`；登录态在 `.browser/edge_profile` 里。
浏览器模式默认**不发任何 HTTP 请求**：题材 ID 从 `/ticai/ranking` 页面的链接解析，失败则用本地缓存；
只有显式加 `--allow-http-list` 才会调用榜单接口。
