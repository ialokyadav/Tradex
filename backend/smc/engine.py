"""Provider-agnostic SMC and technical-analysis engine.

All outputs are price-action candidates calculated from supplied OHLCV candles.
They are not evidence of institutional ownership or guaranteed trading signals.
"""
from datetime import datetime, time, timezone as dt_timezone
from math import isfinite
from zoneinfo import ZoneInfo
from statistics import median


def normalize_candles(candles):
    """Validate candles without forward/back filling missing market observations."""
    rows, seen = [], set()
    rejected = 0
    for source_index, candle in enumerate(candles or []):
        try:
            values = {
                "time": candle.get("time", source_index),
                "open": float(candle["open"]),
                "high": float(candle["high"]),
                "low": float(candle["low"]),
                "close": float(candle["close"]),
                "volume": float(candle.get("volume") or 0),
            }
            if any(not isfinite(values[key]) for key in ("open", "high", "low", "close", "volume")):
                raise ValueError("non-finite candle")
            if values["volume"] < 0:
                raise ValueError("negative volume")
            if min(values["open"], values["high"], values["low"], values["close"]) <= 0:
                raise ValueError("non-positive price")
            if values["high"] < max(values["open"], values["close"], values["low"]):
                raise ValueError("invalid high")
            if values["low"] > min(values["open"], values["close"], values["high"]):
                raise ValueError("invalid low")
            stamp = str(values["time"])
            if stamp in seen:
                rejected += 1
                continue
            seen.add(stamp)
            values["index"] = len(rows)
            rows.append(values)
        except (KeyError, TypeError, ValueError, OverflowError):
            rejected += 1
    return rows, rejected


def _true_ranges(rows):
    result = []
    previous_close = None
    for row in rows:
        high, low = row["high"], row["low"]
        tr = high - low if previous_close is None else max(
            high - low, abs(high - previous_close), abs(low - previous_close)
        )
        result.append(max(tr, 1e-12))
        previous_close = row["close"]
    return result


def _ema(values, period):
    if not values:
        return []
    alpha = 2.0 / (period + 1)
    output = [values[0]]
    for value in values[1:]:
        output.append(alpha * value + (1 - alpha) * output[-1])
    return output


