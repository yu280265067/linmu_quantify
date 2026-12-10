"""CSI 500 scanner controls and status."""

from datetime import date

from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.services.csi500_scanner import csi500_history_scanner, csi500_scanner

router = APIRouter()


class CSI500BacktestRequest(BaseModel):
    trade_date: date


@router.post("/api/scan/csi500/start")
def start_csi500_scan():
    if csi500_history_scanner.status()["running"]:
        raise HTTPException(status_code=409, detail="历史回溯扫描正在运行，请等待结束或先停止回溯扫描")
    return csi500_scanner.start()


@router.post("/api/scan/csi500/backtest")
def backtest_csi500_scan(request: CSI500BacktestRequest):
    if csi500_scanner.status()["running"]:
        raise HTTPException(status_code=409, detail="实时扫描正在运行，请等待结束或先停止实时扫描")
    return csi500_history_scanner.start_backtest(request.trade_date)


@router.post("/api/scan/csi500/stop")
def stop_csi500_scan(mode: Literal["live", "history"] = Query(default="live")):
    scanner = csi500_history_scanner if mode == "history" else csi500_scanner
    return scanner.stop()


@router.get("/api/scan/csi500/status")
def get_csi500_scan_status(mode: Literal["live", "history"] = Query(default="live")):
    scanner = csi500_history_scanner if mode == "history" else csi500_scanner
    return scanner.status()
