"""Theme library read APIs (data source: tgb.cn sync)."""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query

from app.services.theme_service import (
    load_stock_themes,
    load_theme,
    load_theme_stocks,
    load_themes,
)

router = APIRouter()
logger = logging.getLogger("uvicorn.error")


@router.get("/api/themes")
def list_themes(
    query: str = Query(default="", description="按题材名称模糊过滤"),
    limit: int = Query(default=500, ge=1, le=1000),
):
    """Return the theme library, optionally filtered by name."""
    try:
        items = load_themes()
    except Exception as exc:  # noqa: BLE001
        logger.exception("theme list query failed")
        raise HTTPException(status_code=500, detail=f"读取题材库失败：{exc}") from exc
    keyword = query.strip().lower()
    if keyword:
        items = [item for item in items if keyword in (item.get("name") or "").lower()]
    return {"total": len(items), "items": items[:limit]}


@router.get("/api/themes/{theme_id}")
def get_theme(theme_id: str):
    """Return one theme with its member stocks."""
    try:
        theme = load_theme(theme_id)
        if theme is None:
            raise HTTPException(status_code=404, detail=f"题材 {theme_id} 不存在")
        stocks = load_theme_stocks(theme_id)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("theme detail query failed")
        raise HTTPException(status_code=500, detail=f"读取题材详情失败：{exc}") from exc
    return {"theme": theme, "stocks": stocks}


@router.get("/api/stocks/{code}/themes")
def get_stock_themes(code: str):
    """Return every theme that the stock belongs to."""
    try:
        themes = load_stock_themes(code)
    except Exception as exc:  # noqa: BLE001
        logger.exception("stock theme query failed")
        raise HTTPException(status_code=500, detail=f"读取股票题材失败：{exc}") from exc
    return {"stock_code": code, "total": len(themes), "themes": themes}