def calculate_indicators(rows):
    """Calculate latest-bar technical indicators from validated OHLCV candles."""
    closes = [row["close"] for row in rows]
    highs = [row["high"] for row in rows]
    lows = [row["low"] for row in rows]
    volumes = [row["volume"] for row in rows]
    if not rows:
        return {}

    def mean(values):
        return sum(values) / len(values) if values else None

    def sma(values, period):
        return mean(values[-min(period, len(values)):]) if values else None

    def rolling_std(values, period):
        window = values[-min(period, len(values)):]
        avg = mean(window)
        return (sum((value - avg) ** 2 for value in window) / len(window)) ** 0.5 if window else None

    tr = _true_ranges(rows)
    atr = mean(tr[-min(14, len(tr)):])
    atr10 = []
    for index in range(len(rows)):
        lookback = min(10, index + 1)
        atr10.append(mean(tr[index - lookback + 1:index + 1]))

    ema9, ema12, ema21, ema26, ema50 = (
        _ema(closes, 9), _ema(closes, 12), _ema(closes, 21), _ema(closes, 26), _ema(closes, 50)
    )
    gains, losses = [], []
    for before, after in zip(closes, closes[1:]):
        delta = after - before
        gains.append(max(delta, 0))
        losses.append(max(-delta, 0))
    window = min(14, len(gains))
    avg_gain = mean(gains[-window:]) if window else 0
    avg_loss = mean(losses[-window:]) if window else 0
    rsi = 100.0 if avg_loss == 0 and avg_gain else 50.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)

    macd_series = [a - b for a, b in zip(ema12, ema26)]
    macd_line = macd_series[-1]
    macd_signal = _ema(macd_series, 9)[-1]
    total_volume = sum(volumes)
    vwap = sum(row["close"] * row["volume"] for row in rows) / total_volume if total_volume else None

    bollinger_mid = sma(closes, 20)
    bollinger_std = rolling_std(closes, 20)
    bollinger_upper = bollinger_mid + 2 * bollinger_std
    bollinger_lower = bollinger_mid - 2 * bollinger_std

    stochastic_values = []
    for index in range(len(rows)):
        period = min(14, index + 1)
        high = max(highs[index - period + 1:index + 1])
        low = min(lows[index - period + 1:index + 1])
        stochastic_values.append((closes[index] - low) / (high - low) * 100 if high > low else 50.0)
    stochastic_k = stochastic_values[-1]
    stochastic_d = mean(stochastic_values[-3:])

    plus_dm, minus_dm = [], []
    for index in range(1, len(rows)):
        up = highs[index] - highs[index - 1]
        down = lows[index - 1] - lows[index]
        plus_dm.append(up if up > down and up > 0 else 0.0)
        minus_dm.append(down if down > up and down > 0 else 0.0)
    dm_period = min(14, len(plus_dm))
    avg_plus_dm = mean(plus_dm[-dm_period:]) if dm_period else 0
    avg_minus_dm = mean(minus_dm[-dm_period:]) if dm_period else 0
    avg_tr_dm = mean(tr[-dm_period:]) if dm_period else 0
    plus_di = 100 * avg_plus_dm / avg_tr_dm if avg_tr_dm else 0.0
    minus_di = 100 * avg_minus_dm / avg_tr_dm if avg_tr_dm else 0.0
    dx_series = []
    for index in range(len(plus_dm)):
        period = min(14, index + 1)
        local_plus = mean(plus_dm[index - period + 1:index + 1]) or 0
        local_minus = mean(minus_dm[index - period + 1:index + 1]) or 0
        local_tr = mean(tr[index - period + 1:index + 1]) or 0
        pdi = 100 * local_plus / local_tr if local_tr else 0
        mdi = 100 * local_minus / local_tr if local_tr else 0
        denominator = pdi + mdi
        dx_series.append(100 * abs(pdi - mdi) / denominator if denominator else 0)
    adx = mean(dx_series[-min(14, len(dx_series)):]) if dx_series else 0.0

    final_upper, final_lower = [], []
    direction = 1
    supertrend = None
    for index, row in enumerate(rows):
        midpoint = (row["high"] + row["low"]) / 2
        basic_upper = midpoint + 3.0 * atr10[index]
        basic_lower = midpoint - 3.0 * atr10[index]
        if index == 0:
            upper, lower = basic_upper, basic_lower
        else:
            upper = basic_upper if basic_upper < final_upper[-1] or closes[index - 1] > final_upper[-1] else final_upper[-1]
            lower = basic_lower if basic_lower > final_lower[-1] or closes[index - 1] < final_lower[-1] else final_lower[-1]
        if index > 0:
            if direction == 1 and row["close"] < lower:
                direction = -1
            elif direction == -1 and row["close"] > upper:
                direction = 1
        final_upper.append(upper)
        final_lower.append(lower)
        supertrend = lower if direction == 1 else upper

    profile = []
    profile_bins = 12
    profile_low, profile_high = min(lows), max(highs)
    if profile_high > profile_low:
        width = (profile_high - profile_low) / profile_bins
        totals = [0.0] * profile_bins
        for row in rows:
            typical = (row["high"] + row["low"] + row["close"]) / 3
            bin_index = min(profile_bins - 1, max(0, int((typical - profile_low) / width)))
            totals[bin_index] += row["volume"]
        profile = [
            {"price": round(profile_low + (index + 0.5) * width, 4), "volume": round(volume, 2)}
            for index, volume in sorted(enumerate(totals), key=lambda pair: pair[1], reverse=True)[:3]
        ]

    previous = rows[-1]
    pivot = (previous["high"] + previous["low"] + previous["close"]) / 3
    range_value = previous["high"] - previous["low"]
    return {
        "last_price": closes[-1],
        "atr": round(atr, 4),
        "ema_9": round(ema9[-1], 4),
        "ema_21": round(ema21[-1], 4),
        "ema_50": round(ema50[-1], 4),
        "sma_20": round(sma(closes, 20), 4),
        "sma_50": round(sma(closes, 50), 4),
        "rsi_14": round(rsi, 2),
        "macd": round(macd_line, 5),
        "macd_signal": round(macd_signal, 5),
        "macd_histogram": round(macd_line - macd_signal, 5),
        "vwap": round(vwap, 4) if vwap is not None else None,
        "bollinger_mid_20": round(bollinger_mid, 4),
        "bollinger_upper_20": round(bollinger_upper, 4),
        "bollinger_lower_20": round(bollinger_lower, 4),
        "stochastic_k_14": round(stochastic_k, 2),
        "stochastic_d_3": round(stochastic_d, 2),
        "adx_14": round(adx, 2),
        "plus_di_14": round(plus_di, 2),
        "minus_di_14": round(minus_di, 2),
        "supertrend_10_3": round(supertrend, 4) if supertrend is not None else None,
        "supertrend_direction": "bullish" if direction == 1 else "bearish",
        "last_candle_pivot": round(pivot, 4),
        "last_candle_r1": round(2 * pivot - previous["low"], 4),
        "last_candle_s1": round(2 * pivot - previous["high"], 4),
        "last_candle_r2": round(pivot + range_value, 4),
        "last_candle_s2": round(pivot - range_value, 4),
        "volume_profile_high_volume_nodes": profile,
        "volume": volumes[-1],
        "method_note": "ADX uses rolling directional-movement averages; Supertrend is ATR(10) × 3; volume profile is a 12-bin typical-price approximation, not tick-level volume-at-price.",
    }


def _confirmed_swings(rows, window):
    highs, lows = [], []
    for pivot in range(window, len(rows) - window):
        sample = rows[pivot - window:pivot + window + 1]
        if rows[pivot]["high"] == max(item["high"] for item in sample):
            highs.append({"price": rows[pivot]["high"], "index": pivot, "confirmed_at": pivot + window, "time": rows[pivot]["time"]})
        if rows[pivot]["low"] == min(item["low"] for item in sample):
            lows.append({"price": rows[pivot]["low"], "index": pivot, "confirmed_at": pivot + window, "time": rows[pivot]["time"]})
    return highs, lows


