"""Historical market breadth: batch backfill from eltdx daily bars.

The live endpoint answers "now". This module answers "any past trading day"
and persists the result into ``data/market_data.duckdb``.

Design notes
------------
* The number of upstream requests depends on the *window*, not on the number
  of days: one long window of daily bars is pulled for the whole A-share
  universe (``BATCH_SIZE`` codes per request) and aggregated per date in
  memory.
* Official counts and totals come from the ``sh880005`` daily bar (and
  ``sh880006`` for limit up/down). Stocks are only used for the
  direction split (up/down/flat amounts and volumes), which those indices do
  not expose.
* The index bar encodes up/down/flat/total counts in close/open/low/high and
  its volume field is in "百手", hence ``INDEX_BAR_VOLUME_TO_HAND``.
* ``coverage_*_ratio`` compares the stock aggregate with the official total;
  ``count_diff_*`` compares the stock-derived counts with the official ones.
  Both are quality metrics, not business values.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date, datetime, time as clock_time
from pathlib import Path
from time import perf_counter
from zoneinfo import ZoneInfo

import duckdb
from eltdx import TdxClient

from app.core.eltdx import timed_eltdx_call

logger = logging.getLogger("uvicorn.error")

SHANGHAI = ZoneInfo("Asia/Shanghai")
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
DATABASE_PATH = DATA_DIR / "market_data.duckdb"

BREADTH_INDEX = "sh880005"
LIMIT_INDEX = "sh880006"
INDEX_BAR_VOLUME_TO_HAND = 100
BATCH_SIZE = 80
POOL_SIZE = 8
MARGIN_BARS = 10
MAX_PAGE_SIZE = 800
CHUNK_TRADING_DAYS = 600
MARKET_CLOSE = clock_time(15, 5)
LOW_COVERAGE_THRESHOLD = 0.995
HIGH_COVERAGE_THRESHOLD = 1.01
# Direction is derived from adjusted closes, so a handful of stocks sitting on
# the flat/up/down boundary can flip; the delisted lists are also not complete.
# About 0.3% of the universe is the realistic noise floor for stock-derived counts.
COUNT_DIFF_TOLERANCE = 20

_COLUMNS = (
    "trade_date",
    "up_count", "down_count", "flat_count", "total_count", "suspended_count",
    "limit_up_count", "limit_down_count",
    "total_amount", "total_volume_hand",
    "prev_trade_date", "prev_total_amount", "prev_total_volume_hand",
    "amount_change", "amount_change_pct", "volume_change_delta_hand", "volume_change_pct",
    "stock_up_count", "stock_down_count", "stock_flat_count",
    "up_amount", "down_amount", "flat_amount",
    "up_volume_hand", "down_volume_hand", "flat_volume_hand",
    "unclassified_count", "unclassified_amount", "unclassified_volume_hand",
    "arms_volume", "arms_amount",
    "universe_count", "matched_stock_count", "delisted_stock_count",
    "coverage_amount_ratio", "coverage_volume_ratio",
    "count_diff_up", "count_diff_down", "count_diff_flat",
    "is_partial", "quality_flag", "computed_at",
)

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS market_breadth_daily (
    trade_date DATE PRIMARY KEY,
    up_count INTEGER NOT NULL,
    down_count INTEGER NOT NULL,
    flat_count INTEGER NOT NULL,
    total_count INTEGER NOT NULL,
    suspended_count INTEGER NOT NULL,
    limit_up_count INTEGER,
    limit_down_count INTEGER,
    total_amount DOUBLE NOT NULL,
    total_volume_hand DOUBLE NOT NULL,
    prev_trade_date DATE,
    prev_total_amount DOUBLE,
    prev_total_volume_hand DOUBLE,
    amount_change DOUBLE,
    amount_change_pct DOUBLE,
    volume_change_delta_hand DOUBLE,
    volume_change_pct DOUBLE,
    stock_up_count INTEGER,
    stock_down_count INTEGER,
    stock_flat_count INTEGER,
    up_amount DOUBLE,
    down_amount DOUBLE,
    flat_amount DOUBLE,
    up_volume_hand DOUBLE,
    down_volume_hand DOUBLE,
    flat_volume_hand DOUBLE,
    unclassified_count INTEGER,
    unclassified_amount DOUBLE,
    unclassified_volume_hand DOUBLE,
    arms_volume DOUBLE,
    arms_amount DOUBLE,
    universe_count INTEGER,
    matched_stock_count INTEGER,
    delisted_stock_count INTEGER,
    coverage_amount_ratio DOUBLE,
    coverage_volume_ratio DOUBLE,
    count_diff_up INTEGER,
    count_diff_down INTEGER,
    count_diff_flat INTEGER,
    is_partial BOOLEAN NOT NULL DEFAULT FALSE,
    quality_flag VARCHAR NOT NULL DEFAULT 'ok',
    computed_at TIMESTAMP NOT NULL
)
"""

