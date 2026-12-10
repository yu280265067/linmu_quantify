"""题材库存储（数据源：淘股吧 tgb.cn）。"""

from __future__ import annotations

import logging
import re
import time
from datetime import date, datetime
from pathlib import Path
from typing import Iterable

import duckdb

logger = logging.getLogger("uvicorn.error")

_STOCK_CODE_RE = re.compile(r"^(sh|sz|bj)\d{6}$")

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
DATABASE_PATH = DATA_DIR / "market_data.duckdb"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS theme (
    theme_id VARCHAR PRIMARY KEY,
    name VARCHAR NOT NULL,
    source VARCHAR NOT NULL DEFAULT 'tgb',
    status VARCHAR NOT NULL DEFAULT 'active',
    pct_chg DOUBLE,
    up_count INTEGER,
    down_count INTEGER,
    limit_up_count INTEGER,
    amount_ratio DOUBLE,
    stock_count INTEGER,
    ferment_date DATE,
    ferment_level VARCHAR,
    ferment_title VARCHAR,
    ferment_text VARCHAR,
    updated_at TIMESTAMP NOT NULL,
    stock_synced_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS theme_stock (
    theme_id VARCHAR NOT NULL,
    stock_code VARCHAR NOT NULL,
    stock_name VARCHAR,
    reason VARCHAR,
    pct_chg DOUBLE,
    price DOUBLE,
    market_cap VARCHAR,
    turnover_pct DOUBLE,
    PRIMARY KEY (theme_id, stock_code)
);

CREATE INDEX IF NOT EXISTS idx_theme_stock_code ON theme_stock(stock_code);

CREATE TABLE IF NOT EXISTS theme_snapshot (
    trade_date DATE NOT NULL,
    captured_at TIMESTAMP NOT NULL,
    theme_id VARCHAR NOT NULL,
    pct_chg DOUBLE,
    up_count INTEGER,
    down_count INTEGER,
    limit_up_count INTEGER,
    amount_ratio DOUBLE,
    stock_count INTEGER,
    PRIMARY KEY (trade_date, theme_id)
);

CREATE TABLE IF NOT EXISTS ingest_run (
    run_id VARCHAR PRIMARY KEY,
    dataset VARCHAR NOT NULL,
    source VARCHAR,
    started_at TIMESTAMP NOT NULL,
    finished_at TIMESTAMP,
    rows_written INTEGER,
    status VARCHAR NOT NULL,
    message VARCHAR
);
"""


def _connect() -> duckdb.DuckDBPyConnection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(DATABASE_PATH))
    for statement in _SCHEMA.split(";"):
        if statement.strip():
            conn.execute(statement)
    # 兼容旧表：补齐后加的列。
    conn.execute("ALTER TABLE theme ADD COLUMN IF NOT EXISTS stock_synced_at TIMESTAMP")
    for column, column_type in (
        ("pct_chg", "DOUBLE"),
        ("price", "DOUBLE"),
        ("market_cap", "VARCHAR"),
        ("turnover_pct", "DOUBLE"),
    ):
        conn.execute(f"ALTER TABLE theme_stock ADD COLUMN IF NOT EXISTS {column} {column_type}")
    return conn


def _to_float(value) -> float | None:
    if value is None:
        return None
    text = str(value).replace("%", "").replace("+", "").strip()
    if not text or text in {"--", "-", "—"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def ensure_schema() -> None:
    _connect().close()


def _themes_exist() -> bool:
    if not DATABASE_PATH.exists():
        return False
    conn = duckdb.connect(str(DATABASE_PATH), read_only=True)
    try:
        rows = conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_name = 'theme'"
        ).fetchall()
        return bool(rows)
    finally:
        conn.close()


def save_theme_sync(themes: Iterable[dict], trade_date: date, run_id: str, source: str = "tgb") -> dict:
    """一次同步的落库：题材、成分关系、当日快照（单事务覆盖）。"""
    now = datetime.now()
    theme_rows, stock_rows, snapshot_rows = _build_rows(themes, trade_date, source, now)
    _write_rows(theme_rows, stock_rows, snapshot_rows, now, source, run_id, "theme", True, [])
    return {"themes": len(theme_rows), "stocks": len(stock_rows), "snapshots": len(snapshot_rows)}


def save_theme_subset(themes: Iterable[dict], trade_date: date, run_id: str, source: str = "tgb") -> dict:
    """只覆盖给到的题材（例如每日榜单前 N），其余题材的成分关系保持不变。"""
    themes = list(themes)
    theme_ids = [str(theme.get("theme_id")) for theme in themes if theme.get("theme_id")]
    if not theme_ids:
        raise ValueError("save_theme_subset 需要至少一个题材")
    now = datetime.now()
    theme_rows, stock_rows, snapshot_rows = _build_rows(themes, trade_date, source, now)
    _write_rows(theme_rows, stock_rows, snapshot_rows, now, source, run_id, "theme_top", False, theme_ids)
    return {"themes": len(theme_rows), "stocks": len(stock_rows), "snapshots": len(snapshot_rows)}


def _build_rows(themes: Iterable[dict], trade_date: date, source: str, now: datetime):
    theme_rows = []
    stock_rows = []
    snapshot_rows = []
    for theme in themes:
        theme_id = str(theme.get("theme_id") or "")
        if not theme_id:
            continue
        ferment = theme.get("ferment") or {}
        theme_rows.append(
            (
                theme_id,
                theme.get("name") or theme_id,
                source,
                theme.get("pct_chg"),
                theme.get("up_count"),
                theme.get("down_count"),
                theme.get("limit_up_count"),
                theme.get("amount_ratio"),
                theme.get("stock_count"),
                ferment.get("date") or None,
                ferment.get("level") or None,
                ferment.get("title") or None,
                ferment.get("text") or None,
                now,
                now,
            )
        )
        snapshot_rows.append(
            (
                trade_date,
                now,
                theme_id,
                theme.get("pct_chg"),
                theme.get("up_count"),
                theme.get("down_count"),
                theme.get("limit_up_count"),
                theme.get("amount_ratio"),
                theme.get("stock_count"),
            )
        )
        for stock in theme.get("stocks") or []:
            code = stock.get("code") or ""
            if not _STOCK_CODE_RE.match(code):
                # 港股/美股等非 A 股代码（如 hk02701）不进入题材库。
                continue
            reasons = stock.get("reasons") or ([stock["reason"]] if stock.get("reason") else [])
            reason = "；".join(dict.fromkeys(reasons))[:2000] or None
            pct_value = stock.get("pct_value")
            if pct_value is None:
                pct_value = _to_float(stock.get("pct_chg"))
            stock_rows.append(
                (
                    theme_id,
                    code,
                    stock.get("name"),
                    reason,
                    pct_value,
                    _to_float(stock.get("price")),
                    stock.get("market_cap") or None,
                    _to_float(stock.get("turnover")),
                )
            )
    return theme_rows, stock_rows, snapshot_rows


def _write_rows(
    theme_rows,
    stock_rows,
    snapshot_rows,
    now: datetime,
    source: str,
    run_id: str,
    dataset: str,
    replace_all: bool,
    theme_ids: list[str],
) -> None:
    conn = _connect()
    try:
        conn.execute("BEGIN TRANSACTION")
        conn.executemany(
            """
            INSERT INTO theme (theme_id, name, source, status, pct_chg, up_count, down_count,
                               limit_up_count, amount_ratio, stock_count, ferment_date,
                               ferment_level, ferment_title, ferment_text, updated_at, stock_synced_at)
            VALUES (?, ?, ?, 'active', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (theme_id) DO UPDATE SET
                name = EXCLUDED.name, source = EXCLUDED.source, status = 'active',
                pct_chg = EXCLUDED.pct_chg, up_count = EXCLUDED.up_count,
                down_count = EXCLUDED.down_count, limit_up_count = EXCLUDED.limit_up_count,
                amount_ratio = EXCLUDED.amount_ratio, stock_count = EXCLUDED.stock_count,
                ferment_date = EXCLUDED.ferment_date, ferment_level = EXCLUDED.ferment_level,
                ferment_title = EXCLUDED.ferment_title, ferment_text = EXCLUDED.ferment_text,
                updated_at = EXCLUDED.updated_at, stock_synced_at = EXCLUDED.stock_synced_at
            """,
            theme_rows,
        )
        if replace_all:
            conn.execute("DELETE FROM theme_stock")
        elif theme_ids:
            placeholders = ", ".join(["?"] * len(theme_ids))
            conn.execute(f"DELETE FROM theme_stock WHERE theme_id IN ({placeholders})", theme_ids)
        if stock_rows:
            conn.executemany(
                "INSERT INTO theme_stock (theme_id, stock_code, stock_name, reason, pct_chg, price, market_cap, turnover_pct) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                stock_rows,
            )
        conn.executemany(
            """
            INSERT INTO theme_snapshot (trade_date, captured_at, theme_id, pct_chg, up_count,
                                        down_count, limit_up_count, amount_ratio, stock_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (trade_date, theme_id) DO UPDATE SET
                captured_at = EXCLUDED.captured_at, pct_chg = EXCLUDED.pct_chg,
                up_count = EXCLUDED.up_count, down_count = EXCLUDED.down_count,
                limit_up_count = EXCLUDED.limit_up_count, amount_ratio = EXCLUDED.amount_ratio,
                stock_count = EXCLUDED.stock_count
            """,
            snapshot_rows,
        )
        conn.executemany(
            "INSERT INTO ingest_run (run_id, dataset, source, started_at, finished_at, rows_written, status, message) "
            "VALUES (?, ?, ?, ?, ?, ?, 'ok', ?)",
            [(run_id, dataset, source, now, now, len(stock_rows), f"themes={len(theme_rows)}")],
        )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def save_with_retry(themes: list[dict], trade_date: date, run_id: str, retries: int = 5) -> dict:
    """DuckDB 是单写库：API 正在读时可能短暂拿不到写锁，重试几次。"""
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            return save_theme_sync(themes, trade_date, run_id)
        except Exception as error:  # noqa: BLE001
            last_error = error
            logger.warning("theme sync save attempt %d/%d failed: %s", attempt, retries, error)
            time.sleep(2 * attempt)
    raise RuntimeError(f"题材落库失败：{last_error}")


def save_subset_with_retry(themes: list[dict], trade_date: date, run_id: str, retries: int = 5) -> dict:
    """局部覆盖（只更新给到的题材），同样带写锁重试。"""
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            return save_theme_subset(themes, trade_date, run_id)
        except Exception as error:  # noqa: BLE001
            last_error = error
            logger.warning("theme subset save attempt %d/%d failed: %s", attempt, retries, error)
            time.sleep(2 * attempt)
    raise RuntimeError(f"题材局部落库失败：{last_error}")


def load_themes() -> list[dict]:
    if not _themes_exist():
        return []
    conn = duckdb.connect(str(DATABASE_PATH), read_only=True)
    try:
        cursor = conn.execute("SELECT * FROM theme ORDER BY stock_count DESC")
        names = [item[0] for item in cursor.description]
        return [dict(zip(names, row)) for row in cursor.fetchall()]
    finally:
        conn.close()


def load_theme(theme_id: str) -> dict | None:
    if not _themes_exist():
        return None
    conn = duckdb.connect(str(DATABASE_PATH), read_only=True)
    try:
        cursor = conn.execute("SELECT * FROM theme WHERE theme_id = ?", [theme_id])
        row = cursor.fetchone()
        if row is None:
            return None
        names = [item[0] for item in cursor.description]
        return dict(zip(names, row))
    finally:
        conn.close()


def load_theme_stocks(theme_id: str) -> list[dict]:
    if not _themes_exist():
        return []
    conn = duckdb.connect(str(DATABASE_PATH), read_only=True)
    try:
        cursor = conn.execute(
            "SELECT stock_code, stock_name, reason, pct_chg, price, market_cap, turnover_pct "
            "FROM theme_stock WHERE theme_id = ? ORDER BY pct_chg DESC NULLS LAST, stock_code",
            [theme_id],
        )
        names = [item[0] for item in cursor.description]
        return [dict(zip(names, row)) for row in cursor.fetchall()]
    finally:
        conn.close()


def load_stock_themes(stock_code: str) -> list[dict]:
    if not _themes_exist():
        return []
    conn = duckdb.connect(str(DATABASE_PATH), read_only=True)
    try:
        cursor = conn.execute(
            "SELECT t.theme_id, t.name, ts.stock_name FROM theme_stock ts "
            "JOIN theme t USING (theme_id) WHERE ts.stock_code = ? ORDER BY t.name",
            [stock_code],
        )
        names = [item[0] for item in cursor.description]
        return [dict(zip(names, row)) for row in cursor.fetchall()]
    finally:
        conn.close()