def _session_liquidity(rows):
    """Summarize the latest and prior NSE cash/F&O session from timestamped intraday candles."""
    market_tz = ZoneInfo("Asia/Kolkata")

    def local_time(value):
        if isinstance(value, datetime):
            parsed = value
        else:
            text = str(value or "").strip()
            try:
                numeric = float(text)
                if abs(numeric) < 1_000_000_000:
                    return None
                if abs(numeric) > 100_000_000_000:
                    numeric /= 1000
                parsed = datetime.fromtimestamp(numeric, tz=dt_timezone.utc)
            except (TypeError, ValueError, OverflowError, OSError):
                try:
                    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
                except (TypeError, ValueError):
                    return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=market_tz)
        return parsed.astimezone(market_tz)

    grouped = {}
    for row in rows:
        stamp = local_time(row.get("time"))
        if stamp is None or not (time(9, 15) <= stamp.time() <= time(15, 30)):
            continue
        grouped.setdefault(stamp.date(), []).append((stamp, row))
    dates = sorted(grouped)
    if not dates:
        return {
            "status": "UNAVAILABLE",
            "timezone": "Asia/Kolkata",
            "reason": "The selected candle feed did not provide parseable intraday NSE session timestamps.",
            "current_session": None,
            "previous_session": None,
            "opening_range_15m": None,
            "previous_session_sweeps": [],
        }

    latest_date = dates[-1]
    latest_rows = sorted(grouped[latest_date], key=lambda item: item[0])
    current_high = max(row["high"] for _, row in latest_rows)
    current_low = min(row["low"] for _, row in latest_rows)
    opening = [row for stamp, row in latest_rows if time(9, 15) <= stamp.time() < time(9, 30)]
    opening_range = None
    if opening:
        opening_range = {
            "high": round(max(row["high"] for row in opening), 4),
            "low": round(min(row["low"] for row in opening), 4),
            "candle_count": len(opening),
            "window": "09:15-09:30 Asia/Kolkata",
        }

    previous = None
    sweeps = []
    if len(dates) >= 2:
        previous_date = dates[-2]
        previous_rows = [row for _, row in grouped[previous_date]]
        previous_high = max(row["high"] for row in previous_rows)
        previous_low = min(row["low"] for row in previous_rows)
        previous = {
            "date": previous_date.isoformat(),
            "high": round(previous_high, 4),
            "low": round(previous_low, 4),
        }
        for stamp, row in latest_rows:
            if row["high"] > previous_high and row["close"] < previous_high:
                sweeps.append({
                    "type": "PREVIOUS_SESSION_HIGH_SWEEP",
                    "level": round(previous_high, 4),
                    "time": stamp.isoformat(),
                    "side": "buy-side",
                })
            if row["low"] < previous_low and row["close"] > previous_low:
                sweeps.append({
                    "type": "PREVIOUS_SESSION_LOW_SWEEP",
                    "level": round(previous_low, 4),
                    "time": stamp.isoformat(),
                    "side": "sell-side",
                })

    return {
        "status": "AVAILABLE",
        "timezone": "Asia/Kolkata",
        "current_session": {
            "date": latest_date.isoformat(),
            "high": round(current_high, 4),
            "low": round(current_low, 4),
            "candle_count": len(latest_rows),
        },
        "previous_session": previous,
        "opening_range_15m": opening_range,
        "previous_session_sweeps": sweeps[-10:],
        "method": "Latest two available timestamped intraday sessions in the provider candle window; session levels are based on returned candles only.",
    }


def _equal_liquidity_pools(pivots, rows, side, tolerance):
    """Group confirmed swing points into equal-high/low liquidity candidates."""
    pools = []
    used = set()
    for index, pivot in enumerate(pivots):
        if index in used:
            continue
        matches = [
            (other_index, other)
            for other_index, other in enumerate(pivots[index + 1:], start=index + 1)
            if other_index not in used and abs(other["price"] - pivot["price"]) <= tolerance
        ]
        if not matches:
            continue
        group = [pivot] + [item for _, item in matches]
        used.add(index)
        used.update(other_index for other_index, _ in matches)
        level = sum(item["price"] for item in group) / len(group)
        confirmed_at = max(item["confirmed_at"] for item in group)
        later = rows[confirmed_at + 1:]
        if side == "buy-side":
            swept = any(candle["high"] > level + tolerance and candle["close"] < level for candle in later)
            pool_type = "EQUAL_HIGHS"
        else:
            swept = any(candle["low"] < level - tolerance and candle["close"] > level for candle in later)
            pool_type = "EQUAL_LOWS"
        pools.append({
            "type": pool_type,
            "side": side,
            "level": round(level, 4),
            "tolerance": round(tolerance, 4),
            "touches": len(group),
            "first_time": group[0]["time"],
            "latest_time": group[-1]["time"],
            "status": "swept" if swept else "resting",
        })
    return pools[-20:]


def _dealing_range(rows, swing_highs, swing_lows):
    """Describe premium/discount location inside the recent confirmed swing range."""
    recent_start = max(0, len(rows) - 100)
    highs = [item for item in swing_highs if item["index"] >= recent_start]
    lows = [item for item in swing_lows if item["index"] >= recent_start]
    if not highs or not lows:
        return {"high": None, "low": None, "equilibrium": None, "position_pct": None, "zone": "unavailable"}
    high = max(item["price"] for item in highs)
    low = min(item["price"] for item in lows)
    if high <= low:
        return {"high": round(high, 4), "low": round(low, 4), "equilibrium": None, "position_pct": None, "zone": "unavailable"}
    equilibrium = (high + low) / 2
    position = (rows[-1]["close"] - low) / (high - low) * 100
    zone = "premium" if position > 55 else "discount" if position < 45 else "equilibrium"
    return {
        "high": round(high, 4),
        "low": round(low, 4),
        "equilibrium": round(equilibrium, 4),
        "position_pct": round(position, 2),
        "zone": zone,
        "lookback_candles": len(rows) - recent_start,
        "method": "Recent confirmed swing extremes over at most 100 candles; 45-55% is the equilibrium band.",
    }




def _cluster_price_zones(pivots, side, current_price, atr):
    """Cluster confirmed swing pivots into dynamic support/resistance zones."""
    tolerance = max(atr * 0.22, current_price * 0.0005)
    clusters = []
    for pivot in pivots:
        price = float(pivot["price"])
        if side == "support" and price > current_price:
            continue
        if side == "resistance" and price < current_price:
            continue
        match = next(
            (cluster for cluster in clusters
             if abs(sum(cluster["prices"]) / len(cluster["prices"]) - price) <= tolerance),
            None,
        )
        if match is None:
            clusters.append({"prices": [price], "pivots": [pivot]})
        else:
            match["prices"].append(price)
            match["pivots"].append(pivot)

    zones = []
    for cluster in clusters:
        center = sum(cluster["prices"]) / len(cluster["prices"])
        half_width = tolerance
        distance = abs(current_price - center)
        zones.append({
            "side": side,
            "low": round(center - half_width, 4),
            "high": round(center + half_width, 4),
            "midpoint": round(center, 4),
            "touches": len(cluster["pivots"]),
            "distance": round(distance, 4),
            "distance_atr": round(distance / max(atr, 1e-9), 3),
            "first_seen": cluster["pivots"][0]["time"],
            "last_seen": cluster["pivots"][-1]["time"],
            "status": "near" if distance <= atr * 0.6 else "active",
            "strength": min(100, 35 + (len(cluster["pivots"]) - 1) * 15),
            "method": "cluster of confirmed swing pivots; tolerance is 0.22 ATR or 0.05% of price",
        })
    return sorted(zones, key=lambda zone: zone["distance"])[:8]