_UPSERT_SQL = (
    f"INSERT INTO market_breadth_daily ({', '.join(_COLUMNS)}) VALUES ({', '.join(['?'] * len(_COLUMNS))}) "
    f"ON CONFLICT (trade_date) DO UPDATE SET "
    + ", ".join(f"{column} = EXCLUDED.{column}" for column in _COLUMNS if column != "trade_date")
)


# --------------------------------------------------------------------------- database


def _connect() -> duckdb.DuckDBPyConnection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(DATABASE_PATH))
    conn.execute(_SCHEMA_SQL)
    # Older deployments created the table before these columns existed.
    conn.execute("ALTER TABLE market_breadth_daily ADD COLUMN IF NOT EXISTS delisted_stock_count INTEGER")
    conn.execute("ALTER TABLE market_breadth_daily ADD COLUMN IF NOT EXISTS unclassified_count INTEGER")
    conn.execute("ALTER TABLE market_breadth_daily ADD COLUMN IF NOT EXISTS unclassified_amount DOUBLE")
    conn.execute("ALTER TABLE market_breadth_daily ADD COLUMN IF NOT EXISTS unclassified_volume_hand DOUBLE")
    return conn


def table_ready() -> bool:
    """Return True when the breadth table already exists."""
    if not DATABASE_PATH.exists():
        return False
    conn = duckdb.connect(str(DATABASE_PATH), read_only=True)
    try:
        rows = conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_name = 'market_breadth_daily'"
        ).fetchall()
        return bool(rows)
    finally:
        conn.close()


def upsert_breadth_rows(rows: list[dict]) -> int:
    """Insert or replace breadth rows by trade_date; returns the row count."""
    if not rows:
        return 0
    payload = [tuple(row[column] for column in _COLUMNS) for row in rows]
    conn = _connect()
    try:
        conn.executemany(_UPSERT_SQL, payload)
    finally:
        conn.close()
    return len(payload)


def load_breadth_rows(start_date: date | None = None, end_date: date | None = None) -> list[dict]:
    """Read persisted breadth rows ordered by trade_date."""
    if not table_ready():
        return []
    query = "SELECT * FROM market_breadth_daily WHERE 1 = 1"
    params: list[object] = []
    if start_date is not None:
        query += " AND trade_date >= ?"
        params.append(start_date)
    if end_date is not None:
        query += " AND trade_date <= ?"
        params.append(end_date)
    query += " ORDER BY trade_date"
    with duckdb.connect(str(DATABASE_PATH), read_only=True) as conn:
        cursor = conn.execute(query, params)
        names = [item[0] for item in cursor.description]
        return [dict(zip(names, row)) for row in cursor.fetchall()]


def load_breadth_day(trade_date: date) -> dict | None:
    """Read one persisted breadth row."""
    rows = load_breadth_rows(trade_date, trade_date)
    return rows[0] if rows else None


def load_breadth_row_at_or_before(trade_date: date) -> dict | None:
    """Read the newest persisted row whose trade_date is <= ``trade_date``."""
    if not table_ready():
        return None
    with duckdb.connect(str(DATABASE_PATH), read_only=True) as conn:
        cursor = conn.execute(
            "SELECT * FROM market_breadth_daily WHERE trade_date <= ? "
            "ORDER BY trade_date DESC LIMIT 1",
            [trade_date],
        )
        row = cursor.fetchone()
        if row is None:
            return None
        names = [item[0] for item in cursor.description]
        return dict(zip(names, row))


