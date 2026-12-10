"""ETF share history storage and AkShare ingestion."""

from __future__ import annotations

import logging
import re
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import akshare as ak
import duckdb

logger = logging.getLogger("uvicorn.error")

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
DATABASE_PATH = DATA_DIR / "market_data.duckdb"

ETF_CATALOG = [
    {"fund_code": "510300", "fund_name": "沪深300ETF华泰柏瑞", "exchange": "SSE"},
    {"fund_code": "588000", "fund_name": "科创50ETF华夏", "exchange": "SSE"},
    {"fund_code": "510050", "fund_name": "上证50ETF华夏", "exchange": "SSE"},
    {"fund_code": "510500", "fund_name": "中证500ETF南方", "exchange": "SSE"},
    {"fund_code": "510310", "fund_name": "沪深300ETF易方达", "exchange": "SSE"},
    {"fund_code": "512100", "fund_name": "中证1000ETF南方", "exchange": "SSE"},
    {"fund_code": "159919", "fund_name": "沪深300ETF嘉实", "exchange": "SZSE"},
    {"fund_code": "159915", "fund_name": "创业板ETF易方达", "exchange": "SZSE"},
    {"fund_code": "159922", "fund_name": "中证500ETF嘉实", "exchange": "SZSE"},
    {"fund_code": "159901", "fund_name": "深证100ETF易方达", "exchange": "SZSE"},
    {"fund_code": "159845", "fund_name": "中证1000ETF华夏", "exchange": "SZSE"},
]
ETF_BY_CODE = {item["fund_code"]: item for item in ETF_CATALOG}

_sync_lock = threading.Lock()
_sync_status = {
    "running": False,
    "phase": "idle",
    "message": "尚未同步 ETF 份额数据",
    "total": 0,
    "completed": 0,
    "rows_saved": 0,
    "errors": [],
    "started_at": None,
    "finished_at": None,
}


