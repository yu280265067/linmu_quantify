"""淘股吧题材详情页解析（纯函数，供同步脚本和后续接口复用）。"""

from __future__ import annotations

import re
from datetime import date

from lxml import html as lxml_html

STOCK_CODE_RE = re.compile(r"^(sh|sz|bj)\d{6}$")


def node_text(nodes) -> str:
    if not nodes:
        return ""
    value = nodes[0]
    text = value.text_content() if hasattr(value, "text_content") else str(value)
    return re.sub(r"\s+", " ", text).strip()


def parse_pct(value: str) -> float | None:
    text = (value or "").replace("%", "").replace("+", "").strip()
    if not text or text in {"--", "-", "—"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def parse_counts(value: str) -> tuple[int | None, int | None]:
    parts = (value or "").split("/")
    if len(parts) != 2:
        return None, None
    try:
        return int(parts[0].strip()), int(parts[1].strip())
    except ValueError:
        return None, None


def parse_detail_text(html_text: str) -> dict:
    """解析题材详情 HTML：概览、发酵、关联个股（按代码去重）。"""
    tree = lxml_html.fromstring(html_text)
    main = tree.xpath('//main[contains(@class,"material-detail")]')
    material_seq = main[0].get("data-material-seq") if main else None
    name = node_text(tree.xpath("//main//h1"))

    summary: dict[str, str] = {}
    for dl in tree.xpath('//div[contains(@class,"detail-summary")]/dl'):
        key = node_text(dl.xpath("./dt"))
        value = node_text(dl.xpath("./dd"))
        if key:
            summary[key] = value

    ferment: dict[str, str] = {}
    section = tree.xpath('//section[.//h2[normalize-space()="题材发酵"]]')
    if section:
        ferment["date"] = node_text(section[0].xpath(".//time"))
        article = section[0].xpath('.//article[contains(@class,"ferment-card")]')
        if article:
            ferment["title"] = node_text(article[0].xpath("./h3"))
            ferment["level"] = node_text(article[0].xpath('.//span[contains(@class,"event-level")]'))
            ferment["text"] = node_text(article[0].xpath("./p"))

    rows = []
    for row in tree.xpath('//div[contains(@class,"stock-table")]/div[contains(@class,"stock-row")]'):
        if "stock-head" in (row.get("class") or ""):
            continue
        link = row.xpath('.//a[contains(@class,"ticai-stock-link")]')
        if not link:
            continue
        spans = [node_text([span]) for span in row.xpath("./span")]
        rows.append(
            {
                "code": link[0].get("data-stock-id") or "",
                "name": link[0].get("data-stock-name") or node_text(link[0].xpath("./strong")),
                "reason": node_text(row.xpath("./p")),
                "price": spans[0] if len(spans) > 0 else "",
                "pct_chg": spans[1] if len(spans) > 1 else "",
                "market_cap": spans[2] if len(spans) > 2 else "",
                "turnover": spans[3] if len(spans) > 3 else "",
            }
        )

    grouped: dict[str, dict] = {}
    for row in rows:
        code = row["code"]
        if not code:
            continue
        record = grouped.get(code)
        if record is None:
            grouped[code] = {**row, "reasons": [row["reason"]] if row["reason"] else []}
        elif row["reason"] and row["reason"] not in grouped[code]["reasons"]:
            grouped[code]["reasons"].append(row["reason"])

    stocks = []
    for record in grouped.values():
        stock = dict(record)
        stock["pct_value"] = parse_pct(stock["pct_chg"])
        stocks.append(stock)

    up_count, down_count = parse_counts(summary.get("涨/跌家数", ""))
    limit_up = summary.get("涨停数", "")
    return {
        "material_seq": material_seq,
        "name": name,
        "summary": summary,
        "pct_chg": parse_pct(summary.get("题材涨跌幅", "")),
        "up_count": up_count,
        "down_count": down_count,
        "limit_up_count": int(limit_up) if limit_up.isdigit() else None,
        "amount_ratio": parse_pct(summary.get("实时量比", "")),
        "ferment": ferment,
        "row_count": len(rows),
        "stock_count": len(stocks),
        "stocks": stocks,
    }


def stock_code_valid(code: str) -> bool:
    return bool(STOCK_CODE_RE.match(code or ""))


def parsed_date(value: str) -> date | None:
    try:
        return date.fromisoformat((value or "").strip()[:10])
    except ValueError:
        return None