# --------------------------------------------------------------------------- helpers


def _change_pct(current: float | None, previous: float | None) -> float | None:
    if current is None or previous is None or previous <= 0:
        return None
    return round((current / previous - 1) * 100, 2)


def _arms_index(up_count: int, down_count: int, up_measure: float, down_measure: float) -> float | None:
    if up_count <= 0 or down_count <= 0 or up_measure <= 0 or down_measure <= 0:
        return None
    return round((up_count * down_measure) / (down_count * up_measure), 4)


def _load_index_bars(client: TdxClient, code: str) -> list:
    series = timed_eltdx_call(
        f'bars.get("{code}", period="day", all_pages=True, page_size={MAX_PAGE_SIZE})',
        lambda: client.bars.get(
            code, period="day", start=0, all_pages=True, page_size=MAX_PAGE_SIZE
        ),
    )
    return list(series.bars)


def _to_date(value) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()[:10]
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def _load_delisted_codes(start_date: date, end_date: date) -> list[str]:
    """Return delisted A-share codes that were still listed inside the window.

    The current code table only contains live securities, so historical
    aggregates miss names delisted since then. AkShare publishes the delisted
    lists; eltdx can read their daily bars through ``delisted_bars``.
    """
    try:
        import akshare as ak
    except Exception:  # pragma: no cover - optional dependency at runtime
        logger.warning("market breadth backfill: akshare unavailable, delisted stocks skipped")
        return []

    sources = (
        ("sh", "stock_info_sh_delist", "公司代码", "上市日期", "暂停上市日期", ("6",)),
        ("sz", "stock_info_sz_delist", "证券代码", "上市日期", "终止上市日期", ("0", "3")),
    )
    codes: set[str] = set()
    for market, function_name, code_column, list_column, end_column, prefixes in sources:
        try:
            frame = getattr(ak, function_name)()
        except Exception:
            logger.exception("market breadth backfill: %s failed, delisted %s skipped", function_name, market)
            continue
        for record in frame.to_dict(orient="records"):
            raw_code = str(record.get(code_column, "")).strip()
            if not raw_code.isdigit() or not raw_code.startswith(prefixes):
                continue
            listed = _to_date(record.get(list_column))
            delisted = _to_date(record.get(end_column))
            if listed is None or delisted is None:
                continue
            if listed <= end_date and delisted >= start_date:
                codes.add(f"{market}{raw_code}")
    logger.info("market breadth backfill: %d delisted codes in window", len(codes))
    return sorted(codes)


def _new_acc() -> dict:
    return {
        "up": 0, "down": 0, "flat": 0,
        "up_amt": 0.0, "down_amt": 0.0, "flat_amt": 0.0,
        "up_vol": 0.0, "down_vol": 0.0, "flat_vol": 0.0,
        # 上市首日等没有官方前收盘的 bar：方向未知，但金额/量仍计入覆盖率。
        "unknown": 0, "unknown_amt": 0.0, "unknown_vol": 0.0,
    }


def _accumulate(acc: dict, trade_date: date, direction: int | None, bar) -> None:
    bucket = acc[trade_date]
    if direction is None:
        bucket["unknown"] += 1
        bucket["unknown_amt"] += float(bar.amount or 0)
        bucket["unknown_vol"] += float(bar.volume_lots or 0)
        return
    key = ("up", "down", "flat")[direction]
    bucket[key] += 1
    bucket[f"{key}_amt"] += float(bar.amount or 0)
    bucket[f"{key}_vol"] += float(bar.volume_lots or 0)


def _direction(close: float, reference: float) -> int | None:
    if close <= 0 or reference <= 0:
        return None
    if close > reference:
        return 0
    if close < reference:
        return 1
    return 2


