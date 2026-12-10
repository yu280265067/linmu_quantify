"""解析 111.170.164.89:600 题材详情页（uni-app 树形表格）。

页面结构（已通过保存的 HTML 确认）：
- 题材行: id="subject-leaf-<id>", class 含 tree-table-td1-<depth>
- 股票行: id="stock-leaf-<code>", class 含 tree-table-td1-<depth>
- 表头: .subject-name / .sm-rate / .sm-chip / .subject-description-text
- 统计: .trend-item .text（N个上涨趋势 / N个下跌趋势 / 上涨动能X%）

落库使用独立表 theme_ext / theme_ext_stock / theme_ext_run，
不读写现有 theme / theme_stock 表。
"""

from __future__ import annotations

import re
import time
from datetime import datetime
from typing import Any

import duckdb
from lxml import html as lxml_html

from app.services.theme_service import DATABASE_PATH

SOURCE = "site_111"
_ROW_ID_RE = re.compile(r"^(subject|stock)-leaf-(\d+)$")
_DEPTH_RE = re.compile(r"tree-table-td1-(\d+)")
_PCT_RE = re.compile(r"([+-]?\d+(?:\.\d+)?)\s*%")
_CAP_RE = re.compile(r"(\d+(?:\.\d+)?)\s*亿")
_UP_RE = re.compile(r"(\d+)\s*个上涨趋势")
_DOWN_RE = re.compile(r"(\d+)\s*个下跌趋势")
_LIMIT_RE = re.compile(r"(\d+)\s*个涨停")


def _clean(value: str | None) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def _to_float(value: str | None) -> float | None:
    if value is None:
        return None
    match = _PCT_RE.search(value)
    return float(match.group(1)) if match else None


def to_canonical_code(code: str) -> str | None:
    """6 位代码 -> 现有题材库使用的 sh/sz/bj 前缀格式。"""
    raw = (code or "").strip()
    if not re.fullmatch(r"\d{6}", raw):
        return None
    if raw.startswith("920"):
        return f"bj{raw}"
    if raw[0] == "6":
        return f"sh{raw}"
    if raw[0] in "03":
        return f"sz{raw}"
    if raw[0] in "48":
        return f"bj{raw}"
    return None


def _root_id_from_url(url: str) -> str | None:
    """从详情页 URL 的 ?id= 取根题材 id（根节点不在树行里时使用）。"""
    if not url or "?" not in url:
        return None
    query = url.split("?", 1)[1]
    for part in query.split("&"):
        if part.startswith("id="):
            value = part[3:].strip()
            return value or None
    return None


def _first_text(tree, xpath: str) -> str:
    for node in tree.xpath(xpath):
        text = _clean(node.text_content())
        if text:
            return text
    return ""


def _row_depth(node) -> int:
    match = _DEPTH_RE.search(node.get("class") or "")
    return int(match.group(1)) if match else 1


def _row_name(node) -> str:
    return _first_text(node, ".//*[contains(@class,'s-name')]")


def _row_pct(node) -> float | None:
    text = _first_text(node, ".//*[contains(@class,'rise-fall-label')]")
    return _to_float(text)


