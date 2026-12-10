"""Live and historical market breadth data from eltdx.

单位约定：成交量统一为“手”（100 股），成交额统一为“元”。
带 ``_hand`` 后缀的字段都是手；统计指数（880005/880001/000001/399001）的
日 K 成交量字段本身是“百手”，使用前必须乘 :data:`INDEX_BAR_VOLUME_TO_HAND`。
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from functools import lru_cache
from time import perf_counter
from zoneinfo import ZoneInfo

from eltdx import TdxClient

from app.core.eltdx import timed_eltdx_call
from app.data_sources.market.tencent import fetch_full_market_snapshot

logger = logging.getLogger("uvicorn.error")
SHANGHAI = ZoneInfo("Asia/Shanghai")
HISTORY_BATCH_SIZE = 80
HISTORY_BAR_COUNT = 3
HISTORY_POOL_SIZE = 4
# 880005/880001/000001 等统计指数的日 K 成交量字段单位是“百手”（= 1 万股），
# 比快照里的 total_hand（手）小 100 倍；用指数日 K 计算成交量环比前必须换算成手。
INDEX_BAR_VOLUME_TO_HAND = 100


def _price_direction(current, reference):
    if current is None or reference is None or current <= 0 or reference <= 0:
        return None
    return "up" if current > reference else "down" if current < reference else "flat"


def aggregate_directional(observations):
    """Aggregate valid (direction, volume, amount) observations by price direction."""
    groups = {
        "up": {"count": 0, "volume": 0.0, "amount": 0.0},
        "down": {"count": 0, "volume": 0.0, "amount": 0.0},
        "flat": {"count": 0, "volume": 0.0, "amount": 0.0},
    }
    for direction, volume, amount in observations:
        group = groups[direction]
        group["count"] += 1
        group["volume"] += volume
        group["amount"] += amount
    return groups


def calculate_arms_indices(directional):
    """Calculate TRIN/Arms Index from matching up/down stock aggregates."""
    up = directional["up"]
    down = directional["down"]

    def calculate(measure):
        up_measure = up[measure]
        down_measure = down[measure]
        if up["count"] <= 0 or down["count"] <= 0 or up_measure <= 0 or down_measure <= 0:
            return None
        # (advancers / decliners) / (up measure / down measure)
        return round((up["count"] * down_measure) / (down["count"] * up_measure), 4)

    return {"volume": calculate("volume"), "amount": calculate("amount")}


def get_tencent_live_market_breadth():
    """Build the live breadth view from Tencent spot fields, reusing domain aggregation."""
    snapshot = fetch_full_market_snapshot()
    frame = snapshot["frame"]
    observations = []
    total_volume_hand = total_amount = 0.0
    up_count = down_count = flat_count = 0
    valid_count = 0
    for row in frame.to_dict(orient="records"):
        try:
            code = str(row.get("code", ""))
            price = float(row.get("zxj") or 0)
            change = float(row.get("zd") or 0)
            volume_hand = float(row.get("volume") or 0)
            amount_yuan = float(row.get("turnover") or 0) * 10000
        except (TypeError, ValueError):
            continue
        if price <= 0:
            continue
        direction = "up" if change > 0 else "down" if change < 0 else "flat"
        observations.append((direction, volume_hand, amount_yuan))
        total_volume_hand += volume_hand
        total_amount += amount_yuan
        valid_count += 1
        if direction == "up":
            up_count += 1
        elif direction == "down":
            down_count += 1
        else:
            flat_count += 1

    directional = aggregate_directional(observations)
    result = {
        "source": "tencent",
        "as_of": datetime.now(SHANGHAI).isoformat(timespec="seconds"),
        "up_count": up_count,
        "down_count": down_count,
        "flat_count": flat_count,
        "suspended_count": max(0, len(frame) - valid_count),
        "total_count": valid_count,
        "limit_up_count": None,
        "limit_down_count": None,
        # 腾讯 volume 字段单位是“手”，与 eltdx 快照口径一致。
        "total_volume_hand": total_volume_hand,
        "total_amount": total_amount,
        "previous_total_volume_hand": None,
        "volume_change_delta_hand": None,
        "previous_total_amount": None,
        "volume_change_pct": None,
        "amount_change_pct": None,
        "directional": directional,
        "arms_index": calculate_arms_indices(directional),
        "quote_count": valid_count,
        "elapsed_seconds": snapshot["elapsed_seconds"],
    }
    logger.info(
        "tencent live market breadth: rows=%d valid=%d up=%d down=%d flat=%d "
        "volume_hand=%.2f amount_yuan=%.2f elapsed=%.3fs",
        len(frame), valid_count, up_count, down_count, flat_count,
        total_volume_hand, total_amount, snapshot["elapsed_seconds"],
    )
    return result


def _change_pct(current, previous):
    if current is None or previous is None or previous <= 0:
        return None
    return round((current / previous - 1) * 100, 2)


@lru_cache(maxsize=1)
def _cached_market_snapshot(cache_key: int):
    started = perf_counter()
    logger.info("eltdx market breadth: starting refresh")
    with TdxClient(timeout=8, pool_size=4) as client:
        stat = timed_eltdx_call("helpers.market_stat", client.helpers.market_stat)
        market_series = timed_eltdx_call(
            'bars.get("sh880005", period="day", count=3)',
            lambda: client.bars.get("sh880005", period="day", count=3),
        )
        market_bars = list(market_series.bars)
        today = datetime.now(SHANGHAI).date()
        current_bar_index = next(
            (i for i in range(len(market_bars) - 1, -1, -1) if market_bars[i].time.date() == today),
            next((i for i in range(len(market_bars) - 1, -1, -1) if market_bars[i].amount > 0), None),
        )
        current_bar = market_bars[current_bar_index] if current_bar_index is not None else None
        previous_bar = next(
            (
                market_bars[i] for i in range((current_bar_index or 0) - 1, -1, -1)
                if market_bars[i].amount > 0
            ),
            None,
        ) if current_bar_index is not None else None
        codes = timed_eltdx_call("codes.all_a_shares", client.codes.all_a_shares)
        batches = [codes[offset:offset + 80] for offset in range(0, len(codes), 80)]
        logger.info("eltdx market breadth: %d A-share codes in %d snapshot batches", len(codes), len(batches))

        def fetch_batch(batch_number, batch):
            return timed_eltdx_call(
                f"quotes.get_snapshots batch {batch_number}/{len(batches)} ({len(batch)} codes)",
                lambda: client.quotes.get_snapshots(batch, on_missing="skip"),
            )

        with ThreadPoolExecutor(max_workers=4) as executor:
            jobs = ((number, batch) for number, batch in enumerate(batches, start=1))
            quotes = [
                quote
                for batch_quotes in executor.map(lambda job: fetch_batch(*job), jobs)
                for quote in batch_quotes
            ]
        logger.info("eltdx market breadth: received %d quote snapshots", len(quotes))

    # 成交额两边都是“元”（bar.amount 与 stat.total_amount 同量级、同口径）。
    previous_amount = float(previous_bar.amount) if previous_bar else None
    # 成交量需要换算：指数日 K 的 volume_lots 单位是“百手”，而
    # market_stat.total_volume / quote.total_hand 单位是“手”，相差 100 倍。
    previous_volume_hand = float(previous_bar.volume_lots) * INDEX_BAR_VOLUME_TO_HAND if previous_bar else None
    current_volume_hand = float(current_bar.volume_lots) * INDEX_BAR_VOLUME_TO_HAND if current_bar else None
    volume_change_delta_hand = (
        current_volume_hand - previous_volume_hand
        if current_volume_hand is not None and previous_volume_hand is not None
        else None
    )
    amount_change_pct = _change_pct(float(stat.total_amount), previous_amount)
    # 当前与上一交易日的成交量取同日 K 的同一字段，换算成手后再比较；
    # market_stat.total_volume 是另一路快照字段，不能和未换算的 volume_lots 混算。
    volume_change_pct = _change_pct(current_volume_hand, previous_volume_hand)
    logger.info(
        "live market turnover comparison date=%s previous_date=%s amount=%.2f previous_amount=%s amount_change_pct=%s "
        "market_stat_volume_hand=%s bar_current_volume_hand=%s bar_previous_volume_hand=%s "
        "volume_change_delta_hand=%s volume_change_pct=%s bar_volume_to_hand=%d",
        today.isoformat(), previous_bar.time.date().isoformat() if previous_bar else "unknown",
        stat.total_amount, f"{previous_amount:.2f}" if previous_amount is not None else "unknown",
        amount_change_pct, stat.total_volume,
        f"{current_volume_hand:.2f}" if current_volume_hand is not None else "unknown",
        f"{previous_volume_hand:.2f}" if previous_volume_hand is not None else "unknown",
        f"{volume_change_delta_hand:.2f}" if volume_change_delta_hand is not None else "unknown",
        volume_change_pct, INDEX_BAR_VOLUME_TO_HAND,
    )

    observations = []
    for quote in quotes:
        direction = _price_direction(quote.last_price, quote.pre_close_price)
        if direction is None:
            continue
        observations.append((direction, float(quote.total_hand or 0), float(quote.amount or 0)))
    groups = aggregate_directional(observations)

    return {
        "as_of": datetime.now(SHANGHAI).isoformat(timespec="seconds"),
        "up_count": stat.up_count,
        "down_count": stat.down_count,
        "flat_count": stat.neutral_count,
        "suspended_count": stat.suspended_count,
        "total_count": stat.total_count,
        "limit_up_count": stat.limit_up_count,
        "limit_down_count": stat.limit_down_count,
        # 成交量统一为“手”：total_volume_hand 来自快照，带 _hand 的环比字段来自换算后的指数日 K。
        "total_volume_hand": stat.total_volume,
        "total_amount": stat.total_amount,
        "previous_total_volume_hand": previous_volume_hand,
        "volume_change_delta_hand": volume_change_delta_hand,
        "previous_total_amount": previous_amount,
        "volume_change_pct": volume_change_pct,
        "amount_change_pct": amount_change_pct,
        "directional": groups,
        "arms_index": calculate_arms_indices(groups),
        "quote_count": len(quotes),
        "elapsed_seconds": round(perf_counter() - started, 2),
    }


def get_live_market_breadth():
    cache_key = int(datetime.now().timestamp() // 30)
    return _cached_market_snapshot(cache_key)


def get_historical_market_breadth():
    started = perf_counter()
    logger.info("eltdx market breadth history: requesting market-stat daily bars")
    with TdxClient(timeout=8, pool_size=HISTORY_POOL_SIZE) as client:
        breadth_series = timed_eltdx_call(
            'bars.get("sh880005", period="day", count=15)',
            lambda: client.bars.get("sh880005", period="day", count=15),
        )
        limit_series = timed_eltdx_call(
            'bars.get("sh880006", period="day", count=15)',
            lambda: client.bars.get("sh880006", period="day", count=15),
        )

        codes = timed_eltdx_call("codes.all_a_shares (historical breadth)", client.codes.all_a_shares)

        limit_by_date = {bar.time.date(): bar for bar in limit_series.bars}
        now = datetime.now(SHANGHAI)
        minute = now.hour * 60 + now.minute
        in_trading_hours = (9 * 60 + 30 <= minute <= 11 * 60 + 30) or (13 * 60 <= minute <= 15 * 60)
        breadth_bars = list(breadth_series.bars)
        latest_index = next(
            (
                i for i in range(len(breadth_bars) - 1, -1, -1)
                if breadth_bars[i].volume_lots > 0 and breadth_bars[i].amount > 0
                and (not in_trading_hours or breadth_bars[i].time.date() < now.date())
            ),
            None,
        )
        if latest_index is None:
            raise RuntimeError("统计指数未返回有成交量的历史日 K 数据")
        latest = breadth_bars[latest_index]
        previous_market_bar = next(
            (
                breadth_bars[i] for i in range(latest_index - 1, -1, -1)
                if breadth_bars[i].volume_lots > 0 and breadth_bars[i].amount > 0
            ),
            None,
        )

        # 880005 encodes up/down/flat/total counts in close/open/low/high.
        up_count = round(latest.close)
        down_count = round(latest.open)
        flat_count = round(latest.low)
        total_count = round(latest.high)
        limits = limit_by_date.get(latest.time.date())
        trade_date = latest.time.date()
        previous_trade_date = previous_market_bar.time.date() if previous_market_bar else None
        directional_observations = []
        valid_bars = 0
        target_bars = 0
        previous_bars = 0
        # 逐只个股的日 K 成交量字段单位是“手”，累加后仍是手，无需换算。
        total_volume_hand = 0.0
        total_amount = 0.0
        previous_total_volume_hand = 0.0
        previous_total_amount = 0.0
        failed = 0
        batches = [codes[offset:offset + HISTORY_BATCH_SIZE] for offset in range(0, len(codes), HISTORY_BATCH_SIZE)]
        logger.info(
            "eltdx market breadth history: aggregating %d stocks for %s in %d batches (%d codes/batch, pool=%d)",
            len(codes), trade_date.isoformat(), len(batches), HISTORY_BATCH_SIZE, HISTORY_POOL_SIZE,
        )
        for offset, batch in enumerate(batches, start=1):
            batch_started = perf_counter()
            try:
                series_by_code = timed_eltdx_call(
                    f'bars.get(history batch {offset}/{len(batches)}, {len(batch)} codes, count={HISTORY_BAR_COUNT})',
                    lambda batch=batch: client.bars.get(
                        batch,
                        period="day",
                        start=0,
                        count=HISTORY_BAR_COUNT,
                        adjust="qfq",
                        batch_size=HISTORY_POOL_SIZE,
                    ),
                )
                for code in batch:
                    series = series_by_code.get(code)
                    bars = list(series.bars) if series else []
                    target_index = next(
                        (index for index, bar in enumerate(bars) if bar.time.date() == trade_date),
                        None,
                    )
                    if target_index is None:
                        continue
                    current = bars[target_index]
                    current_volume = float(current.volume_lots or 0)
                    current_amount = float(current.amount or 0)
                    total_volume_hand += current_volume
                    total_amount += current_amount
                    target_bars += 1

                    previous_day_bar = next(
                        (bar for bar in bars if previous_trade_date and bar.time.date() == previous_trade_date),
                        None,
                    )
                    if previous_day_bar is not None:
                        previous_total_volume_hand += float(previous_day_bar.volume_lots or 0)
                        previous_total_amount += float(previous_day_bar.amount or 0)
                        previous_bars += 1

                    if target_index == 0:
                        continue
                    previous = bars[target_index - 1]
                    direction = _price_direction(current.close, previous.close)
                    if direction is None:
                        continue
                    directional_observations.append((direction, current_volume, current_amount))
                    valid_bars += 1
            except Exception:
                failed += len(batch)
                logger.exception(
                    "eltdx market breadth history: daily-bar batch %d/%d failed (%d-%d of %d stocks)",
                    offset, len(batches), (offset - 1) * HISTORY_BATCH_SIZE + 1,
                    min(offset * HISTORY_BATCH_SIZE, len(codes)), len(codes),
                )
            if offset == 1 or offset % 10 == 0 or offset == len(batches):
                logger.info(
                    "eltdx market breadth history: batch %d/%d finished in %.2fs; aggregated=%d failed=%d",
                    offset, len(batches), perf_counter() - batch_started, valid_bars, failed,
                )

        if not codes:
            raise RuntimeError("eltdx 未返回 A 股代码列表")
        if valid_bars == 0:
            raise RuntimeError(f"未能获取 {trade_date.isoformat()} 的个股日 K 线数据")
        directional = aggregate_directional(directional_observations)
        # 统计指数日 K 的成交量单位是百手，换算成手后再与个股累加值对比。
        index_volume_hand = float(latest.volume_lots or 0) * INDEX_BAR_VOLUME_TO_HAND
        index_amount = float(latest.amount or 0)
        logger.info(
            "historical breadth diagnostics date=%s stocks=%d/%d failed=%d "
            "stock_volume_hand=%.2f index_volume_hand=%.2f volume_stock_vs_index=%.4f "
            "stock_amount=%.2f index_amount=%.2f amount_stock_vs_index=%.4f "
            "previous_date=%s previous_stocks=%d previous_stock_volume_hand=%.2f previous_stock_amount=%.2f "
            "up=(count:%d,volume:%.2f,amount:%.2f) "
            "down=(count:%d,volume:%.2f,amount:%.2f) "
            "flat=(count:%d,volume:%.2f,amount:%.2f)",
            trade_date.isoformat(), valid_bars, len(codes), failed,
            total_volume_hand, index_volume_hand, total_volume_hand / index_volume_hand if index_volume_hand else 0,
            total_amount, index_amount, total_amount / index_amount if index_amount else 0,
            previous_trade_date.isoformat() if previous_trade_date else "unknown",
            previous_bars, previous_total_volume_hand, previous_total_amount,
            directional["up"]["count"], directional["up"]["volume"], directional["up"]["amount"],
            directional["down"]["count"], directional["down"]["volume"], directional["down"]["amount"],
            directional["flat"]["count"], directional["flat"]["volume"], directional["flat"]["amount"],
        )
        return {
            "mode": "history",
            "as_of": latest.time.date().isoformat(),
            "up_count": up_count,
            "down_count": down_count,
            "flat_count": flat_count,
            "suspended_count": max(0, total_count - up_count - down_count - flat_count),
            "total_count": total_count,
            "limit_up_count": round(limits.close) if limits else 0,
            "limit_down_count": round(limits.open) if limits else 0,
            # Keep ratio denominators on the same source and units as the directional numerators.
            "total_volume_hand": total_volume_hand,
            "total_amount": total_amount,
            "previous_total_volume_hand": previous_total_volume_hand if previous_bars else None,
            "volume_change_delta_hand": (
                total_volume_hand - previous_total_volume_hand if previous_bars else None
            ),
            "previous_total_amount": previous_total_amount if previous_bars else None,
            "volume_change_pct": _change_pct(total_volume_hand, previous_total_volume_hand if previous_bars else None),
            "amount_change_pct": _change_pct(total_amount, previous_total_amount if previous_bars else None),
            "directional": directional,
            "arms_index": calculate_arms_indices(directional),
            "quote_count": valid_bars,
            "turnover_count": target_bars,
            "failed_count": failed,
            "elapsed_seconds": round(perf_counter() - started, 2),
        }
