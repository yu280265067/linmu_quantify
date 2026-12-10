"""Tencent market quote source adapter."""

from time import perf_counter

import akshare as ak


def fetch_full_market_snapshot() -> dict:
    """Fetch Tencent's full-market spot snapshot and return timing plus raw frame."""
    started = perf_counter()
    frame = ak.stock_zh_a_spot_tx()
    return {"frame": frame, "elapsed_seconds": round(perf_counter() - started, 3)}
