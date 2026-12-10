"""Background CSI 500 intraday pattern scanner backed by eltdx daily bars."""

import logging
import threading
from datetime import datetime, timedelta
from time import perf_counter
from zoneinfo import ZoneInfo

from eltdx import TdxClient

from app.core.eltdx import timed_eltdx_call

logger = logging.getLogger("uvicorn.error")
SHANGHAI = ZoneInfo("Asia/Shanghai")

SCAN_INTERVAL_SEC = 60
BAR_COUNT = 33
VOL_WINDOW = 30
VOL_QUANTILE = 0.70
BREAKOUT_LOOKBACK = 20
MIN_FANBAO_AMPLITUDE = 4.0
YUNXIAN_MIN_PREV_DROP_PCT = 3.0
YUNXIAN_MA_PERIOD = 10
LIMIT_UP_TOLERANCE = 0.002
DEDUP_MINUTES = 20
BATCH_SIZE = 40
POOL_SIZE = 4
HISTORY_LOOKAROUND = 40


def _linear_quantile(values, quantile):
    values = sorted(float(value) for value in values)
    if not values:
        return 0.0
    position = (len(values) - 1) * quantile
    lower = int(position)
    upper = min(lower + 1, len(values) - 1)
    fraction = position - lower
    return values[lower] + (values[upper] - values[lower]) * fraction


def _limit_up_pct(code):
    stock_code = code[-6:]
    if stock_code.startswith(("8", "4")):
        return 29.0
    if stock_code.startswith(("300", "301", "688", "689")):
        return 19.0
    if stock_code.startswith(("600", "601", "603", "605", "000", "001", "002")):
        return 9.5
    return 29.0


def _is_limit_up(code, current, previous_close):
    if previous_close <= 0:
        return False
    theoretical_limit = previous_close * (1 + _limit_up_pct(code) / 100)
    return current >= theoretical_limit * (1 - LIMIT_UP_TOLERANCE)


def _evaluate_bars(code, name, bars, signal_time=None):
    if len(bars) < BAR_COUNT:
        return None
    opens = [float(bar.open) for bar in bars]
    highs = [float(bar.high) for bar in bars]
    lows = [float(bar.low) for bar in bars]
    closes = [float(bar.close) for bar in bars]
    volumes = [float(bar.volume_lots) for bar in bars]

    if any(value <= 0 for value in (opens[-1], highs[-1], lows[-1], closes[-1], closes[-2])):
        return None

    historical_volumes = volumes[-(VOL_WINDOW + 2):-2]
    if len(historical_volumes) < VOL_WINDOW:
        return None
    yesterday_volume = volumes[-2]
    volume_q70 = _linear_quantile(historical_volumes, VOL_QUANTILE)
    volume_ok = yesterday_volume >= volume_q70
    volume_percentile = sum(value <= yesterday_volume for value in historical_volumes) / len(historical_volumes) * 100

    previous_open, previous_high, previous_low, previous_close = opens[-2], highs[-2], lows[-2], closes[-2]
    current_open, current_high, current_low, current_close = opens[-1], highs[-1], lows[-1], closes[-1]
    if _is_limit_up(code, current_close, previous_close):
        return None

    previous_is_down = previous_close < previous_open
    current_is_up = current_close > current_open
    previous_drop_pct = (previous_close / previous_open - 1) * 100 if previous_open else 0
    prior_close = closes[-3]
    previous_amplitude = (previous_high - previous_low) / prior_close * 100 if prior_close > 0 else 0

    fanbao = (
        previous_is_down and current_is_up and current_close > previous_high
        and previous_amplitude >= MIN_FANBAO_AMPLITUDE
    )

    ma_values = closes[-(YUNXIAN_MA_PERIOD + 2):-2]
    ma_ok = len(ma_values) == YUNXIAN_MA_PERIOD and previous_close < sum(ma_values) / len(ma_values)
    yunxian = (
        previous_is_down and previous_drop_pct <= -YUNXIAN_MIN_PREV_DROP_PCT
        and current_is_up and current_high <= previous_open
        and current_low >= previous_close and ma_ok
    )

    prior_20_high = max(highs[-(BREAKOUT_LOOKBACK + 1):-1])
    prior_20_high_before_yesterday = max(highs[-(BREAKOUT_LOOKBACK + 2):-2])
    yesterday_already_broke = closes[-2] >= prior_20_high_before_yesterday
    breakout = current_close > prior_20_high and not yesterday_already_broke

    labels = []
    if fanbao and volume_ok:
        labels.append("反包")
    if yunxian and volume_ok:
        labels.append("孕线")
    if breakout and volume_ok:
        labels.append("突破")
    if not labels:
        return None

    return {
        "code": code,
        "name": name or code,
        "patterns": labels,
        "close": round(current_close, 3),
        "volume_ratio": round(yesterday_volume / volume_q70, 2) if volume_q70 else None,
        "yesterday_volume_percentile": round(volume_percentile, 1),
        "previous_drop_pct": round(previous_drop_pct, 2),
        "previous_amplitude_pct": round(previous_amplitude, 2),
        "breakout_pct": round((current_close / prior_20_high - 1) * 100, 2) if prior_20_high else None,
        "last_seen": signal_time or datetime.now(SHANGHAI).strftime("%H:%M:%S"),
    }