def _connect() -> duckdb.DuckDBPyConnection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(DATABASE_PATH))
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS etf_share_history (
            trade_date DATE NOT NULL,
            exchange VARCHAR NOT NULL,
            fund_code VARCHAR NOT NULL,
            fund_name VARCHAR,
            shares DECIMAL(24, 2) NOT NULL,
            data_source VARCHAR NOT NULL,
            create_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            update_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (trade_date, exchange, fund_code)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS etf_share_sync_issues (
            trade_date DATE NOT NULL,
            exchange VARCHAR NOT NULL,
            fund_code VARCHAR NOT NULL,
            fund_name VARCHAR,
            status VARCHAR NOT NULL DEFAULT 'pending',
            failure_type VARCHAR NOT NULL,
            error_message VARCHAR NOT NULL,
            attempt_count INTEGER NOT NULL DEFAULT 1,
            first_failed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            last_attempt_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            resolved_at TIMESTAMP,
            PRIMARY KEY (trade_date, exchange, fund_code)
        )
        """
    )
    return conn


def get_etf_catalog() -> list[dict]:
    """Return the initial broad-index ETF watchlist."""
    return ETF_CATALOG


def _normalize_fund_code(value: object) -> str:
    text = str(value or "").strip()
    match = re.search(r"\d{6}", text)
    return match.group(0) if match else ""


def get_etf_share_history(fund_code: str, start_date: date | None = None, end_date: date | None = None) -> dict:
    code = _normalize_fund_code(fund_code)
    if not code:
        raise ValueError("ETF 代码必须包含 6 位数字")

    conn = _connect()
    try:
        query = """
            SELECT trade_date, exchange, fund_code, fund_name, shares, data_source,
                   create_at, update_at
            FROM etf_share_history
            WHERE fund_code = ?
        """
        params: list[object] = [code]
        if start_date:
            query += " AND trade_date >= ?"
            params.append(start_date)
        if end_date:
            query += " AND trade_date <= ?"
            params.append(end_date)
        query += " ORDER BY trade_date"
        rows = conn.execute(query, params).fetchall()
        return {
            "fund_code": code,
            "data": [
                {
                    "trade_date": row[0].isoformat(),
                    "exchange": row[1],
                    "fund_code": row[2],
                    "fund_name": row[3],
                    "shares": float(row[4]),
                    "data_source": row[5],
                    "create_at": row[6].strftime("%Y-%m-%d %H:%M:%S"),
                    "update_at": row[7].strftime("%Y-%m-%d %H:%M:%S"),
                }
                for row in rows
            ],
        }
    finally:
        conn.close()


def get_etf_share_histories(fund_codes: list[str], start_date: date | None = None, end_date: date | None = None) -> dict:
    codes = list(dict.fromkeys(filter(None, (_normalize_fund_code(code) for code in fund_codes))))
    if not codes:
        raise ValueError("至少需要一个有效的 ETF 代码")
    conn = _connect()
    try:
        placeholders = ", ".join("?" for _ in codes)
        query = f"""SELECT trade_date, exchange, fund_code, fund_name, shares, data_source,
                           create_at, update_at
                    FROM etf_share_history WHERE fund_code IN ({placeholders})"""
        params: list[object] = list(codes)
        if start_date:
            query += " AND trade_date >= ?"
            params.append(start_date)
        if end_date:
            query += " AND trade_date <= ?"
            params.append(end_date)
        query += " ORDER BY fund_code, trade_date"
        grouped = {code: [] for code in codes}
        for row in conn.execute(query, params).fetchall():
            grouped[row[2]].append(
                {
                    "trade_date": row[0].isoformat(),
                    "exchange": row[1],
                    "fund_code": row[2],
                    "fund_name": row[3],
                    "shares": float(row[4]),
                    "data_source": row[5],
                    "create_at": row[6].strftime("%Y-%m-%d %H:%M:%S"),
                    "update_at": row[7].strftime("%Y-%m-%d %H:%M:%S"),
                }
            )
        return {"data": grouped}
    finally:
        conn.close()


def get_etf_sync_status() -> dict:
    with _sync_lock:
        return {**_sync_status, "errors": list(_sync_status["errors"])}


def get_etf_share_sync_issues(status: str = "pending") -> list[dict]:
    conn = _connect()
    try:
        rows = conn.execute(
            """SELECT trade_date, exchange, fund_code, fund_name, status, failure_type,
                      error_message, attempt_count, first_failed_at, last_attempt_at, resolved_at
               FROM etf_share_sync_issues
               WHERE (? = 'all' OR status = ?)
               ORDER BY trade_date DESC, exchange, fund_code
               LIMIT 1000""",
            [status, status],
        ).fetchall()
        columns = ["trade_date", "exchange", "fund_code", "fund_name", "status", "failure_type",
                   "error_message", "attempt_count", "first_failed_at", "last_attempt_at", "resolved_at"]
        result = []
        for row in rows:
            item = dict(zip(columns, row))
            for field in ("trade_date",):
                item[field] = item[field].isoformat() if item[field] else None
            for field in ("first_failed_at", "last_attempt_at", "resolved_at"):
                item[field] = item[field].strftime("%Y-%m-%d %H:%M:%S") if item[field] else None
            result.append(item)
        return result
    finally:
        conn.close()


def delete_etf_share_sync_issue(trade_date: date, exchange: str, fund_code: str) -> bool:
    code = _normalize_fund_code(fund_code)
    if not code:
        raise ValueError("ETF 代码必须包含 6 位数字")
    conn = _connect()
    try:
        result = conn.execute(
            "DELETE FROM etf_share_sync_issues WHERE trade_date = ? AND exchange = ? AND fund_code = ? RETURNING fund_code",
            [trade_date, exchange.upper(), code],
        ).fetchone()
        return result is not None
    finally:
        conn.close()


def _record_sync_issues(dates: list[date], codes: set[str], exchange: str, exc: Exception) -> None:
    if not dates or not codes:
        return
    conn = _connect()
    try:
        for day in dates:
            for code in codes:
                catalog = ETF_BY_CODE.get(code, {})
                conn.execute(
                    """INSERT INTO etf_share_sync_issues
                       (trade_date, exchange, fund_code, fund_name, status, failure_type, error_message)
                       VALUES (?, ?, ?, ?, 'pending', ?, ?)
                       ON CONFLICT (trade_date, exchange, fund_code) DO UPDATE SET
                         fund_name = excluded.fund_name, status = 'pending',
                         failure_type = excluded.failure_type, error_message = excluded.error_message,
                         attempt_count = etf_share_sync_issues.attempt_count + 1,
                         last_attempt_at = now(), resolved_at = NULL""",
                    [day, exchange, code, catalog.get("fund_name", code), type(exc).__name__, str(exc)[:2000]],
                )
    finally:
        conn.close()


def _resolve_sync_issues(rows: list[dict]) -> None:
    if not rows:
        return
    conn = _connect()
    try:
        for row in rows:
            conn.execute(
                """UPDATE etf_share_sync_issues SET status = 'resolved', resolved_at = now(),
                          last_attempt_at = now()
                   WHERE trade_date = ? AND exchange = ? AND fund_code = ?""",
                [row["trade_date"], row["exchange"], row["fund_code"]],
            )
    finally:
        conn.close()


def mark_etf_sync_queued() -> None:
    _set_sync_status(
        running=True,
        phase="queued",
        message="同步任务已提交，等待后台处理",
        total=0,
        completed=0,
        rows_saved=0,
        errors=[],
        started_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        finished_at=None,
    )


def _set_sync_status(**values) -> None:
    with _sync_lock:
        _sync_status.update(values)


def _normalize_trade_date(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _persist_rows(rows: list[dict]) -> int:
    if not rows:
        return 0
    conn = _connect()
    try:
        sql = """
            INSERT INTO etf_share_history (
                trade_date, exchange, fund_code, fund_name, shares, data_source
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (trade_date, exchange, fund_code) DO UPDATE SET
                fund_name = excluded.fund_name,
                shares = excluded.shares,
                data_source = excluded.data_source,
                update_at = now()
            WHERE etf_share_history.fund_name IS DISTINCT FROM excluded.fund_name
               OR etf_share_history.shares IS DISTINCT FROM excluded.shares
               OR etf_share_history.data_source IS DISTINCT FROM excluded.data_source
            RETURNING fund_code
        """
        conn.execute("BEGIN TRANSACTION")
        changed = 0
        try:
            for row in rows:
                result = conn.execute(
                    sql,
                    (
                        row["trade_date"], row["exchange"], row["fund_code"],
                        row["fund_name"], row["shares"], row["data_source"],
                    ),
                )
                changed += result.fetchone() is not None
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        return changed
    finally:
        conn.close()


def _records_from_frame(frame, code_set: set[str], exchange: str, date_column: str) -> list[dict]:
    if frame is None or frame.empty:
        return []
    rows = []
    for record in frame.to_dict(orient="records"):
        code = _normalize_fund_code(record.get("基金代码"))
        if code not in code_set:
            continue
        trade_date = _normalize_trade_date(record.get(date_column) or record.get("统计日期"))
        try:
            shares = float(record.get("基金份额"))
        except (TypeError, ValueError):
            continue
        if trade_date is None:
            continue
        catalog = ETF_BY_CODE.get(code, {})
        rows.append(
            {
                "trade_date": trade_date,
                "exchange": exchange,
                "fund_code": code,
                "fund_name": str(record.get("基金简称") or catalog.get("fund_name") or code),
                "shares": shares,
                "data_source": f"akshare_{exchange.lower()}",
            }
        )
    return rows


def _get_sse_trade_dates(start_date: date, end_date: date) -> list[date]:
    """Use AkShare's exchange trading calendar so weekdays on holidays are skipped."""
    try:
        calendar = ak.calendar_trade_date_hist_sina()
        if "trade_date" not in calendar.columns:
            raise ValueError("AkShare 交易日历缺少 trade_date 列")
        return sorted(
            {
                trade_date
                for value in calendar["trade_date"].tolist()
                if (trade_date := _normalize_trade_date(value)) is not None
                and start_date <= trade_date <= end_date
            }
        )
    except Exception:
        logger.warning("读取 AkShare 交易日历失败，将按工作日尝试上交所日期并跳过无数据日", exc_info=True)
        current = start_date
        dates = []
        while current <= end_date:
            if current.weekday() < 5:
                dates.append(current)
            current += timedelta(days=1)
        return dates


def sync_etf_share_history(start_date: date, end_date: date, fund_codes: list[str]) -> None:
    """Fetch sequentially from each exchange and upsert normalized share rows."""
    codes = {_normalize_fund_code(code) for code in fund_codes}
    codes.discard("")
    if not codes:
        _set_sync_status(running=False, phase="error", message="没有有效的 ETF 代码", finished_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        return

    exchanges = {ETF_BY_CODE[code]["exchange"] for code in codes if code in ETF_BY_CODE}
    if not exchanges:
        _set_sync_status(running=False, phase="error", message="当前关注清单中没有这些 ETF 代码", finished_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        return

    tasks = []
    if "SSE" in exchanges:
        sse_dates = _get_sse_trade_dates(start_date, end_date)
        tasks.extend(("SSE", day) for day in sse_dates)
    if "SZSE" in exchanges:
        chunk_start = start_date
        while chunk_start <= end_date:
            chunk_end = min(end_date, chunk_start + timedelta(days=179))
            tasks.append(("SZSE", (chunk_start, chunk_end)))
            chunk_start = chunk_end + timedelta(days=1)

    _set_sync_status(
        running=True, phase="fetching", message="正在按交易所顺序获取 ETF 份额…",
        total=len(tasks), completed=0, rows_saved=0, errors=[],
        started_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"), finished_at=None,
    )
    total_saved = 0
    errors: list[str] = []
    for exchange, task in tasks:
        exchange_codes = {code for code in codes if ETF_BY_CODE.get(code, {}).get("exchange") == exchange}
        try:
            if exchange == "SSE":
                frame = ak.fund_etf_scale_sse(date=task.strftime("%Y%m%d"))
                rows = _records_from_frame(frame, codes, "SSE", "统计日期")
            else:
                chunk_start, chunk_end = task
                frame = ak.fund_scale_daily_szse(
                    start_date=chunk_start.strftime("%Y%m%d"),
                    end_date=chunk_end.strftime("%Y%m%d"),
                    symbol="ETF",
                )
                rows = _records_from_frame(frame, codes, "SZSE", "日期")
            total_saved += _persist_rows(rows)
            _resolve_sync_issues(rows)
        except KeyError as exc:
            if exchange == "SSE" and "None of [Index" in str(exc) and "基金代码" in str(exc):
                message = f"{exchange} {task}: EmptyDataResponse: AkShare returned no ETF rows"
                logger.warning("%s", message)
                errors.append(message)
                _record_sync_issues([task], exchange_codes, exchange, exc)
            else:
                message = f"{exchange} {task}: {type(exc).__name__}: {exc}"
                logger.exception("ETF share sync failed: %s", message)
                errors.append(message)
                _record_sync_issues([task], exchange_codes, exchange, exc)
        except Exception as exc:  # Continue other dates if one upstream request fails.
            message = f"{exchange} {task}: {type(exc).__name__}: {exc}"
            logger.exception("ETF share sync failed: %s", message)
            errors.append(message)
            if exchange == "SSE":
                failed_dates = [task]
            else:
                chunk_start, chunk_end = task
                failed_dates = _get_sse_trade_dates(chunk_start, chunk_end)
            _record_sync_issues(failed_dates, exchange_codes, exchange, exc)
        finally:
            completed = get_etf_sync_status()["completed"] + 1
            _set_sync_status(
                completed=completed,
                rows_saved=total_saved,
                message=f"正在获取 ETF 份额…（{completed}/{len(tasks)}）",
                errors=errors.copy(),
            )
            if exchange == "SSE" and completed < len(tasks):
                time.sleep(0.5)

    phase = "complete" if not errors else "partial"
    _set_sync_status(
        running=False,
        phase=phase,
        message=(f"同步完成，新增或更新 {total_saved} 条份额记录" if not errors else f"同步结束，成功写入 {total_saved} 条，{len(errors)} 次请求失败"),
        rows_saved=total_saved,
        errors=errors,
        finished_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )
