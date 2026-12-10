"""Option volatility data routes."""

import logging

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from app.services.volatility_service import (
    export_io300_vix_csv,
    export_vix_csv,
    load_io300_volatility_data,
    load_volatility_data,
)

router = APIRouter()
logger = logging.getLogger("uvicorn.error")


@router.get("/api/volatility/io300")
def get_io300_volatility():
    """Return CSI 300 option skew and implied-volatility history."""
    try:
        return load_io300_volatility_data()
    except Exception as exc:
        logger.exception("IO300 option volatility CSV request failed")
        raise HTTPException(status_code=500, detail=f"读取期权波动率数据失败：{exc}") from exc


@router.get("/api/volatility/io300/vix.csv")
def download_io300_vix_csv():
    """Download CSI 300 underlying price and VIX history as CSV."""
    try:
        content = export_io300_vix_csv()
        return Response(
            content=content,
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="io300_vix.csv"'},
        )
    except Exception as exc:
        logger.exception("IO300 VIX CSV export failed")
        raise HTTPException(status_code=500, detail=f"导出 VIX 数据失败：{exc}") from exc


@router.get("/api/volatility/io1000")
def get_io1000_volatility():
    """Return CSI 1000 option skew and implied-volatility history."""
    try:
        return load_volatility_data("io1000")
    except Exception as exc:
        logger.exception("IO1000 option volatility CSV request failed")
        raise HTTPException(status_code=500, detail=f"读取中证1000期权波动率数据失败：{exc}") from exc


@router.get("/api/volatility/io1000/vix.csv")
def download_io1000_vix_csv():
    """Download CSI 1000 underlying price and VIX history as CSV."""
    try:
        content = export_vix_csv("io1000")
        return Response(
            content=content,
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="io1000_vix.csv"'},
        )
    except Exception as exc:
        logger.exception("IO1000 VIX CSV export failed")
        raise HTTPException(status_code=500, detail=f"导出中证1000 VIX 数据失败：{exc}") from exc
