"""ETF share history routes."""

from datetime import date

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from pydantic import BaseModel, Field

from app.services.etf_share_service import (
    get_etf_catalog,
    delete_etf_share_sync_issue,
    get_etf_share_history,
    get_etf_share_histories,
    get_etf_share_sync_issues,
    get_etf_sync_status,
    mark_etf_sync_queued,
    sync_etf_share_history,
)

router = APIRouter()


class EtfSyncRequest(BaseModel):
    start_date: date
    end_date: date
    fund_codes: list[str] = Field(min_length=1)


@router.get("/api/etf/shares/catalog")
def etf_share_catalog():
    return {"items": get_etf_catalog()}


@router.get("/api/etf/shares/history")
def etf_share_history(fund_code: str, start_date: date | None = None, end_date: date | None = None):
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=400, detail="开始日期不能晚于结束日期")
    try:
        return get_etf_share_history(fund_code, start_date, end_date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/etf/shares/history/batch")
def etf_share_history_batch(
    fund_codes: list[str] = Query(min_length=1),
    start_date: date | None = None,
    end_date: date | None = None,
):
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=400, detail="开始日期不能晚于结束日期")
    try:
        return get_etf_share_histories(fund_codes, start_date, end_date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/etf/shares/sync/status")
def etf_share_sync_status():
    return get_etf_sync_status()


@router.get("/api/etf/shares/sync/issues")
def etf_share_sync_issues(status: str = "pending"):
    if status not in {"pending", "resolved", "all"}:
        raise HTTPException(status_code=400, detail="status 仅支持 pending、resolved 或 all")
    items = get_etf_share_sync_issues(status)
    return {"items": items, "count": len(items), "status": status}


@router.delete("/api/etf/shares/sync/issues")
def delete_etf_share_issue(trade_date: date, exchange: str, fund_code: str):
    try:
        deleted = delete_etf_share_sync_issue(trade_date, exchange, fund_code)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="待补数据记录不存在或已删除")
    return {"deleted": True}


@router.post("/api/etf/shares/sync")
def start_etf_share_sync(request: EtfSyncRequest, background_tasks: BackgroundTasks):
    if request.start_date > request.end_date:
        raise HTTPException(status_code=400, detail="开始日期不能晚于结束日期")
    if get_etf_sync_status()["running"]:
        raise HTTPException(status_code=409, detail="ETF 份额同步任务正在运行")
    mark_etf_sync_queued()
    background_tasks.add_task(
        sync_etf_share_history,
        request.start_date,
        request.end_date,
        request.fund_codes,
    )
    return {"running": True, "phase": "queued", "message": "同步任务已提交"}