def _early_warning(rows, trend, bias, support_zones, resistance_zones, atr, true_ranges):
    """Flag pre-breakout/reversal watch conditions; never emits a probability."""
    latest = rows[-1]
    close = latest["close"]
    body = abs(latest["close"] - latest["open"])
    lower_wick = min(latest["open"], latest["close"]) - latest["low"]
    upper_wick = latest["high"] - max(latest["open"], latest["close"])
    recent_ranges = true_ranges[-5:]
    compression_ratio = (
        sum(recent_ranges) / len(recent_ranges) / max(atr, 1e-9)
        if recent_ranges else None
    )
    compression = compression_ratio is not None and compression_ratio < 0.80
    support = support_zones[0] if support_zones else None
    resistance = resistance_zones[0] if resistance_zones else None
    near_support = bool(support and support["distance_atr"] <= 0.60)
    near_resistance = bool(resistance and resistance["distance_atr"] <= 0.60)

    event = "WAIT"
    direction = "neutral"
    reasons = []
    if near_resistance and bias == "bullish" and compression:
        event, direction = "BULLISH_BREAKOUT_WATCH", "bullish"
        reasons = ["price is approaching a confirmed resistance zone", "recent candle ranges are contracting", "market structure bias is bullish"]
    elif near_support and bias == "bearish" and compression:
        event, direction = "BEARISH_BREAKDOWN_WATCH", "bearish"
        reasons = ["price is approaching a confirmed support zone", "recent candle ranges are contracting", "market structure bias is bearish"]
    elif near_support and latest["close"] > latest["open"] and lower_wick >= max(body * 1.2, atr * 0.08):
        event, direction = "SUPPORT_REJECTION_WATCH", "bullish"
        reasons = ["price is near a confirmed support zone", "latest candle shows a lower-wick rejection"]
    elif near_resistance and latest["close"] < latest["open"] and upper_wick >= max(body * 1.2, atr * 0.08):
        event, direction = "RESISTANCE_REJECTION_WATCH", "bearish"
        reasons = ["price is near a confirmed resistance zone", "latest candle shows an upper-wick rejection"]
    else:
        reasons = ["no pre-breakout or rejection condition currently meets the configured rules"]

    return {
        "event": event,
        "direction": direction,
        "confirmed": False,
        "probability": None,
        "compression": compression,
        "compression_ratio": round(compression_ratio, 3) if compression_ratio is not None else None,
        "nearest_support": support,
        "nearest_resistance": resistance,
        "reasons": reasons,
        "confirmation_required": (
            "Wait for a candle close beyond the relevant zone with displacement and volume confirmation; "
            "a watch condition is not a trade entry."
        ),
        "method": "ATR-normalized proximity + five-bar range compression + existing structure bias or rejection wick",
    }


