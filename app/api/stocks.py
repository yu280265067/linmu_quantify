"""Individual stock routes."""

from datetime import date

from fastapi import APIRouter, HTTPException, Query

from app.services.stock_service import get_daily_bars

router = APIRouter()


@router.get("/api/stocks/{code}/bars")
def get_stock_bars(
    code: str,
    count: int = Query(default=240, ge=20, le=500),
    trade_date: date | None = Query(default=None),
):
    """Return recent adjusted daily candles for one listed stock."""
    try:
        return get_daily_bars(code, count, trade_date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"获取 {code} 日 K 线失败：{exc}") from exc
