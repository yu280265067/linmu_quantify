"""Market breadth routes."""

import logging
from datetime import date, datetime
from time import perf_counter
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query

from app.services.breadth_history_service import load_breadth_row_at_or_before
from app.services.market_service import (
    get_historical_market_breadth,
    get_live_market_breadth,
    get_tencent_live_market_breadth,
)
from app.services.market_source_comparison import compare_live_market_sources

router = APIRouter()
logger = logging.getLogger("uvicorn.error")
SHANGHAI = ZoneInfo("Asia/Shanghai")


def _history_payload(row: dict, requested_date: date, elapsed: float) -> dict:
    """Shape a persisted breadth row like the live/history payload."""
    trade_date = row["trade_date"]
    directional = {
        "up": {
            "count": row["stock_up_count"] or 0,
            "volume": row["up_volume_hand"] or 0.0,
            "amount": row["up_amount"] or 0.0,
        },
        "down": {
            "count": row["stock_down_count"] or 0,
            "volume": row["down_volume_hand"] or 0.0,
            "amount": row["down_amount"] or 0.0,
        },
        "flat": {
            "count": row["stock_flat_count"] or 0,
            "volume": row["flat_volume_hand"] or 0.0,
            "amount": row["flat_amount"] or 0.0,
        },
    }
    return {
        "mode": "history",
        "source": "duckdb",
        "requested_date": requested_date.isoformat(),
        "trade_date": trade_date.isoformat(),
        "as_of": trade_date.isoformat(),
        "fallback": trade_date != requested_date,
        "up_count": row["up_count"],
        "down_count": row["down_count"],
        "flat_count": row["flat_count"],
        "suspended_count": row["suspended_count"],
        "total_count": row["total_count"],
        "limit_up_count": row["limit_up_count"],
        "limit_down_count": row["limit_down_count"],
        "total_volume_hand": row["total_volume_hand"],
        "total_amount": row["total_amount"],
        "previous_total_volume_hand": row["prev_total_volume_hand"],
        "volume_change_delta_hand": row["volume_change_delta_hand"],
        "previous_total_amount": row["prev_total_amount"],
        "volume_change_pct": row["volume_change_pct"],
        "amount_change_pct": row["amount_change_pct"],
        "directional": directional,
        "arms_index": {"volume": row["arms_volume"], "amount": row["arms_amount"]},
        "quote_count": (row["matched_stock_count"] or 0) + (row["unclassified_count"] or 0),
        "turnover_count": row["total_count"],
        "failed_count": None,
        "coverage_amount_ratio": row["coverage_amount_ratio"],
        "quality_flag": row["quality_flag"],
        "elapsed_seconds": round(elapsed, 3),
    }


@router.get("/api/market/breadth")
def get_market_breadth():
    """Return cached (30s) A-share market breadth and directional turnover."""
    try:
        return get_live_market_breadth()
    except Exception as exc:
        logger.exception("eltdx market breadth request failed")
        raise HTTPException(status_code=502, detail=f"获取 eltdx 市场截面数据失败：{exc}") from exc


@router.get("/api/market/breadth/tencent")
def get_tencent_market_breadth():
    """Return Tencent full-market live snapshot breadth, independent of eltdx cache."""
    try:
        return get_tencent_live_market_breadth()
    except Exception as exc:
        logger.exception("Tencent market breadth request failed")
        raise HTTPException(status_code=502, detail=f"获取腾讯市场截面数据失败：{exc}") from exc


@router.get("/api/market/breadth/history")
def get_market_breadth_history(trade_date: date | None = Query(default=None, alias="date")):
    """Return breadth for one trade date from the backfilled DuckDB table.

    ``date`` is optional: without it the latest persisted trade date is used,
    falling back to a live daily-bar computation when the table is still empty.
    When the requested date has no row (weekend, holiday, not backfilled yet)
    the latest earlier row is returned and flagged with ``fallback: true``.
    """
    started = perf_counter()
    now_date = datetime.now(SHANGHAI).date()
    requested = trade_date or now_date
    if requested > now_date:
        raise HTTPException(status_code=400, detail="不能查询未来日期")
    try:
        row = load_breadth_row_at_or_before(requested)
    except Exception as exc:
        logger.exception("market breadth history lookup failed")
        raise HTTPException(status_code=500, detail=f"读取市场宽度历史库失败：{exc}") from exc
    if row is not None:
        return _history_payload(row, requested, perf_counter() - started)
    if trade_date is None:
        # Backward-compatible path for an empty table: compute the latest day live.
        try:
            return get_historical_market_breadth()
        except Exception as exc:
            logger.exception("eltdx market breadth history request failed")
            raise HTTPException(status_code=502, detail=f"获取 eltdx 历史市场截面数据失败：{exc}") from exc
    raise HTTPException(
        status_code=404,
        detail="该日期早于已回填范围或宽度历史库为空，请先运行 scripts/breadth/backfill_breadth.py 回填",
    )


@router.get("/api/market/breadth/compare")
def compare_market_breadth_sources():
    """Run a one-off, uncached concurrent comparison without changing live output."""
    try:
        return compare_live_market_sources()
    except Exception as exc:
        logger.exception("market source comparison failed")
        raise HTTPException(status_code=502, detail=f"行情源对照失败：{exc}") from exc