def _build_rows(
    acc: dict,
    index_by_date: dict,
    limit_by_date: dict,
    all_dates: list[date],
    position: dict[date, int],
    start_date: date,
    end_date: date,
    universe_count: int,
    delisted_stock_count: int = 0,
) -> list[dict]:
    rows = []
    now = datetime.now(SHANGHAI)
    for index in range(position[start_date], position[end_date] + 1):
        trade_date = all_dates[index]
        official = index_by_date[trade_date]
        limit_bar = limit_by_date.get(trade_date)
        previous = all_dates[index - 1] if index > 0 else None
        previous_bar = index_by_date.get(previous) if previous else None

        up_count = round(official.close)
        down_count = round(official.open)
        flat_count = round(official.low)
        total_count = round(official.high)
        suspended_count = max(0, total_count - up_count - down_count - flat_count)

        total_amount = float(official.amount)
        total_volume_hand = float(official.volume_lots) * INDEX_BAR_VOLUME_TO_HAND
        prev_amount = float(previous_bar.amount) if previous_bar else None
        prev_volume_hand = (
            float(previous_bar.volume_lots) * INDEX_BAR_VOLUME_TO_HAND if previous_bar else None
        )

        counts = acc.get(trade_date)
        if counts is None:
            counts = _new_acc()
        stock_amount = (
            counts["up_amt"] + counts["down_amt"] + counts["flat_amt"] + counts["unknown_amt"]
        )
        stock_volume = (
            counts["up_vol"] + counts["down_vol"] + counts["flat_vol"] + counts["unknown_vol"]
        )
        matched = counts["up"] + counts["down"] + counts["flat"]

        coverage_amount = round(stock_amount / total_amount, 6) if total_amount else None
        coverage_volume = round(stock_volume / total_volume_hand, 6) if total_volume_hand else None
        diff_up = counts["up"] - up_count
        diff_down = counts["down"] - down_count
        diff_flat = counts["flat"] - flat_count

        is_partial = trade_date == now.date() and now.time() < MARKET_CLOSE
        if is_partial:
            quality = "partial"
        elif coverage_amount is None or coverage_amount < LOW_COVERAGE_THRESHOLD:
            quality = "low_coverage"
        elif coverage_amount > HIGH_COVERAGE_THRESHOLD:
            quality = "over_coverage"
        elif max(abs(diff_up), abs(diff_down), abs(diff_flat)) > COUNT_DIFF_TOLERANCE:
            quality = "count_mismatch"
        else:
            quality = "ok"

        amount_change = total_amount - prev_amount if prev_amount is not None else None
        volume_change = total_volume_hand - prev_volume_hand if prev_volume_hand is not None else None

        rows.append(
            {
                "trade_date": trade_date,
                "up_count": up_count,
                "down_count": down_count,
                "flat_count": flat_count,
                "total_count": total_count,
                "suspended_count": suspended_count,
                "limit_up_count": round(limit_bar.close) if limit_bar else None,
                "limit_down_count": round(limit_bar.open) if limit_bar else None,
                "total_amount": total_amount,
                "total_volume_hand": total_volume_hand,
                "prev_trade_date": previous,
                "prev_total_amount": prev_amount,
                "prev_total_volume_hand": prev_volume_hand,
                "amount_change": amount_change,
                "amount_change_pct": _change_pct(total_amount, prev_amount),
                "volume_change_delta_hand": volume_change,
                "volume_change_pct": _change_pct(total_volume_hand, prev_volume_hand),
                "stock_up_count": counts["up"],
                "stock_down_count": counts["down"],
                "stock_flat_count": counts["flat"],
                "up_amount": counts["up_amt"],
                "down_amount": counts["down_amt"],
                "flat_amount": counts["flat_amt"],
                "up_volume_hand": counts["up_vol"],
                "down_volume_hand": counts["down_vol"],
                "flat_volume_hand": counts["flat_vol"],
                "unclassified_count": counts["unknown"],
                "unclassified_amount": counts["unknown_amt"],
                "unclassified_volume_hand": counts["unknown_vol"],
                "arms_volume": _arms_index(counts["up"], counts["down"], counts["up_vol"], counts["down_vol"]),
                "arms_amount": _arms_index(counts["up"], counts["down"], counts["up_amt"], counts["down_amt"]),
                "universe_count": universe_count,
                "matched_stock_count": matched,
                "delisted_stock_count": delisted_stock_count,
                "coverage_amount_ratio": coverage_amount,
                "coverage_volume_ratio": coverage_volume,
                "count_diff_up": diff_up,
                "count_diff_down": diff_down,
                "count_diff_flat": diff_flat,
                "is_partial": is_partial,
                "quality_flag": quality,
                "computed_at": datetime.now(SHANGHAI).replace(tzinfo=None),
            }
        )
    return rows


