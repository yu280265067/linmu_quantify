"""可复用的浏览器抓取层（DrissionPage）。

适用场景：登录墙、验证码、前端渲染、接口签名/加密、需要真实浏览器指纹的站点。
不依赖站点 API，按“打开页面 → 等元素 → 取 HTML”的方式工作。

用法：

    from app.services.browser_fetcher import BrowserFetcher, BrowserSettings

    settings = BrowserSettings(profile_dir=Path(".browser/edge_profile"), port=9410)
    with BrowserFetcher(settings) as browser:
        browser.ensure_login("https://example.com/list", lambda url: "login" not in url)
        html = browser.fetch_html("https://example.com/detail/1", wait_text="关联个股")

约定：
- 首次运行需要人工登录一次（持久化 profile 保存登录态）；
- 每个页面之间随机间隔，模拟人工节奏；
- 检测到登录跳转/验证码/限流关键字会抛 BrowserBlockedError，调用方应立即停止；
- 每 N 页重启浏览器，避免长时间运行的内存/句柄增长。
"""

from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass
from pathlib import Path

from DrissionPage import ChromiumOptions, ChromiumPage

logger = logging.getLogger("uvicorn.error")

EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]
CHROME_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]

BLOCK_MARKERS = (
    "访问过于频繁",
    "访问频繁",
    "请求过于频繁",
    "请稍后再试",
    "人机验证",
    "安全验证",
    "滑动验证",
    "完成验证",
    "当前IP",
)


class BrowserBlockedError(RuntimeError):
    """登录失效、验证码、限流或风控页面。"""


class BrowserLaunchError(RuntimeError):
    """浏览器进程无法启动（profile/端口被占用、环境限制等）。"""


@dataclass
class BrowserSettings:
    browser_path: str | None = None
    profile_dir: Path | None = None
    port: int = 9410
    headless: bool = False
    min_interval: float = 2.5
    max_interval: float = 4.5
    page_timeout: float = 25.0
    wait_timeout: float = 15.0
    restart_every: int = 80
    retries: int = 2


def find_browser() -> str | None:
    for path in EDGE_CANDIDATES + CHROME_CANDIDATES:
        if Path(path).exists():
            return path
    return None


class BrowserFetcher:
    def __init__(self, settings: BrowserSettings | None = None):
        self.settings = settings or BrowserSettings()
        self._page: ChromiumPage | None = None
        self._fetched = 0

    # ------------------------------------------------------------------ lifecycle

    def start(self) -> None:
        settings = self.settings
        browser_path = settings.browser_path or find_browser()
        if not browser_path:
            raise RuntimeError("没有找到 Edge/Chrome，请用 browser_path 指定可执行文件")

        options = ChromiumOptions()
        options.set_browser_path(browser_path)
        if settings.profile_dir is not None:
            settings.profile_dir.mkdir(parents=True, exist_ok=True)
            options.set_user_data_path(str(settings.profile_dir))
        if settings.port:
            options.set_local_port(settings.port)
        else:
            options.auto_port()
        if settings.headless:
            options.headless()
        options.set_argument("--no-first-run")
        options.set_argument("--no-default-browser-check")
        options.set_argument("--disable-popup-blocking")

        logger.info("browser fetcher launching %s (port=%s, headless=%s)",
                    browser_path, settings.port, settings.headless)
        try:
            self._page = ChromiumPage(options)
        except Exception as error:  # noqa: BLE001
            raise BrowserLaunchError(
                f"浏览器启动失败（端口 {settings.port}）：{error}\n"
                "请关闭残留的 Edge/Chrome 窗口后重试，或换一个端口：--port 9412"
            ) from error
        self._fetched = 0

    def stop(self) -> None:
        if self._page is not None:
            try:
                self._page.quit()
            except Exception:  # noqa: BLE001
                logger.warning("browser fetcher quit failed", exc_info=True)
            self._page = None

    def restart(self) -> None:
        logger.info("browser fetcher restarting after %d pages", self._fetched)
        self.stop()
        time.sleep(2)
        self.start()

    def __enter__(self) -> "BrowserFetcher":
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()

    # ------------------------------------------------------------------ actions

    @property
    def page(self) -> ChromiumPage:
        if self._page is None:
            raise RuntimeError("BrowserFetcher 尚未启动，请先调用 start()")
        return self._page

    @property
    def current_url(self) -> str:
        return self.page.url or ""

    def ensure_login(self, url: str, is_logged_in, max_wait_seconds: int = 600) -> None:
        """打开页面；如果被跳登录，提示人工登录并等待登录完成。"""
        self.page.get(url, timeout=self.settings.page_timeout)
        if is_logged_in(self.current_url):
            return
        print("\n检测到登录墙：请在打开的浏览器里完成登录（含验证码）。")
        deadline = time.time() + max_wait_seconds
        while time.time() < deadline:
            try:
                input("登录完成后回到这个终端，按回车继续...")
            except EOFError as error:
                raise BrowserBlockedError("需要人工登录，但当前运行环境无法交互输入") from error
            self.page.get(url, timeout=self.settings.page_timeout)
            if is_logged_in(self.current_url):
                print("登录成功:", self.current_url)
                return
            print("仍然不是登录后的页面，当前地址:", self.current_url)
        raise BrowserBlockedError("等待登录超时")

    def fetch_html(
        self,
        url: str,
        wait_text: str | None = None,
        wait_selector: str | None = None,
    ) -> str:
        """打开页面、等待目标元素、返回 HTML。失败会重试并可能重启浏览器。"""
        last_error: Exception | None = None
        for attempt in range(1, self.settings.retries + 2):
            try:
                if self._fetched and self._fetched % self.settings.restart_every == 0:
                    self.restart()
                self.page.get(url, timeout=self.settings.page_timeout)
                current = self.current_url
                if "sso." in current or "login" in current.lower():
                    raise BrowserBlockedError(f"被跳转到登录页：{current}")
                if "captcha" in current.lower() or "/verify" in current.lower():
                    raise BrowserBlockedError(f"被跳转到验证页：{current}")
                if wait_text:
                    try:
                        self.page.ele(f"text:{wait_text}", timeout=self.settings.wait_timeout)
                    except Exception:  # noqa: BLE001
                        logger.warning("等待文本 %r 超时: %s", wait_text, url)
                if wait_selector:
                    try:
                        self.page.ele(f"css:{wait_selector}", timeout=self.settings.wait_timeout)
                    except Exception:  # noqa: BLE001
                        logger.warning("等待选择器 %r 超时: %s", wait_selector, url)
                html = self.page.html or ""
                if not html:
                    raise RuntimeError("页面 HTML 为空")
                for marker in BLOCK_MARKERS:
                    if marker in html:
                        raise BrowserBlockedError(f"页面出现风控标记：{marker}")
                self._fetched += 1
                time.sleep(random.uniform(self.settings.min_interval, self.settings.max_interval))
                return html
            except BrowserBlockedError:
                raise
            except Exception as error:  # noqa: BLE001
                last_error = error
                logger.warning("抓取失败（第 %d 次）%s: %s", attempt, url, error)
                time.sleep(3 * attempt)
                if attempt >= self.settings.retries + 1:
                    self.restart()
        raise RuntimeError(f"抓取失败：{url} -> {last_error}")
