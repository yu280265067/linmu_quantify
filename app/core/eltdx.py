"""Shared eltdx client helpers and upstream request logging."""

import logging
from time import perf_counter

logger = logging.getLogger("uvicorn.error")


def timed_eltdx_call(label, call):
    """Run one eltdx operation and log elapsed time or its exception."""
    started = perf_counter()
    logger.info("eltdx call started: %s", label)
    try:
        result = call()
    except Exception:
        logger.exception("eltdx call failed: %s (%.2fs)", label, perf_counter() - started)
        raise
    logger.info("eltdx call finished: %s (%.2fs)", label, perf_counter() - started)
    return result
