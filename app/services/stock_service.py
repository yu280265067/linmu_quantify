"""Individual stock chart data operations."""

import logging
import re
from datetime import date

from eltdx import TdxClient

from app.core.eltdx import timed_eltdx_call

logger = logging.getLogger("uvicorn.error")
STOCK_CODE_PATTERN = re.compile(r"(?:sh|sz|bj)\d{6}")


def get_daily_bars(code: str, count: int = 240, trade_date: date | None = None):
    if not STOCK_CODE_PATTERN.fullmatch(code):
        raise ValueError("股票代码格式无效")
    try:
        with TdxClient(timeout=8) as client:
            series = timed_eltdx_call(
                f'bars.get("{code}", period="day", count={count}, adjust="qfq")',
                lambda: client.bars.get(code, period="day", count=count, adjust="qfq"),
            )
            bars = list(series.bars)
            marker_date = (
                trade_date.isoformat()
                if trade_date and any(bar.time.date() == trade_date for bar in bars)
                else None
            )
        return {
            "code": series.full_code,
            "period": series.period_name,
            "adjust": series.adjust_mode,
            "count": series.count,
            "marker_date": marker_date,
            "bars": [
                {
                    "date": bar.time.date().isoformat(),
                    "open": bar.open,
                    "close": bar.close,
                    "low": bar.low,
                    "high": bar.high,
                    "volume": bar.volume_lots,
                    "amount": bar.amount,
                }
                for bar in bars
            ],
        }
    except Exception:
        logger.exception("eltdx stock daily K-line request failed for %s", code)
        raise