# --------------------------------------------------------------------------- compute


def _aggregate_delisted(
    client: TdxClient,
    codes: list[str],
    acc: dict,
    chunk_start: date,
    chunk_end: date,
) -> int:
    """Add delisted securities to the per-date aggregates.

    Their bars come from the delisted K-line command (unadjusted daily), which
    is exactly what we want here: amounts and volumes are raw and the bar's own
    previous close is the official reference price.
    """
    if not codes:
        return 0
    matched = 0
    batches = [codes[offset:offset + BATCH_SIZE] for offset in range(0, len(codes), BATCH_SIZE)]
    for batch in batches:
        series_by_code: dict[str, object] = {}
        try:
            series_by_code = client.delisted_bars.get(
                batch, period="day", all_pages=True, page_size=MAX_PAGE_SIZE, batch_size=POOL_SIZE
            )
        except Exception:
            logger.exception("market breadth backfill: delisted batch failed, retrying one by one")
            for code in batch:
                try:
                    series_by_code[code] = client.delisted_bars.get(
                        code, period="day", all_pages=True, page_size=MAX_PAGE_SIZE
                    )
                except Exception:
                    logger.warning("market breadth backfill: delisted bars missing for %s", code)
        for code, series in series_by_code.items():
            bars = list(series.bars)
            for index, bar in enumerate(bars):
                trade_date = bar.time.date()
                if trade_date < chunk_start or trade_date > chunk_end:
                    continue
                reference = bar.last_close_price_milli / 1000.0 if bar.last_close_price_milli else None
                if reference is None and index > 0:
                    reference = bars[index - 1].close
                direction = _direction(bar.close, reference) if reference else None
                if direction is None and bar.close <= 0:
                    continue
                _accumulate(acc, trade_date, direction, bar)
                matched += 1
    logger.info(
        "market breadth backfill: %d delisted codes, %d bars matched into chunk",
        len(codes), matched,
    )
    return matched


def _aggregate_chunk(
    client: TdxClient,
    codes: list[str],
    delisted_codes: list[str],
    index_by_date: dict,
    limit_by_date: dict,
    all_dates: list[date],
    position: dict[date, int],
    chunk_start: date,
    chunk_end: date,
) -> list[dict]:
    """Pull one chunk of stock daily bars and aggregate it per trade date."""
    start_pos = position[chunk_start]
    end_pos = position[chunk_end]
    # Anchor on the chunk end date instead of a bar offset: ``start`` counts
    # bars per stock, so suspensions would shift the page and drop bars that
    # belong to the window. ``anchor_date`` is date aligned for every stock.
    count = end_pos - start_pos + 1 + MARGIN_BARS
    if count > MAX_PAGE_SIZE:
        raise ValueError(
            f"chunk needs {count} bars per stock, above the {MAX_PAGE_SIZE}-bar page limit; "
            "reduce CHUNK_TRADING_DAYS"
        )
    logger.info(
        "market breadth backfill: chunk %s..%s, anchor=%s count=%d codes=%d",
        chunk_start.isoformat(), chunk_end.isoformat(), chunk_end.isoformat(), count, len(codes),
    )

    acc: dict[date, dict] = defaultdict(_new_acc)
    batches = [codes[offset:offset + BATCH_SIZE] for offset in range(0, len(codes), BATCH_SIZE)]
    chunk_started = perf_counter()
    for number, batch in enumerate(batches, start=1):
        series_by_code = timed_eltdx_call(
            f"bars.get(anchor={chunk_end}, batch {number}/{len(batches)}, {len(batch)} codes)",
            lambda batch=batch: client.bars.get(
                batch,
                period="day",
                anchor_date=chunk_end,
                count=count,
                adjust="qfq",
                batch_size=POOL_SIZE,
            ),
        )
        for code in batch:
            series = series_by_code.get(code)
            if not series:
                continue
            bars = list(series.bars)
            for index, bar in enumerate(bars):
                trade_date = bar.time.date()
                if trade_date < chunk_start or trade_date > chunk_end:
                    continue
                reference = bar.last_close_price_milli / 1000.0 if bar.last_close_price_milli else None
                if reference is None and index > 0:
                    reference = bars[index - 1].close
                direction = _direction(bar.close, reference) if reference else None
                if direction is None and bar.close <= 0:
                    continue
                _accumulate(acc, trade_date, direction, bar)
        if number == 1 or number % 10 == 0 or number == len(batches):
            logger.info(
                "market breadth backfill: batch %d/%d done in %.2fs; matched=%d",
                number, len(batches), perf_counter() - chunk_started,
                sum(acc[d]["up"] + acc[d]["down"] + acc[d]["flat"] for d in acc),
            )

    _aggregate_delisted(client, delisted_codes, acc, chunk_start, chunk_end)

    return _build_rows(
        acc, index_by_date, limit_by_date, all_dates, position,
        chunk_start, chunk_end, len(codes), len(delisted_codes),
    )