def parse_theme_page(html: str, url: str = "") -> dict[str, Any]:
    tree = lxml_html.fromstring(html)

    header_name = _first_text(tree, "//*[contains(@class,'nav-so-name')]")
    if not header_name:
        header_name = _first_text(tree, "//*[contains(@class,'subject-name')]")
    header_pct = _to_float(_first_text(tree, "//*[contains(@class,'sm-rate')]"))
    header_limit = _LIMIT_RE.search(_first_text(tree, "//*[contains(@class,'sm-chip')]"))
    description = _first_text(tree, "//*[contains(@class,'subject-description-text')]")
    description = re.sub(r"\.{2,}.*$", "", description).replace("详细介绍>", "").strip()

    trend_texts = [
        _clean(node.text_content())
        for node in tree.xpath("//*[contains(@class,'trend-item')]//*[contains(@class,'text')]")
    ]
    joined = " ".join(trend_texts)
    up_match = _UP_RE.search(joined)
    down_match = _DOWN_RE.search(joined)
    momentum = ""
    for text in trend_texts:
        if "上涨动能" in text:
            momentum = text.replace("上涨动能", "").strip()

    rows = tree.xpath(
        "//*[starts-with(@id,'subject-leaf-') or starts-with(@id,'stock-leaf-')]"
    )
    themes: list[dict] = []
    stocks: list[dict] = []
    stack: dict[int, dict] = {}

    # 页面根题材（导航标题）可能不在树行里：例如点开“密码安全”后，
    # 表格里只有它的子题材（depth>=2），根题材只在 .nav-so-name 中。
    root_row = None
    for node in rows:
        if (node.get("id") or "").startswith("subject-leaf-") \
                and _row_depth(node) == 1 and _row_name(node) == header_name:
            root_row = node
            break

    skip_id = None
    if root_row is not None:
        root = {
            "external_id": _ROW_ID_RE.match(root_row.get("id") or "").group(2),
            "name": header_name or _row_name(root_row),
            "depth": 1,
            "parent_external_id": None,
            "path": header_name or _row_name(root_row),
            "pct_chg": _row_pct(root_row),
            "limit_up_count": None,
            "up_trends": None,
            "down_trends": None,
            "momentum": None,
            "description": None,
        }
        skip_id = root_row.get("id")
    else:
        root_name = header_name or "根题材"
        root = {
            "external_id": f"root:{root_name}",
            "name": root_name,
            "depth": 1,
            "parent_external_id": None,
            "path": root_name,
            "pct_chg": None,
            "limit_up_count": None,
            "up_trends": None,
            "down_trends": None,
            "momentum": None,
            "description": None,
        }
    themes.append(root)
    stack[1] = root
    root["pct_chg"] = header_pct if header_pct is not None else root["pct_chg"]
    root["limit_up_count"] = int(header_limit.group(1)) if header_limit else None
    root["up_trends"] = int(up_match.group(1)) if up_match else None
    root["down_trends"] = int(down_match.group(1)) if down_match else None
    root["momentum"] = momentum or None
    root["description"] = description or None

    for node in rows:
        if skip_id and node.get("id") == skip_id:
            continue
        match = _ROW_ID_RE.match(node.get("id") or "")
        if not match:
            continue
        kind, external_id = match.group(1), match.group(2)
        depth = _row_depth(node)
        name = _row_name(node)
        pct = _row_pct(node)

        if kind == "stock":
            if "tree-table-td1" not in (node.get("class") or ""):
                raise ValueError(
                    f"股票行 {external_id} 缺少树形层级（页面可能处于“简/缩”视图，请切到“详”）"
                )
            if not name:
                raise ValueError(f"股票行 {external_id} 没有名称（页面可能处于“简/缩”视图）")

        if kind == "subject":
            parent = stack.get(depth - 1) or root
            theme = {
                "external_id": external_id,
                "name": name or f"题材{external_id}",
                "depth": depth,
                "parent_external_id": parent["external_id"],
                "path": f"{parent['path']} > {name}",
                "pct_chg": pct,
                "limit_up_count": None,
                "up_trends": None,
                "down_trends": None,
                "momentum": None,
                "description": None,
            }
            themes.append(theme)
            stack[depth] = theme
            for old_depth in [d for d in stack if d > depth]:
                del stack[old_depth]
            continue

        parent = stack.get(depth - 1)
        if parent is None:
            for candidate_depth in sorted(stack, reverse=True):
                if candidate_depth < depth:
                    parent = stack[candidate_depth]
                    break
        parent = parent or root
        reason_node = node.getparent().xpath(".//*[contains(@class,'reason-text')]")
        reason = _clean(reason_node[0].text_content()) if reason_node else ""
        cap_match = _CAP_RE.search(reason)
        market_cap_text = cap_match.group(0).replace(" ", "") if cap_match else None
        market_cap_yi = float(cap_match.group(1)) if cap_match else None
        if cap_match:
            reason = _clean(reason.replace(cap_match.group(0), ""))
        stocks.append(
            {
                "stock_code": to_canonical_code(external_id) or external_id,
                "stock_code_raw": external_id,
                "stock_name": name,
                "pct_chg": pct,
                "reason": reason or None,
                "market_cap_text": market_cap_text,
                "market_cap_yi": market_cap_yi,
                "depth": depth,
                "theme_external_id": parent["external_id"],
                "theme_path": parent["path"],
            }
        )

    # 同一子题材 id 可能出现在多个根题材下（例如“两大核心”同时属于 OCS交换机、
    # 华为手机）。给非根节点加根命名空间，避免入库时互相覆盖。
    root_id = root["external_id"]
    mapping: dict[str, str] = {}
    for theme in themes:
        raw_id = theme["external_id"]
        theme["raw_external_id"] = raw_id
        if raw_id != root_id:
            mapping[raw_id] = f"{root_id}::{raw_id}"
    for theme in themes:
        raw_id = theme["external_id"]
        if raw_id == root_id:
            continue
        theme["external_id"] = mapping[raw_id]
        parent_id = theme.get("parent_external_id")
        if parent_id and parent_id != root_id:
            theme["parent_external_id"] = mapping.get(parent_id, parent_id)
    for stock in stocks:
        theme_id = stock.get("theme_external_id")
        if theme_id and theme_id != root_id:
            stock["theme_external_id"] = mapping.get(theme_id, theme_id)

    return {
        "url": url or None,
        "theme": root,
        "themes": themes,
        "stocks": stocks,
        "depth_max": max((item["depth"] for item in themes + stocks), default=0),
    }


