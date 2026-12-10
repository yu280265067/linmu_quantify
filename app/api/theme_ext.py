"""新题材库（层级）API：/api/theme-ext。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.services.theme_ext_service import (
    load_stock_theme_ext,
    load_theme_ext,
    load_theme_ext_list,
    load_theme_ext_table,
)

router = APIRouter(prefix="/api/theme-ext", tags=["theme-ext"])


@router.get("")
def list_themes(query: str | None = Query(default=None, description="按题材名称搜索")) -> dict:
    items = load_theme_ext_list(query)
    return {"items": items, "total": len(items)}


@router.get("/table")
def theme_table() -> dict:
    """全部题材 + 全部股票，前端一次渲染多级表格。"""
    return load_theme_ext_table()


@router.get("/detail")
def theme_detail(theme_id: str = Query(..., description="题材 external_id")) -> dict:
    data = load_theme_ext(theme_id)
    if data is None:
        raise HTTPException(status_code=404, detail=f"题材不存在：{theme_id}")
    return data


@router.get("/stock/{stock_code}")
def stock_themes(stock_code: str) -> dict:
    items = load_stock_theme_ext(stock_code)
    return {"items": items, "total": len(items)}