def compute_breadth_window(start_date: date, end_date: date) -> list[dict]:
    """Compute breadth rows for every trading day in [start_date, end_date]."""
    if start_date > end_date:
        raise ValueError("start_date 不能晚于 end_date")
    started = perf_counter()
    with TdxClient(timeout=12, pool_size=POOL_SIZE) as client:
        index_bars = _load_index_bars(client, BREADTH_INDEX)
        limit_bars = _load_index_bars(client, LIMIT_INDEX)
        index_by_date = {bar.time.date(): bar for bar in index_bars}
        limit_by_date = {bar.time.date(): bar for bar in limit_bars}
        all_dates = sorted(index_by_date)
        if not all_dates:
            raise RuntimeError("880005 未返回任何日 K")
        if start_date < all_dates[0]:
            raise ValueError(
                f"起始日期 {start_date.isoformat()} 早于统计指数数据范围 "
                f"（{all_dates[0].isoformat()} 起）"
            )
        position = {value: index for index, value in enumerate(all_dates)}
        target_dates = [value for value in all_dates if start_date <= value <= end_date]
        if not target_dates:
            raise ValueError(
                f"{start_date.isoformat()} 至 {end_date.isoformat()} 之间没有交易日"
            )
        codes = timed_eltdx_call("codes.all_a_shares", client.codes.all_a_shares)
        delisted_codes = [
            code for code in _load_delisted_codes(start_date, end_date) if code not in set(codes)
        ]
        logger.info(
            "market breadth backfill: %d trading days (%s..%s), %d live codes, %d delisted codes",
            len(target_dates), target_dates[0].isoformat(), target_dates[-1].isoformat(),
            len(codes), len(delisted_codes),
        )
        rows: list[dict] = []
        for offset in range(0, len(target_dates), CHUNK_TRADING_DAYS):
            chunk = target_dates[offset:offset + CHUNK_TRADING_DAYS]
            rows.extend(
                _aggregate_chunk(
                    client, codes, delisted_codes, index_by_date, limit_by_date, all_dates, position,
                    chunk[0], chunk[-1],
                )
            )
    logger.info(
        "market breadth backfill: %d rows in %.1fs", len(rows), perf_counter() - started,
    )
    return rows


def summarize_rows(rows: list[dict]) -> dict:
    """Return quality statistics for a freshly computed window."""
    if not rows:
        return {"rows": 0}
    coverage = sorted(row["coverage_amount_ratio"] for row in rows if row["coverage_amount_ratio"] is not None)
    diffs = [max(abs(row["count_diff_up"]), abs(row["count_diff_down"]), abs(row["count_diff_flat"])) for row in rows]
    flags: dict[str, int] = {}
    for row in rows:
        flags[row["quality_flag"]] = flags.get(row["quality_flag"], 0) + 1
    return {
        "rows": len(rows),
        "start": rows[0]["trade_date"],
        "end": rows[-1]["trade_date"],
        "coverage_min": coverage[0] if coverage else None,
        "coverage_p50": coverage[len(coverage) // 2] if coverage else None,
        "coverage_max": coverage[-1] if coverage else None,
        "count_diff_max": max(diffs) if diffs else None,
        "dates_with_small_diff": sum(1 for value in diffs if value <= COUNT_DIFF_TOLERANCE),
        "delisted_codes": max((row.get("delisted_stock_count") or 0) for row in rows),
        "quality_flags": flags,
    }