def _connect() -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(DATABASE_PATH))


def _ensure_tables(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS theme_ext (
            source VARCHAR NOT NULL,
            external_id VARCHAR NOT NULL,
            raw_external_id VARCHAR,
            name VARCHAR NOT NULL,
            parent_external_id VARCHAR,
            depth INTEGER,
            path VARCHAR,
            pct_chg DOUBLE,
            limit_up_count INTEGER,
            up_trends INTEGER,
            down_trends INTEGER,
            momentum VARCHAR,
            description VARCHAR,
            url VARCHAR,
            captured_at TIMESTAMP,
            PRIMARY KEY (source, external_id)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS theme_ext_stock (
            source VARCHAR NOT NULL,
            theme_external_id VARCHAR NOT NULL,
            stock_code VARCHAR NOT NULL,
            stock_name VARCHAR,
            pct_chg DOUBLE,
            reason VARCHAR,
            market_cap_text VARCHAR,
            market_cap_yi DOUBLE,
            depth INTEGER,
            theme_path VARCHAR,
            captured_at TIMESTAMP,
            PRIMARY KEY (source, theme_external_id, stock_code)
        )
        """
    )
    # 兼容旧表：后加的列。
    conn.execute("ALTER TABLE theme_ext ADD COLUMN IF NOT EXISTS raw_external_id VARCHAR")
    conn.execute("ALTER TABLE theme_ext_stock ADD COLUMN IF NOT EXISTS stock_code_raw VARCHAR")
    conn.execute("ALTER TABLE theme_ext_stock ADD COLUMN IF NOT EXISTS mapped BOOLEAN")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS theme_ext_run (
            run_id VARCHAR PRIMARY KEY,
            source VARCHAR,
            url VARCHAR,
            themes INTEGER,
            stocks INTEGER,
            status VARCHAR,
            message VARCHAR,
            started_at TIMESTAMP,
            finished_at TIMESTAMP
        )
        """
    )


def save_theme_page(
    payload: dict[str, Any],
    url: str = "",
    source: str = SOURCE,
    retries: int = 5,
) -> dict[str, int]:
    """只写 theme_ext / theme_ext_stock / theme_ext_run，不碰现有题材表。"""
    themes = payload.get("themes") or []
    stocks = payload.get("stocks") or []
    now = datetime.now()
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        conn = _connect()
        try:
            _ensure_tables(conn)
            conn.execute("BEGIN TRANSACTION")
            for theme in themes:
                conn.execute(
                    """
                    INSERT INTO theme_ext
                        (source, external_id, name, parent_external_id, depth, path,
                         pct_chg, limit_up_count, up_trends, down_trends, momentum,
                         description, url, captured_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (source, external_id) DO UPDATE SET
                        name = EXCLUDED.name,
                        parent_external_id = EXCLUDED.parent_external_id,
                        depth = EXCLUDED.depth,
                        path = EXCLUDED.path,
                        pct_chg = EXCLUDED.pct_chg,
                        limit_up_count = EXCLUDED.limit_up_count,
                        up_trends = EXCLUDED.up_trends,
                        down_trends = EXCLUDED.down_trends,
                        momentum = EXCLUDED.momentum,
                        description = EXCLUDED.description,
                        url = EXCLUDED.url,
                        captured_at = EXCLUDED.captured_at
                    """,
                    [
                        source,
                        theme["external_id"],
                        theme["name"],
                        theme.get("parent_external_id"),
                        theme.get("depth"),
                        theme.get("path"),
                        theme.get("pct_chg"),
                        theme.get("limit_up_count"),
                        theme.get("up_trends"),
                        theme.get("down_trends"),
                        theme.get("momentum"),
                        theme.get("description"),
                        url or payload.get("url"),
                        now,
                    ],
                )
            theme_ids = [theme["external_id"] for theme in themes]
            if theme_ids:
                placeholders = ", ".join(["?"] * len(theme_ids))
                conn.execute(
                    f"DELETE FROM theme_ext_stock WHERE source = ? AND theme_external_id IN ({placeholders})",
                    [source, *theme_ids],
                )
            for stock in stocks:
                conn.execute(
                    """
                    INSERT INTO theme_ext_stock
                        (source, theme_external_id, stock_code, stock_name, pct_chg,
                         reason, market_cap_text, market_cap_yi, depth, theme_path, captured_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        source,
                        stock.get("theme_external_id"),
                        stock["stock_code"],
                        stock.get("stock_name"),
                        stock.get("pct_chg"),
                        stock.get("reason"),
                        stock.get("market_cap_text"),
                        stock.get("market_cap_yi"),
                        stock.get("depth"),
                        stock.get("theme_path"),
                        now,
                    ],
                )
            run_id = now.strftime("theme-ext-%Y%m%d-%H%M%S")
            conn.execute(
                """
                INSERT INTO theme_ext_run
                    (run_id, source, url, themes, stocks, status, message, started_at, finished_at)
                VALUES (?, ?, ?, ?, ?, 'ok', ?, ?, ?)
                """,
                [
                    run_id,
                    source,
                    url or payload.get("url"),
                    len(themes),
                    len(stocks),
                    f"rows={len(stocks)}",
                    now,
                    now,
                ],
            )
            conn.execute("COMMIT")
            return {"themes": len(themes), "stocks": len(stocks), "run_id": run_id}
        except Exception as error:  # noqa: BLE001
            last_error = error
            try:
                conn.execute("ROLLBACK")
            except Exception:  # noqa: BLE001
                pass
            time.sleep(2 * attempt)
        finally:
            conn.close()
    raise RuntimeError(f"theme_ext 落库失败：{last_error}")


def save_theme_pages(
    payloads,
    url: str = "",
    source: str = SOURCE,
    replace: bool = True,
    retries: int = 5,
) -> dict[str, int]:
    """批量落库：多个根题材一次写入；replace=True 时先清空本来源的扩展表。

    - 父子关系：theme_ext.parent_external_id / path
    - 股票只挂在叶子题材下（由解析器的 depth 栈保证）
    - 股票代码统一成现有题材库的 sh/sz/bj + 6 位格式，并优先复用 theme_stock 里的名称
    """
    payloads = list(payloads)
    themes_by_id: dict[str, dict] = {}
    stocks_by_key: dict[tuple[str, str], dict] = {}
    for payload in payloads:
        for theme in payload.get("themes") or []:
            themes_by_id[theme["external_id"]] = theme
        for stock in payload.get("stocks") or []:
            stocks_by_key[(stock["theme_external_id"], stock["stock_code"])] = stock
    themes = list(themes_by_id.values())
    stocks = list(stocks_by_key.values())
    now = datetime.now()
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        conn = _connect()
        try:
            _ensure_tables(conn)
            name_map = {
                row[0]: row[1]
                for row in conn.execute(
                    "SELECT stock_code, stock_name FROM theme_stock"
                ).fetchall()
            }
            for stock in stocks:
                canonical = stock["stock_code"]
                if canonical in name_map and name_map[canonical]:
                    stock["stock_name"] = name_map[canonical]
                    stock["mapped"] = True
                else:
                    stock["mapped"] = False

            conn.execute("BEGIN TRANSACTION")
            if replace:
                conn.execute("DELETE FROM theme_ext WHERE source = ?", [source])
                conn.execute("DELETE FROM theme_ext_stock WHERE source = ?", [source])
            for theme in themes:
                conn.execute(
                    """
                    INSERT INTO theme_ext
                        (source, external_id, raw_external_id, name, parent_external_id, depth, path,
                         pct_chg, limit_up_count, up_trends, down_trends, momentum,
                         description, url, captured_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (source, external_id) DO UPDATE SET
                        raw_external_id = EXCLUDED.raw_external_id,
                        name = EXCLUDED.name,
                        parent_external_id = EXCLUDED.parent_external_id,
                        depth = EXCLUDED.depth,
                        path = EXCLUDED.path,
                        pct_chg = EXCLUDED.pct_chg,
                        limit_up_count = EXCLUDED.limit_up_count,
                        up_trends = EXCLUDED.up_trends,
                        down_trends = EXCLUDED.down_trends,
                        momentum = EXCLUDED.momentum,
                        description = EXCLUDED.description,
                        url = EXCLUDED.url,
                        captured_at = EXCLUDED.captured_at
                    """,
                    [
                        source,
                        theme["external_id"],
                        theme.get("raw_external_id") or theme["external_id"],
                        theme["name"],
                        theme.get("parent_external_id"),
                        theme.get("depth"),
                        theme.get("path"),
                        theme.get("pct_chg"),
                        theme.get("limit_up_count"),
                        theme.get("up_trends"),
                        theme.get("down_trends"),
                        theme.get("momentum"),
                        theme.get("description"),
                        url or (payloads[0].get("url") if payloads else None),
                        now,
                    ],
                )
            if not replace and themes:
                theme_ids = [theme["external_id"] for theme in themes]
                placeholders = ", ".join(["?"] * len(theme_ids))
                conn.execute(
                    f"DELETE FROM theme_ext_stock WHERE source = ? AND theme_external_id IN ({placeholders})",
                    [source, *theme_ids],
                )
            for stock in stocks:
                conn.execute(
                    """
                    INSERT INTO theme_ext_stock
                        (source, theme_external_id, stock_code, stock_code_raw, stock_name,
                         pct_chg, reason, market_cap_text, market_cap_yi, depth, theme_path,
                         mapped, captured_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        source,
                        stock.get("theme_external_id"),
                        stock["stock_code"],
                        stock.get("stock_code_raw") or stock["stock_code"],
                        stock.get("stock_name"),
                        stock.get("pct_chg"),
                        stock.get("reason"),
                        stock.get("market_cap_text"),
                        stock.get("market_cap_yi"),
                        stock.get("depth"),
                        stock.get("theme_path"),
                        stock.get("mapped"),
                        now,
                    ],
                )
            run_id = now.strftime("theme-ext-%Y%m%d-%H%M%S")
            conn.execute(
                """
                INSERT INTO theme_ext_run
                    (run_id, source, url, themes, stocks, status, message, started_at, finished_at)
                VALUES (?, ?, ?, ?, ?, 'ok', ?, ?, ?)
                """,
                [
                    run_id,
                    source,
                    url or (payloads[0].get("url") if payloads else None),
                    len(themes),
                    len(stocks),
                    f"roots={len(payloads)}",
                    now,
                    now,
                ],
            )
            conn.execute("COMMIT")
            return {
                "themes": len(themes),
                "stocks": len(stocks),
                "roots": len(payloads),
                "run_id": run_id,
            }
        except Exception as error:  # noqa: BLE001
            last_error = error
            try:
                conn.execute("ROLLBACK")
            except Exception:  # noqa: BLE001
                pass
            time.sleep(2 * attempt)
        finally:
            conn.close()
    raise RuntimeError(f"theme_ext 批量落库失败：{last_error}")
