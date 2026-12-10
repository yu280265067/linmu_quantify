"""新题材库 API（MySQL theme_node）。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.services.theme_node_service import (
    load_stock_theme_nodes,
    load_theme_node_detail,
    load_theme_node_table,
)

router = APIRouter(prefix="/api/theme-node", tags=["theme-node"])


@router.get("/table")
def theme_table() -> dict:
    return load_theme_node_table()


@router.get("/detail")
def theme_detail(theme_id: int = Query(..., description="theme_node.id")) -> dict:
    data = load_theme_node_detail(theme_id)
    if data is None:
        raise HTTPException(status_code=404, detail=f"题材不存在：{theme_id}")
    return data


@router.get("/stock/{stock_code}")
def stock_themes(stock_code: str) -> dict:
    items = load_stock_theme_nodes(stock_code)
    return {"items": items, "total": len(items)}