class CSI500Scanner:
    def __init__(self, default_mode="live"):
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._state = {
            "running": False,
            "phase": "idle",
            "message": "",
            "total": 0,
            "scanned": 0,
            "failed": 0,
            "skipped": 0,
            "mode": default_mode,
            "selected_date": None,
            "last_run": None,
            "last_duration_seconds": None,
            "signals": [],
            "daily_signals": [],
        }
        self._last_signal_at = {}
        self._daily_signal_map = {}
        self._signal_date = None

    def status(self):
        with self._lock:
            return {**self._state, "signals": list(self._state["signals"]), "daily_signals": list(self._state["daily_signals"])}

    def start(self):
        with self._lock:
            if self._thread and self._thread.is_alive():
                return self.status()
            self._stop = threading.Event()
            self._state.update(running=True, mode="live", selected_date=None, phase="starting", message="正在连接 eltdx 并加载中证500成分股", signals=[], daily_signals=[], scanned=0, failed=0, skipped=0)
            self._thread = threading.Thread(target=self._run_live, name="csi500-live-scanner", daemon=True)
            self._thread.start()
            return self.status()

    def start_backtest(self, trade_date):
        with self._lock:
            if self._thread and self._thread.is_alive():
                return self.status()
            self._stop = threading.Event()
            selected_date = trade_date.isoformat()
            self._state.update(
                running=True, mode="history", selected_date=selected_date,
                phase="starting", message=f"正在准备 {selected_date} 的回溯扫描",
                signals=[], daily_signals=[], scanned=0, failed=0, skipped=0,
            )
            self._thread = threading.Thread(
                target=self._run_backtest,
                args=(trade_date,),
                name="csi500-history-scanner",
                daemon=True,
            )
            self._thread.start()
            return self.status()

    def stop(self):
        if not (self._thread and self._thread.is_alive()):
            with self._lock:
                self._state.update(running=False, phase="stopped", message="扫描未运行")
                return self.status()
        self._stop.set()
        with self._lock:
            mode = self._state.get("mode", "live")
            message = "正在停止回溯扫描，等待当前批次结束" if mode == "history" else "正在停止扫描，等待当前批次结束"
            self._state.update(phase="stopping", message=message)
            return self.status()

    def _set_state(self, **values):
        with self._lock:
            self._state.update(values)

    @staticmethod
    def _in_trading_hours(now):
        minute = now.hour * 60 + now.minute
        return (9 * 60 + 30 <= minute <= 11 * 60 + 30) or (13 * 60 <= minute <= 15 * 60)

    def _load_members(self, client):
        started = perf_counter()
        member_table = timed_eltdx_call("helpers.index_members(000905)", lambda: client.helpers.index_members("000905"))
        members = [(item.full_code, item.name) for item in member_table.rows if item.full_code]
        logger.info("CSI500 scanner: loaded %d/%s index members in %.2fs", len(members), member_table.total, perf_counter() - started)
        if not members:
            raise RuntimeError("eltdx 未返回中证500成分股")
        return members

    def _run_live(self):
        try:
            with TdxClient(timeout=8, pool_size=POOL_SIZE) as client:
                self._set_state(phase="loading_members", message="正在获取中证500成分股")
                members = self._load_members(client)
                self._set_state(total=len(members), phase="waiting_market", message="成分股已加载，等待交易时段")

                while not self._stop.is_set():
                    now = datetime.now(SHANGHAI)
                    if not self._in_trading_hours(now):
                        self._set_state(phase="waiting_market", message="当前非交易时段，等待交易时段")
                        self._stop.wait(15)
                        continue

                    today = now.date().isoformat()
                    if self._signal_date != today:
                        self._signal_date = today
                        self._last_signal_at.clear()
                        self._daily_signal_map.clear()

                    cycle_started = perf_counter()
                    new_signals = []
                    scanned = 0
                    failed = 0
                    scan_members = [
                        (code, name) for code, name in members
                        if code not in self._last_signal_at
                        or now - self._last_signal_at[code] >= timedelta(minutes=DEDUP_MINUTES)
                    ]
                    self._set_state(phase="scanning", message="正在扫描中证500成分股", total=len(scan_members), scanned=0, failed=0, signals=[])
                    for offset in range(0, len(scan_members), BATCH_SIZE):
                        if self._stop.is_set():
                            break
                        chunk = scan_members[offset:offset + BATCH_SIZE]
                        chunk_started = perf_counter()
                        try:
                            series_by_code = client.bars.get(
                                [code for code, _ in chunk],
                                period="day",
                                count=BAR_COUNT,
                                adjust="qfq",
                                batch_size=POOL_SIZE,
                            )
                            for code, name in chunk:
                                series = series_by_code.get(code)
                                signal = _evaluate_bars(code, name, series.bars if series else ())
                                scanned += 1
                                if signal:
                                    previous = self._last_signal_at.get(code)
                                    if previous and now - previous < timedelta(minutes=DEDUP_MINUTES):
                                        continue
                                    self._last_signal_at[code] = now
                                    self._daily_signal_map[code] = signal
                                    new_signals.append(signal)
                        except Exception:
                            failed += len(chunk)
                            logger.exception("CSI500 scanner: K-line batch %d-%d failed", offset + 1, offset + len(chunk))
                        self._set_state(scanned=scanned, failed=failed)
                        logger.info(
                            "CSI500 scanner: K-line batch %d-%d/%d completed in %.2fs; scanned=%d signals=%d failed=%d",
                            offset + 1, offset + len(chunk), len(scan_members), perf_counter() - chunk_started,
                            scanned, len(new_signals), failed,
                        )

                    duration = round(perf_counter() - cycle_started, 2)
                    self._set_state(
                        phase="running" if not self._stop.is_set() else "stopping",
                        message="扫描完成，等待下一轮" if not self._stop.is_set() else "扫描即将停止",
                        scanned=scanned,
                        failed=failed,
                        last_run=datetime.now(SHANGHAI).isoformat(timespec="seconds"),
                        last_duration_seconds=duration,
                        signals=new_signals,
                        daily_signals=sorted(self._daily_signal_map.values(), key=lambda item: item["last_seen"], reverse=True),
                    )
                    logger.info(
                        "CSI500 scanner: cycle finished in %.2fs; scanned=%d new_signals=%d failed=%d",
                        duration, scanned, len(new_signals), failed,
                    )
                    wait_seconds = max(1, SCAN_INTERVAL_SEC - (perf_counter() - cycle_started))
                    self._stop.wait(wait_seconds)
        except Exception as exc:
            logger.exception("CSI500 scanner stopped with an error")
            self._set_state(phase="error", message=str(exc))
        finally:
            self._set_state(running=False, phase="stopped" if self._state["phase"] != "error" else "error")

    def _run_backtest(self, trade_date):
        started = perf_counter()
        try:
            now = datetime.now(SHANGHAI)
            if trade_date > now.date():
                raise ValueError("回溯日期不能晚于今天")
            if trade_date == now.date() and self._in_trading_hours(now):
                raise ValueError("当前交易日尚未结束，请选择已完成的交易日")

            with TdxClient(timeout=8, pool_size=POOL_SIZE) as client:
                self._set_state(phase="loading_members", message="正在获取当前中证500成分股")
                members = self._load_members(client)
                self._set_state(phase="locating_date", message=f"正在定位 {trade_date.isoformat()} 的指数日 K")
                index_series = timed_eltdx_call(
                    'bars.get("sh000905", period="day", all_pages=True, page_size=800)',
                    lambda: client.bars.get(
                        "sh000905", period="day", all_pages=True, page_size=800, adjust="qfq"
                    ),
                )
                index_bars = list(index_series.bars)
                target_index = next(
                    (index for index, bar in enumerate(index_bars) if bar.time.date() == trade_date),
                    None,
                )
                if target_index is None:
                    raise ValueError(
                        f"eltdx 未找到 {trade_date.isoformat()} 的中证500指数日 K，"
                        "请确认该日期为有数据的交易日"
                    )

                newer_bars = len(index_bars) - target_index - 1
                request_start = max(0, newer_bars - HISTORY_LOOKAROUND)
                request_count = BAR_COUNT + HISTORY_LOOKAROUND * 2
                self._set_state(
                    total=len(members),
                    phase="scanning_history",
                    message=f"正在回溯 {trade_date.isoformat()} 中证500成分股",
                    scanned=0,
                    failed=0,
                    skipped=0,
                )
                signals = []
                scanned = 0
                failed = 0
                skipped = 0

                for offset in range(0, len(members), BATCH_SIZE):
                    if self._stop.is_set():
                        break
                    chunk = members[offset:offset + BATCH_SIZE]
                    chunk_started = perf_counter()
                    try:
                        series_by_code = client.bars.get(
                            [code for code, _ in chunk],
                            period="day",
                            start=request_start,
                            count=request_count,
                            adjust="qfq",
                            batch_size=POOL_SIZE,
                        )
                        for code, name in chunk:
                            series = series_by_code.get(code)
                            bars = list(series.bars) if series else []
                            day_index = next(
                                (index for index, bar in enumerate(bars) if bar.time.date() == trade_date),
                                None,
                            )
                            if day_index is None:
                                skipped += 1
                                continue
                            end = day_index + 1
                            signal_bars = bars[max(0, end - BAR_COUNT):end]
                            signal = _evaluate_bars(
                                code, name, signal_bars, signal_time=trade_date.isoformat()
                            )
                            scanned += 1
                            if signal:
                                signals.append(signal)
                    except Exception:
                        failed += len(chunk)
                        logger.exception(
                            "CSI500 historical scanner: K-line batch %d-%d failed",
                            offset + 1,
                            offset + len(chunk),
                        )

                    self._set_state(scanned=scanned, failed=failed, skipped=skipped)
                    logger.info(
                        "CSI500 historical scanner: batch %d-%d/%d in %.2fs; "
                        "scanned=%d signals=%d skipped=%d failed=%d",
                        offset + 1,
                        offset + len(chunk),
                        len(members),
                        perf_counter() - chunk_started,
                        scanned,
                        len(signals),
                        skipped,
                        failed,
                    )

                duration = round(perf_counter() - started, 2)
                stopped = self._stop.is_set()
                self._set_state(
                    phase="stopped" if stopped else "complete",
                    message="回溯已停止" if stopped else f"{trade_date.isoformat()} 回溯完成",
                    scanned=scanned,
                    failed=failed,
                    skipped=skipped,
                    last_run=datetime.now(SHANGHAI).isoformat(timespec="seconds"),
                    last_duration_seconds=duration,
                    signals=signals,
                    daily_signals=signals,
                )
                logger.info(
                    "CSI500 historical scanner: %s finished in %.2fs; "
                    "scanned=%d signals=%d skipped=%d failed=%d",
                    trade_date.isoformat(),
                    duration,
                    scanned,
                    len(signals),
                    skipped,
                    failed,
                )
        except Exception as exc:
            logger.exception("CSI500 historical scanner failed for %s", trade_date.isoformat())
            self._set_state(phase="error", message=str(exc))
        finally:
            self._set_state(running=False)


csi500_scanner = CSI500Scanner("live")
csi500_history_scanner = CSI500Scanner("history")
