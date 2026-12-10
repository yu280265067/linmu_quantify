"""新题材库查询（MySQL theme_node / theme_node_stock）。"""

from __future__ import annotations

from collections import Counter, defaultdict

from sqlalchemy import select

from app.db.mysql import SessionLocal
from app.models import ThemeNode, ThemeNodeStock


def _float(value):
    return float(value) if value is not None else None


def _build_meta(themes: list[ThemeNode], stocks: list[ThemeNodeStock]) -> dict:
    by_id = {
        theme.id: {
            "id": theme.id,
            "name": theme.name,
            "parent_id": theme.parent_id,
            "raw_external_id": theme.raw_external_id,
            "pct_chg": _float(theme.pct_chg),
            "description": theme.description,
        }
        for theme in themes
    }
    children: dict[int | None, list[int]] = defaultdict(list)
    for theme in themes:
        children[theme.parent_id].append(theme.id)

    stock_counts = Counter(stock.theme_id for stock in stocks)
    depth_cache: dict[int, int] = {}
    path_cache: dict[int, str] = {}

    def resolve(theme_id: int) -> tuple[int, str]:
        if theme_id in depth_cache:
            return depth_cache[theme_id], path_cache[theme_id]
        node = by_id[theme_id]
        parent_id = node["parent_id"]
        if parent_id is None or parent_id not in by_id:
            depth, path = 1, node["name"]
        else:
            parent_depth, parent_path = resolve(parent_id)
            depth, path = parent_depth + 1, f"{parent_path} > {node['name']}"
        depth_cache[theme_id] = depth
        path_cache[theme_id] = path
        return depth, path

    result = []
    for theme_id, node in by_id.items():
        depth, path = resolve(theme_id)
        result.append(
            {
                **node,
                "depth": depth,
                "path": path,
                "child_count": len(children.get(theme_id, [])),
                "stock_count": stock_counts.get(theme_id, 0),
            }
        )

    stock_rows = [
        {
            "theme_id": stock.theme_id,
            "stock_code": stock.stock_code,
            "stock_name": stock.stock_name,
            "pct_chg": _float(stock.pct_chg),
            "market_cap_yi": _float(stock.market_cap_yi),
            "reason": stock.reason,
        }
        for stock in stocks
    ]
    return {"themes": result, "stocks": stock_rows}


def load_theme_node_table() -> dict:
    with SessionLocal() as session:
        themes = session.execute(select(ThemeNode).order_by(ThemeNode.id)).scalars().all()
        stocks = session.execute(select(ThemeNodeStock)).scalars().all()
        return _build_meta(themes, stocks)


def load_theme_node_detail(theme_id: int) -> dict | None:
    with SessionLocal() as session:
        theme = session.get(ThemeNode, theme_id)
        if theme is None:
            return None
        children = session.execute(
            select(ThemeNode).where(ThemeNode.parent_id == theme_id).order_by(ThemeNode.name)
        ).scalars().all()
        stocks = session.execute(
            select(ThemeNodeStock)
            .where(ThemeNodeStock.theme_id == theme_id)
            .order_by(ThemeNodeStock.market_cap_yi.desc())
        ).scalars().all()
        return {
            "theme": {
                "id": theme.id,
                "name": theme.name,
                "parent_id": theme.parent_id,
                "raw_external_id": theme.raw_external_id,
                "pct_chg": _float(theme.pct_chg),
                "description": theme.description,
            },
            "children": [
                {
                    "id": child.id,
                    "name": child.name,
                    "parent_id": child.parent_id,
                    "raw_external_id": child.raw_external_id,
                }
                for child in children
            ],
            "stocks": [
                {
                    "theme_id": stock.theme_id,
                    "stock_code": stock.stock_code,
                    "stock_name": stock.stock_name,
                    "pct_chg": _float(stock.pct_chg),
                    "market_cap_yi": _float(stock.market_cap_yi),
                    "reason": stock.reason,
                }
                for stock in stocks
            ],
        }


def load_stock_theme_nodes(stock_code: str) -> list[dict]:
    with SessionLocal() as session:
        rows = session.execute(
            select(ThemeNode, ThemeNodeStock)
            .join(ThemeNodeStock, ThemeNodeStock.theme_id == ThemeNode.id)
            .where(ThemeNodeStock.stock_code == stock_code)
            .order_by(ThemeNode.id)
        ).all()
        return [
            {
                "theme_id": theme.id,
                "theme_name": theme.name,
                "parent_id": theme.parent_id,
                "stock_code": stock.stock_code,
                "stock_name": stock.stock_name,
                "pct_chg": _float(stock.pct_chg),
                "market_cap_yi": _float(stock.market_cap_yi),
            }
            for theme, stock in rows
        ]