def analyze_market_structure(candles, swing_window=3, impulse_atr_multiple=1.2):
    rows, rejected = normalize_candles(candles)
    empty = {
        "order_blocks": [], "structure_breaks": [], "fair_value_gaps": [],
        "liquidity_sweeps": [], "liquidity_levels": [], "liquidity_pools": [],
        "dealing_range": {"high": None, "low": None, "equilibrium": None, "position_pct": None, "zone": "unavailable"},
        "session_liquidity": {"status": "UNAVAILABLE", "current_session": None, "previous_session": None, "opening_range_15m": None, "previous_session_sweeps": []},
        "indicators": {},
        "summary": {"trend": "unknown", "bias": "unknown", "setup_score": 0, "score_components": {}, "relative_volume": None, "last_price": rows[-1]["close"] if rows else None, "support": None, "resistance": None, "atr": None, "valid_candles": len(rows), "rejected_candles": rejected},
        "method": "confirmed swing pivots + ATR displacement + zone lifecycle",
        "disclaimer": "Educational OHLCV heuristics only. They cannot identify institutional order ownership or predict future prices.",
    }
    if len(rows) < max(20, swing_window * 2 + 5):
        empty["method"] = "insufficient valid candle history"
        return empty

    tr = _true_ranges(rows)
    atrs = []
    for i in range(len(rows)):
        start = max(0, i - 13)
        atrs.append(sum(tr[start:i + 1]) / (i - start + 1))
    swing_highs, swing_lows = _confirmed_swings(rows, swing_window)
    order_blocks, breaks, gaps, sweeps = [], [], [], []
    trend = "range"
    broken_highs, broken_lows = set(), set()

    for i in range(2, len(rows)):
        row = rows[i]
        available_highs = [p for p in swing_highs if p["confirmed_at"] < i and p["index"] not in broken_highs]
        available_lows = [p for p in swing_lows if p["confirmed_at"] < i and p["index"] not in broken_lows]
        high_pivot = available_highs[-1] if available_highs else None
        low_pivot = available_lows[-1] if available_lows else None
        atr = max(atrs[i], 1e-9)
        body = abs(row["close"] - row["open"])
        bullish_displacement = row["close"] > row["open"] and body >= atr * impulse_atr_multiple
        bearish_displacement = row["close"] < row["open"] and body >= atr * impulse_atr_multiple

        if high_pivot and row["close"] > high_pivot["price"]:
            kind = "CHoCH" if trend == "bearish" else "BOS"
            breaks.append({"type": kind, "side": "bullish", "level": high_pivot["price"], "time": row["time"], "index": i, "pivot_index": high_pivot["index"], "displacement": bullish_displacement})
            broken_highs.add(high_pivot["index"])
            trend = "bullish"
            origin = next((rows[j] for j in range(i - 1, max(-1, i - 6), -1) if rows[j]["close"] < rows[j]["open"]), None)
            if origin and bullish_displacement:
                order_blocks.append({
                    "side": "bullish", "low": origin["low"], "high": origin["high"],
                    "time": origin["time"], "index": origin["index"], "break_index": i,
                    "status": "fresh", "strength": min(99, round(50 + body / atr * 12)),
                    "basis": "last bearish candle before confirmed bullish structure break with ATR displacement",
                })

        if low_pivot and row["close"] < low_pivot["price"]:
            kind = "CHoCH" if trend == "bullish" else "BOS"
            breaks.append({"type": kind, "side": "bearish", "level": low_pivot["price"], "time": row["time"], "index": i, "pivot_index": low_pivot["index"], "displacement": bearish_displacement})
            broken_lows.add(low_pivot["index"])
            trend = "bearish"
            origin = next((rows[j] for j in range(i - 1, max(-1, i - 6), -1) if rows[j]["close"] > rows[j]["open"]), None)
            if origin and bearish_displacement:
                order_blocks.append({
                    "side": "bearish", "low": origin["low"], "high": origin["high"],
                    "time": origin["time"], "index": origin["index"], "break_index": i,
                    "status": "fresh", "strength": min(99, round(50 + body / atr * 12)),
                    "basis": "last bullish candle before confirmed bearish structure break with ATR displacement",
                })

        first, third = rows[i - 2], row
        if third["low"] > first["high"]:
            gaps.append({"side": "bullish", "low": first["high"], "high": third["low"], "time": third["time"], "index": i, "status": "open"})
        elif third["high"] < first["low"]:
            gaps.append({"side": "bearish", "low": third["high"], "high": first["low"], "time": third["time"], "index": i, "status": "open"})

        if high_pivot and row["high"] > high_pivot["price"] and row["close"] < high_pivot["price"]:
            sweeps.append({"side": "buy-side liquidity swept", "level": high_pivot["price"], "time": row["time"], "index": i})
        if low_pivot and row["low"] < low_pivot["price"] and row["close"] > low_pivot["price"]:
            sweeps.append({"side": "sell-side liquidity swept", "level": low_pivot["price"], "time": row["time"], "index": i})

    for zone in order_blocks:
        later = rows[zone["break_index"] + 1:]
        touched = False
        invalidated = False
        for candle in later:
            overlaps = candle["low"] <= zone["high"] and candle["high"] >= zone["low"]
            broken = candle["close"] < zone["low"] if zone["side"] == "bullish" else candle["close"] > zone["high"]
            touched = touched or overlaps
            if broken:
                invalidated = True
                break
        zone["status"] = "invalidated" if invalidated else "mitigated" if touched else "fresh"

    for gap in gaps:
        later = rows[gap["index"] + 1:]
        if gap["side"] == "bullish":
            gap["status"] = "filled" if any(c["low"] <= gap["low"] for c in later) else "mitigated" if any(c["low"] <= gap["high"] for c in later) else "open"
        else:
            gap["status"] = "filled" if any(c["high"] >= gap["high"] for c in later) else "mitigated" if any(c["high"] >= gap["low"] for c in later) else "open"

    levels = []
    for side, pivots in (("buy-side", swing_highs), ("sell-side", swing_lows)):
        recent = pivots[-12:]
        for pivot in recent:
            levels.append({"side": side, "price": pivot["price"], "time": pivot["time"], "index": pivot["index"], "confirmed_at": pivot["confirmed_at"]})

    indicators = calculate_indicators(rows)
    latest = rows[-1]
    equal_tolerance = max(atrs[-1] * 0.15, latest["close"] * 0.0005)
    liquidity_pools = (
        _equal_liquidity_pools(swing_highs, rows, "buy-side", equal_tolerance)
        + _equal_liquidity_pools(swing_lows, rows, "sell-side", equal_tolerance)
    )
    liquidity_pools.sort(key=lambda item: item["latest_time"])
    dealing_range = _dealing_range(rows, swing_highs, swing_lows)
    session_liquidity = _session_liquidity(rows)
    recent_closes = [r["close"] for r in rows[-min(20, len(rows)):]]
    trend_move = recent_closes[-1] - recent_closes[0]
    efficiency_path = sum(abs(b - a) for a, b in zip(recent_closes, recent_closes[1:]))
    efficiency = abs(trend_move) / efficiency_path if efficiency_path else 0
    baseline_volume = median([r["volume"] for r in rows[-21:-1]]) if len(rows) > 1 else 0
    relative_volume = latest["volume"] / baseline_volume if baseline_volume > 0 else None
    bias = "bullish" if trend_move > 0 and trend == "bullish" else "bearish" if trend_move < 0 and trend == "bearish" else "neutral"
    resistance_candidates = [pivot["price"] for pivot in swing_highs if pivot["price"] > latest["close"]]
    support_candidates = [pivot["price"] for pivot in swing_lows if pivot["price"] < latest["close"]]
    nearest_resistance = min(resistance_candidates) if resistance_candidates else None
    nearest_support = max(support_candidates) if support_candidates else None
    score_parts = {
        "structure": 35 if trend in ("bullish", "bearish") and bias == trend else 0,
        "momentum": round(min(25, efficiency * 25)),
        "volume": round(min(20, max(0, (relative_volume or 0) - 1) * 10)),
        "indicator_alignment": 20 if ((bias == "bullish" and indicators["ema_9"] > indicators["ema_21"] and indicators["rsi_14"] > 50) or (bias == "bearish" and indicators["ema_9"] < indicators["ema_21"] and indicators["rsi_14"] < 50)) else 0,
    }
    score = min(100, sum(score_parts.values()))
    support_zones = _cluster_price_zones(swing_lows, "support", latest["close"], atrs[-1])
    resistance_zones = _cluster_price_zones(swing_highs, "resistance", latest["close"], atrs[-1])
    early_warning = _early_warning(rows, trend, bias, support_zones, resistance_zones, atrs[-1], tr)
    summary = {
        "trend": trend, "bias": bias, "setup_score": score,
        "last_candle_time": latest.get("time"),
        "score_components": score_parts, "relative_volume": round(relative_volume, 2) if relative_volume is not None else None,
        "atr": round(atrs[-1], 4), "last_price": latest["close"],
        "support": nearest_support, "resistance": nearest_resistance,
        "nearest_support_zone": support_zones[0] if support_zones else None,
        "nearest_resistance_zone": resistance_zones[0] if resistance_zones else None,
        "early_warning": early_warning["event"],
        "valid_candles": len(rows), "rejected_candles": rejected,
    }
    return {
        "support_zones": support_zones,
        "resistance_zones": resistance_zones,
        "early_warning": early_warning,
        "order_blocks": order_blocks[-30:], "structure_breaks": breaks[-40:],
        "fair_value_gaps": gaps[-40:], "liquidity_sweeps": sweeps[-40:],
        "liquidity_levels": levels, "liquidity_pools": liquidity_pools,
        "dealing_range": dealing_range, "session_liquidity": session_liquidity,
        "indicators": indicators, "summary": summary,
        "method": "confirmed swing pivots + ATR displacement + mitigation/invalidation tracking + volume/EMA/RSI alignment",
        "disclaimer": "Setup score is a rule-based confluence score, not a probability of profit. OHLCV data cannot identify institutional order ownership. Validate with live market conditions and independent testing.",
    }


