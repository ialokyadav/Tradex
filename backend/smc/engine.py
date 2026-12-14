"""Provider-agnostic SMC and technical-analysis engine.

All outputs are price-action candidates calculated from supplied OHLCV candles.
They are not evidence of institutional ownership or guaranteed trading signals.
"""
from math import isfinite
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
    closes = [row["close"] for row in rows]
    highs = [row["high"] for row in rows]
    lows = [row["low"] for row in rows]
    volumes = [row["volume"] for row in rows]
    if not rows:
        return {}
    tr = _true_ranges(rows)
    atr_period = min(14, len(tr))
    atr = sum(tr[-atr_period:]) / atr_period
    ema9, ema21, ema50 = _ema(closes, 9), _ema(closes, 21), _ema(closes, 50)
    gains, losses = [], []
    for before, after in zip(closes, closes[1:]):
        delta = after - before
        gains.append(max(delta, 0))
        losses.append(max(-delta, 0))
    window = min(14, len(gains))
    avg_gain = sum(gains[-window:]) / window if window else 0
    avg_loss = sum(losses[-window:]) / window if window else 0
    rsi = 100.0 if avg_loss == 0 and avg_gain else 50.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)
    macd_line = _ema(closes, 12)[-1] - _ema(closes, 26)[-1]
    macd_series = [a - b for a, b in zip(_ema(closes, 12), _ema(closes, 26))]
    macd_signal = _ema(macd_series, 9)[-1]
    total_volume = sum(volumes)
    vwap = sum(row["close"] * row["volume"] for row in rows) / total_volume if total_volume else None
    return {
        "last_price": closes[-1],
        "atr": round(atr, 4),
        "ema_9": round(ema9[-1], 4),
        "ema_21": round(ema21[-1], 4),
        "ema_50": round(ema50[-1], 4),
        "rsi_14": round(rsi, 2),
        "macd": round(macd_line, 5),
        "macd_signal": round(macd_signal, 5),
        "macd_histogram": round(macd_line - macd_signal, 5),
        "vwap": round(vwap, 4) if vwap is not None else None,
        "volume": volumes[-1],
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


def analyze_market_structure(candles, swing_window=3, impulse_atr_multiple=1.2):
    rows, rejected = normalize_candles(candles)
    empty = {
        "order_blocks": [], "structure_breaks": [], "fair_value_gaps": [],
        "liquidity_sweeps": [], "liquidity_levels": [], "indicators": {},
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
    summary = {
        "trend": trend, "bias": bias, "setup_score": score,
        "score_components": score_parts, "relative_volume": round(relative_volume, 2) if relative_volume is not None else None,
        "atr": round(atrs[-1], 4), "last_price": latest["close"],
        "support": nearest_support, "resistance": nearest_resistance,
        "valid_candles": len(rows), "rejected_candles": rejected,
    }
    return {
        "order_blocks": order_blocks[-30:], "structure_breaks": breaks[-40:],
        "fair_value_gaps": gaps[-40:], "liquidity_sweeps": sweeps[-40:],
        "liquidity_levels": levels, "indicators": indicators, "summary": summary,
        "method": "confirmed swing pivots + ATR displacement + mitigation/invalidation tracking + volume/EMA/RSI alignment",
        "disclaimer": "Setup score is a rule-based confluence score, not a probability of profit. OHLCV data cannot identify institutional order ownership. Validate with live market conditions and independent testing.",
    }


def backtest_order_block_retests(candles, reward_risk=2.0, max_hold=30):
    """Simple, conservative candle-only retest study; stop wins ties within one bar."""
    rows, rejected = normalize_candles(candles)
    if len(rows) < 40:
        return {"trades": [], "summary": {"trades": 0, "wins": 0, "losses": 0, "open": 0, "win_rate": None, "expectancy_r": None}, "rejected_candles": rejected, "limitations": "At least 40 valid candles are required."}
    rr = min(max(float(reward_risk), 0.5), 5.0)
    hold = min(max(int(max_hold), 1), 100)
    trades, seen = [], set()
    for end in range(25, len(rows) - 2):
        analysis = analyze_market_structure(rows[:end + 1])
        for zone in analysis["order_blocks"]:
            key = (zone["side"], zone["break_index"], zone["index"])
            if key in seen:
                continue
            seen.add(key)
            side = zone["side"]
            entry = (zone["low"] + zone["high"]) / 2
            stop = zone["low"] if side == "bullish" else zone["high"]
            risk = abs(entry - stop)
            if risk <= 0:
                continue
            target = entry + risk * rr if side == "bullish" else entry - risk * rr
            outcome, exit_price, exit_index = "open", None, None
            start = zone["break_index"] + 1
            entry_index = None
            for i in range(start, min(len(rows), start + hold)):
                candle = rows[i]
                touched = candle["low"] <= zone["high"] and candle["high"] >= zone["low"]
                if touched:
                    entry_index = i
                    break
            if entry_index is None:
                continue
            for j in range(entry_index, min(len(rows), entry_index + hold)):
                bar = rows[j]
                stop_hit = bar["low"] <= stop if side == "bullish" else bar["high"] >= stop
                target_hit = bar["high"] >= target if side == "bullish" else bar["low"] <= target
                if stop_hit:
                    outcome, exit_price, exit_index = "loss", stop, j
                    break
                if target_hit:
                    outcome, exit_price, exit_index = "win", target, j
                    break
            if exit_index is None:
                outcome = "open"
            trades.append({"side": side, "entry": round(entry, 4), "stop": round(stop, 4), "target": round(target, 4), "outcome": outcome, "r_multiple": -1.0 if outcome == "loss" else rr if outcome == "win" else None, "entry_index": entry_index, "exit_index": exit_index})
    closed = [trade for trade in trades if trade["outcome"] in ("win", "loss")]
    wins = sum(1 for trade in closed if trade["outcome"] == "win")
    losses = len(closed) - wins
    expectancy = sum(trade["r_multiple"] for trade in closed) / len(closed) if closed else None
    return {
        "trades": trades[-200:],
        "summary": {"trades": len(closed), "wins": wins, "losses": losses, "open": sum(1 for t in trades if t["outcome"] == "open"), "win_rate": round(wins / len(closed) * 100, 2) if closed else None, "expectancy_r": round(expectancy, 3) if expectancy is not None else None},
        "settings": {"reward_risk": rr, "max_hold_bars": hold, "entry": "order-block midpoint on first retest", "same_bar_tie": "stop-first"},
        "rejected_candles": rejected,
        "limitations": "Research-only candle simulation. Excludes brokerage, taxes, slippage, spreads, liquidity, partial fills and survivorship bias. It is not a forecast or proof of future profitability.",
    }
