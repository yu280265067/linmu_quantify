"""PCR data routes."""

from fastapi import APIRouter, HTTPException

from app.services.pcr_service import DATA_FILES, load_pcr_data

router = APIRouter()


@router.get("/api/pcr")
def get_pcr(start: str = None, end: str = None):
    """沪深300股指期权 PCR（兼容旧接口）。"""
    return load_pcr_data(DATA_FILES["mo300"], start, end)


@router.get("/api/pcr/{index}")
def get_index_pcr(index: str, start: str = None, end: str = None):
    """按指数获取股指期权 PCR 数据。"""
    csv_path = DATA_FILES.get(index)
    if csv_path is None:
        raise HTTPException(status_code=404, detail="不支持的指数代码")
    return load_pcr_data(csv_path, start, end)