def rolling_walk_forward_backtest_order_blocks(
    candles, initial_train_fraction=0.5, folds=3, reward_risk=2.0,
    max_hold=30, spread_bps=0.0, slippage_bps=0.0,
    fee_per_unit_round_trip=0.0, risk_budget=None, point_value=1.0,
    quantity_step=1,
):
    """Expanding-window validation with non-overlapping, strictly chronological test folds."""
    rows, rejected = normalize_candles(candles)
    if len(rows) < 100:
        return {
            "folds": [], "aggregate": None, "initial_train_candles": None,
            "rejected_candles": rejected,
            "limitations": "At least 100 valid candles are required for repeated rolling validation.",
        }
    fraction = float(initial_train_fraction)
    if not isfinite(fraction) or not 0.4 <= fraction <= 0.8:
        raise ValueError("Initial training fraction must be between 0.40 and 0.80.")
    if isinstance(folds, bool) or int(folds) != float(folds) or not 2 <= int(folds) <= 5:
        raise ValueError("Folds must be a whole number between 2 and 5.")
    fold_count = int(folds)
    initial_train = int(len(rows) * fraction)
    remaining = len(rows) - initial_train
    if initial_train < 60 or remaining < fold_count * 10:
        raise ValueError("The data must leave at least 60 training candles and 10 candles per test fold.")

    options = {
        "reward_risk": reward_risk, "max_hold": max_hold,
        "spread_bps": spread_bps, "slippage_bps": slippage_bps,
        "fee_per_unit_round_trip": fee_per_unit_round_trip,
        "risk_budget": risk_budget, "point_value": point_value,
        "quantity_step": quantity_step,
    }
    results, all_closed = [], []
    for fold_index in range(fold_count):
        start = initial_train + (remaining * fold_index // fold_count)
        end = initial_train + (remaining * (fold_index + 1) // fold_count)
        if end - start < 10:
            continue
        result = backtest_order_block_retests(
            rows, signal_start_index=start, signal_end_index=end,
            evaluation_end_index=end, **options
        )
        closed = [trade for trade in result.get("trades", []) if trade.get("outcome") in ("win", "loss")]
        all_closed.extend(closed)
        results.append({
            "fold": fold_index + 1,
            "train_start_time": rows[0]["time"],
            "train_end_time": rows[start - 1]["time"],
            "test_start_time": rows[start]["time"],
            "test_end_time": rows[end - 1]["time"],
            "train_candles": start,
            "test_candles": end - start,
            "result": result,
        })

    net_r = [float(trade["net_r_multiple"]) for trade in all_closed if trade.get("net_r_multiple") is not None]
    wins = sum(1 for value in net_r if value > 0)
    losses = sum(1 for value in net_r if value <= 0)
    positive = sum(value for value in net_r if value > 0)
    negative = abs(sum(value for value in net_r if value < 0))
    running = peak = drawdown = 0.0
    for value in net_r:
        running += value
        peak = max(peak, running)
        drawdown = max(drawdown, peak - running)
    aggregate = {
        "trades": len(net_r), "wins": wins, "losses": losses,
        "win_rate": round(wins / len(net_r) * 100, 2) if net_r else None,
        "net_expectancy_r": round(sum(net_r) / len(net_r), 4) if net_r else None,
        "profit_factor": round(positive / negative, 4) if negative else (None if not positive else "infinite"),
        "max_drawdown_r": round(drawdown, 4),
        "metric_basis": "Closed trades concatenated in chronological fold order; R values are net of configured cost assumptions.",
    }
    return {
        "folds": results, "aggregate": aggregate,
        "initial_train_candles": initial_train,
        "test_candles": remaining, "fold_count": len(results),
        "method": "Expanding-window validation. Each test fold is chronological and non-overlapping; only candles available at a signal timestamp are used to form that signal. Entries and exits are constrained to the same test fold.",
        "limitations": "Research-only OHLCV simulation. This is not a parameter re-optimization loop and does not model actual fills, queue position, partial fills, market impact, corporate actions or survivorship bias. Results depend on provider history and configured costs.",
    }


def backtest_order_block_retests(
    candles, reward_risk=2.0, max_hold=30, spread_bps=0.0,
    slippage_bps=0.0, fee_per_unit_round_trip=0.0, risk_budget=None,
    point_value=1.0, quantity_step=1, signal_start_index=25, signal_end_index=None,
    evaluation_end_index=None,
):
    """Candle-only OB retest research with explicit user-entered costs and sizing."""
    rows, rejected = normalize_candles(candles)
    if len(rows) < 40:
        return {
            "trades": [],
            "summary": {
                "trades": 0, "wins": 0, "losses": 0, "open": 0,
                "win_rate": None, "expectancy_r": None,
                "gross_expectancy_r": None, "net_expectancy_r": None,
            },
            "rejected_candles": rejected,
            "limitations": "At least 40 valid candles are required.",
        }

    rr = min(max(float(reward_risk), 0.5), 5.0)
    hold = min(max(int(max_hold), 1), 100)
    spread_bps = float(spread_bps)
    slippage_bps = float(slippage_bps)
    fee_per_unit_round_trip = float(fee_per_unit_round_trip)
    point_value = float(point_value)
    if not all(isfinite(value) for value in (spread_bps, slippage_bps, fee_per_unit_round_trip, point_value)):
        raise ValueError("Backtest cost and point-value assumptions must be finite numbers.")
    if not 0 <= spread_bps <= 500 or not 0 <= slippage_bps <= 500:
        raise ValueError("Spread and slippage must each be between 0 and 500 basis points.")
    if fee_per_unit_round_trip < 0 or point_value <= 0:
        raise ValueError("Fee per unit cannot be negative and point value must be positive.")
    if isinstance(quantity_step, bool):
        raise ValueError("Quantity step must be a positive whole number.")
    step = int(quantity_step)
    if step != float(quantity_step) or step <= 0 or step > 10000000:
        raise ValueError("Quantity step must be a positive whole number no greater than 10,000,000.")

    budget = None
    if risk_budget not in (None, ""):
        budget = float(risk_budget)
        if not isfinite(budget) or budget <= 0:
            raise ValueError("Risk budget must be a finite positive currency amount.")

    trades, seen = [], set()
    first_signal = max(25, int(signal_start_index))
    evaluation_end = min(len(rows), int(evaluation_end_index)) if evaluation_end_index is not None else len(rows)
    last_signal = min(evaluation_end, int(signal_end_index)) if signal_end_index is not None else max(first_signal, evaluation_end - 2)
    for end in range(first_signal, last_signal):
        analysis = analyze_market_structure(rows[:end + 1])
        for zone in analysis["order_blocks"]:
            key = (zone["side"], zone["break_index"], zone["index"])
            if key in seen:
                continue
            seen.add(key)
            # A zone is actionable only while it is still fresh at the signal candle.
            # The first retest must occur strictly after this point-in-time observation.
            if zone.get("status", "fresh") != "fresh":
                continue
            signal_index = end
            side = zone["side"]
            entry = (zone["low"] + zone["high"]) / 2
            stop = zone["low"] if side == "bullish" else zone["high"]
            risk = abs(entry - stop)
            if risk <= 0:
                continue
            target = entry + risk * rr if side == "bullish" else entry - risk * rr
            outcome, exit_price, exit_index = "open", None, None
            start_index = max(signal_index + 1, zone["break_index"] + 1)
            entry_index = None
            for index in range(start_index, min(evaluation_end, start_index + hold)):
                candle = rows[index]
                if candle["low"] <= zone["high"] and candle["high"] >= zone["low"]:
                    entry_index = index
                    break
            if entry_index is None:
                continue
            for index in range(entry_index, min(evaluation_end, entry_index + hold)):
                bar = rows[index]
                stop_hit = bar["low"] <= stop if side == "bullish" else bar["high"] >= stop
                target_hit = bar["high"] >= target if side == "bullish" else bar["low"] <= target
                if stop_hit:
                    outcome, exit_price, exit_index = "loss", stop, index
                    break
                if target_hit:
                    outcome, exit_price, exit_index = "win", target, index
                    break

            if outcome == "win":
                gross_move, gross_r = risk * rr, rr
            elif outcome == "loss":
                gross_move, gross_r = -risk, -1.0
            else:
                gross_move, gross_r = None, None

            if budget is None:
                quantity_units = 1
                size_status = "ONE_UNIT_RESEARCH_BASELINE"
            else:
                raw_units = budget / (risk * point_value)
                quantity_units = int(raw_units // step) * step
                size_status = "SIZED_FROM_RISK_BUDGET" if quantity_units > 0 else "RISK_BUDGET_BELOW_MINIMUM_STEP"

            spread_cost_points = entry * spread_bps / 10000
            slippage_cost_points = entry * 2 * slippage_bps / 10000
            cost_per_unit = (spread_cost_points + slippage_cost_points) * point_value + fee_per_unit_round_trip
            net_r = gross_r - cost_per_unit / (risk * point_value) if gross_r is not None else None
            gross_pnl = gross_move * point_value * quantity_units if gross_move is not None else None
            total_cost = cost_per_unit * quantity_units if outcome in ("win", "loss") else None
            net_pnl = gross_pnl - total_cost if gross_pnl is not None and total_cost is not None else None

            trades.append({
                "side": side, "entry": round(entry, 4), "stop": round(stop, 4),
                "target": round(target, 4),
                "exit_price": round(exit_price, 4) if exit_price is not None else None,
                "outcome": outcome, "r_multiple": gross_r,
                "gross_r_multiple": round(gross_r, 4) if gross_r is not None else None,
                "net_r_multiple": round(net_r, 4) if net_r is not None else None,
                "signal_index": signal_index,
                "signal_time": rows[signal_index]["time"],
                "entry_index": entry_index, "exit_index": exit_index,
                "quantity_units": quantity_units, "position_size_status": size_status,
                "gross_pnl": round(gross_pnl, 2) if gross_pnl is not None else None,
                "estimated_costs": round(total_cost, 2) if total_cost is not None else None,
                "net_pnl": round(net_pnl, 2) if net_pnl is not None else None,
            })

    closed = [trade for trade in trades if trade["outcome"] in ("win", "loss")]
    wins = sum(1 for trade in closed if trade["outcome"] == "win")
    losses = len(closed) - wins
    gross_expectancy = sum(trade["gross_r_multiple"] for trade in closed) / len(closed) if closed else None
    net_expectancy = sum(trade["net_r_multiple"] for trade in closed) / len(closed) if closed else None
    net_positive = sum(1 for trade in closed if (trade["net_pnl"] or 0) > 0)
    net_r_values = [trade["net_r_multiple"] for trade in closed]
    gross_winners = [trade["net_r_multiple"] for trade in closed if trade["net_r_multiple"] > 0]
    gross_losers = [trade["net_r_multiple"] for trade in closed if trade["net_r_multiple"] < 0]
    profit_factor = sum(gross_winners) / abs(sum(gross_losers)) if gross_losers else (float("inf") if gross_winners else None)
    running_r = peak_r = max_drawdown_r = 0.0
    for value in net_r_values:
        running_r += value
        peak_r = max(peak_r, running_r)
        max_drawdown_r = max(max_drawdown_r, peak_r - running_r)
    return {
        "trades": trades[-200:],
        "summary": {
            "trades": len(closed), "wins": wins, "losses": losses,
            "open": sum(1 for trade in trades if trade["outcome"] == "open"),
            "win_rate": round(wins / len(closed) * 100, 2) if closed else None,
            "gross_expectancy_r": round(gross_expectancy, 3) if gross_expectancy is not None else None,
            "net_expectancy_r": round(net_expectancy, 3) if net_expectancy is not None else None,
            "expectancy_r": round(net_expectancy, 3) if net_expectancy is not None else None,
            "net_positive_trades": net_positive,
            "net_win_rate": round(net_positive / len(closed) * 100, 2) if closed else None,
            "profit_factor": round(profit_factor, 3) if profit_factor is not None and isfinite(profit_factor) else ("infinite" if profit_factor == float("inf") else None),
            "max_drawdown_r": round(max_drawdown_r, 3) if closed else None,
            "total_gross_pnl": round(sum(trade["gross_pnl"] or 0 for trade in closed), 2),
            "total_estimated_costs": round(sum(trade["estimated_costs"] or 0 for trade in closed), 2),
            "total_net_pnl": round(sum(trade["net_pnl"] or 0 for trade in closed), 2),
        },
        "settings": {
            "reward_risk": rr, "max_hold_bars": hold,
            "entry": "order-block midpoint on first retest", "same_bar_tie": "stop-first",
            "spread_bps_round_trip": spread_bps, "slippage_bps_per_side": slippage_bps,
            "fee_per_unit_round_trip": fee_per_unit_round_trip, "risk_budget": budget,
            "point_value": point_value, "quantity_step": step,
            "position_size": "one unit without a risk budget; otherwise floored to the configured quantity step",
        },
        "rejected_candles": rejected,
        "limitations": (
            "Research-only candle simulation. Spread, slippage and fees are user-entered cost assumptions applied per unit; "
            "the engine does not observe historical bid/ask, queue position or actual fills. Entry remains the order-block midpoint, "
            "stop-first handling is used for same-bar stop/target ties, and liquidity, partial fills, corporate actions and survivorship bias are excluded."
        ),
    }



def walk_forward_backtest_order_blocks(
    candles, train_fraction=0.7, reward_risk=2.0, max_hold=30,
    spread_bps=0.0, slippage_bps=0.0, fee_per_unit_round_trip=0.0,
    risk_budget=None, point_value=1.0, quantity_step=1,
):
    """Chronological holdout evaluation; test signals use only history available at each signal."""
    rows, rejected = normalize_candles(candles)
    if len(rows) < 80:
        return {
            "train": None, "test": None, "split_index": None,
            "rejected_candles": rejected,
            "limitations": "At least 80 valid candles are required for a chronological train/test evaluation.",
        }
    fraction = float(train_fraction)
    if not isfinite(fraction) or not 0.5 <= fraction <= 0.85:
        raise ValueError("Train fraction must be between 0.50 and 0.85.")
    split_index = int(len(rows) * fraction)
    if split_index < 40 or len(rows) - split_index < 20:
        raise ValueError("The chronological split must leave at least 40 training and 20 test candles.")

    options = {
        "reward_risk": reward_risk, "max_hold": max_hold,
        "spread_bps": spread_bps, "slippage_bps": slippage_bps,
        "fee_per_unit_round_trip": fee_per_unit_round_trip,
        "risk_budget": risk_budget, "point_value": point_value,
        "quantity_step": quantity_step,
    }
    train = backtest_order_block_retests(rows[:split_index], **options)
    test = backtest_order_block_retests(
        rows, signal_start_index=split_index, **options
    )
    return {
        "train": train,
        "test": test,
        "split_index": split_index,
        "split_time": rows[split_index]["time"],
        "train_candles": split_index,
        "test_candles": len(rows) - split_index,
        "method": "Single chronological holdout. Test signals are generated only from data available at each signal candle; the training segment is not shuffled.",
        "limitations": "Research-only OHLCV simulation. The test segment reuses earlier candles solely as indicator/structure warm-up; no test-period candle is used to generate a signal before its timestamp. This is a single holdout, not repeated rolling walk-forward validation.",
    }
