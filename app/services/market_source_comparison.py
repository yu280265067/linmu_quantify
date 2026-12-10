"""One-off market data-source benchmark; does not alter production breadth output."""

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from time import perf_counter
from zoneinfo import ZoneInfo

from app.data_sources.market.tencent import fetch_full_market_snapshot

logger = logging.getLogger("uvicorn.error")
SHANGHAI = ZoneInfo("Asia/Shanghai")


def compare_live_market_sources() -> dict:
    """Run Tencent snapshot and uncached eltdx breadth concurrently for comparison."""
    started = perf_counter()
    logger.info("market source comparison started; providers=eltdx,tencent; concurrent=true")

    def fetch_eltdx():
        from app.services.market_service import _cached_market_snapshot
        return _cached_market_snapshot.__wrapped__(int(datetime.now().timestamp() // 30))

    with ThreadPoolExecutor(max_workers=2) as executor:
        eltdx_future = executor.submit(fetch_eltdx)
        tencent_future = executor.submit(fetch_full_market_snapshot)
        eltdx_result = eltdx_future.result()
        tencent_result = tencent_future.result()

    frame = tencent_result["frame"]
    code_column = "code" if "code" in frame.columns else None
    valid_codes = frame[code_column].astype(str).nunique() if code_column else 0
    result = {
        "as_of": datetime.now(SHANGHAI).isoformat(timespec="seconds"),
        "elapsed_seconds": round(perf_counter() - started, 3),
        "eltdx": {
            "elapsed_seconds": eltdx_result.get("elapsed_seconds"),
            "quote_count": eltdx_result.get("quote_count"),
            "total_count": eltdx_result.get("total_count"),
            "up_count": eltdx_result.get("up_count"),
            "down_count": eltdx_result.get("down_count"),
            "flat_count": eltdx_result.get("flat_count"),
        },
        "tencent": {
            "elapsed_seconds": tencent_result["elapsed_seconds"],
            "row_count": len(frame),
            "unique_code_count": int(valid_codes),
            "columns": list(frame.columns),
        },
        "note": "成交量已统一为手、成交额为元；本次仍只对比请求耗时与覆盖行数。",
    }
    logger.info(
        "market source comparison finished in %.3fs; eltdx=%.3fs quotes=%s total=%s; "
        "tencent=%.3fs rows=%d unique_codes=%d",
        result["elapsed_seconds"], result["eltdx"]["elapsed_seconds"],
        result["eltdx"]["quote_count"], result["eltdx"]["total_count"],
        result["tencent"]["elapsed_seconds"], len(frame), valid_codes,
    )
    return result
