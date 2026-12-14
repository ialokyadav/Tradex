"""Price-action market structure heuristics for TradeX.

Zones are candidates inferred from OHLC candles. They do not identify the
beneficial owner of an order or prove institutional participation.
"""

from statistics import median


def _valid_candles(candles):
    rows = []
    for index, candle in enumerate(candles or []):
        try:
            row = {
                "time": candle.get("time", index),
                "open": float(candle["open"]),
                "high": float(candle["high"]),
                "low": float(candle["low"]),
                "close": float(candle["close"]),
                "volume": float(candle.get("volume") or 0),
                "index": index,
            }
        except (KeyError, TypeError, ValueError):
            continue
        if row["high"] < max(row["open"], row["close"], row["low"]):
            continue
        if row["low"] > min(row["open"], row["close"], row["high"]):
            continue
        rows.append(row)
    return rows


def analyze_market_structure(candles, swing_window=3, impulse_atr_multiple=1.2):
    """Return order-block, BOS/CHoCH, FVG and liquidity-sweep candidates."""
    rows = _valid_candles(candles)
    if len(rows) < max(8, swing_window * 2 + 3):
        return {
            "order_blocks": [],
            "structure_breaks": [],
            "fair_value_gaps": [],
            "liquidity_sweeps": [],
            "summary": {"trend": "unknown"},
            "method": "insufficient candle history",
            "disclaimer": "Price-action heuristics; they do not identify institutional orders.",
        }

    ranges = [max(row["high"] - row["low"], 1e-9) for row in rows]
    atr = median(ranges[-min(len(ranges), 14):])
    order_blocks, structure_breaks, gaps, sweeps = [], [], [], []
    swing_highs, swing_lows = [], []
    last_broken_high = last_broken_low = None
    trend = "range"

    for i in range(swing_window, len(rows) - swing_window):
        row = rows[i]
        local = rows[i - swing_window:i + swing_window + 1]
        if row["high"] == max(item["high"] for item in local):
            swing_highs.append({"price": row["high"], "index": i, "time": row["time"]})
        if row["low"] == min(item["low"] for item in local):
            swing_lows.append({"price": row["low"], "index": i, "time": row["time"]})

    for i in range(2, len(rows)):
        row = rows[i]
        body = abs(row["close"] - row["open"])
        displacement_up = row["close"] > row["open"] and body >= atr * impulse_atr_multiple
        displacement_down = row["close"] < row["open"] and body >= atr * impulse_atr_multiple

        prior_highs = [item for item in swing_highs if item["index"] < i]
        prior_lows = [item for item in swing_lows if item["index"] < i]
        nearest_high = prior_highs[-1] if prior_highs else None
        nearest_low = prior_lows[-1] if prior_lows else None

        if nearest_high and row["close"] > nearest_high["price"] and last_broken_high != nearest_high["index"]:
            kind = "CHoCH" if trend == "bearish" else "BOS"
            structure_breaks.append({
                "type": kind, "side": "bullish", "level": nearest_high["price"],
                "time": row["time"], "index": i,
            })
            trend = "bullish"
            last_broken_high = nearest_high["index"]
            origin = next(
                (rows[j] for j in range(i - 1, max(-1, i - 6), -1)
                 if rows[j]["close"] < rows[j]["open"]),
                None,
            )
            if origin and displacement_up:
                order_blocks.append({
                    "side": "bullish", "low": origin["low"], "high": origin["open"],
                    "time": origin["time"], "index": origin["index"],
                    "status": "candidate",
                    "strength": min(99, round(55 + body / atr * 10)),
                    "basis": "last bearish candle before bullish structure break",
                })

        if nearest_low and row["close"] < nearest_low["price"] and last_broken_low != nearest_low["index"]:
            kind = "CHoCH" if trend == "bullish" else "BOS"
            structure_breaks.append({
                "type": kind, "side": "bearish", "level": nearest_low["price"],
                "time": row["time"], "index": i,
            })
            trend = "bearish"
            last_broken_low = nearest_low["index"]
            origin = next(
                (rows[j] for j in range(i - 1, max(-1, i - 6), -1)
                 if rows[j]["close"] > rows[j]["open"]),
                None,
            )
            if origin and displacement_down:
                order_blocks.append({
                    "side": "bearish", "low": origin["open"], "high": origin["high"],
                    "time": origin["time"], "index": origin["index"],
                    "status": "candidate",
                    "strength": min(99, round(55 + body / atr * 10)),
                    "basis": "last bullish candle before bearish structure break",
                })

        first, third = rows[i - 2], row
        if third["low"] > first["high"]:
            gaps.append({
                "side": "bullish", "low": first["high"], "high": third["low"],
                "time": third["time"], "index": i,
            })
        elif third["high"] < first["low"]:
            gaps.append({
                "side": "bearish", "low": third["high"], "high": first["low"],
                "time": third["time"], "index": i,
            })

        if nearest_high and row["high"] > nearest_high["price"] and row["close"] < nearest_high["price"]:
            sweeps.append({
                "side": "buy-side liquidity swept", "level": nearest_high["price"],
                "time": row["time"], "index": i,
            })
        if nearest_low and row["low"] < nearest_low["price"] and row["close"] > nearest_low["price"]:
            sweeps.append({
                "side": "sell-side liquidity swept", "level": nearest_low["price"],
                "time": row["time"], "index": i,
            })

    for zone in order_blocks:
        later = rows[zone["index"] + 1:]
        touched = any(
            item["low"] <= zone["high"] and item["high"] >= zone["low"]
            for item in later
        )
        invalidated = any(
            item["close"] < zone["low"] if zone["side"] == "bullish"
            else item["close"] > zone["high"]
            for item in later
        )
        zone["status"] = "invalidated" if invalidated else "tested" if touched else "fresh"

    return {
        "order_blocks": order_blocks[-12:],
        "structure_breaks": structure_breaks[-20:],
        "fair_value_gaps": gaps[-20:],
        "liquidity_sweeps": sweeps[-20:],
        "summary": {"trend": trend, "atr_proxy": round(atr, 4)},
        "method": "swing break + displacement + opposite-candle heuristic",
        "disclaimer": "Candidate price-action zones only. OHLC candles cannot identify the owner of a trade or prove institutional participation.",
    }


def detect_order_blocks(candles):
    """Backward-compatible order-block list for the existing endpoint."""
    analysis = analyze_market_structure(candles)
    return sorted(
        analysis["order_blocks"],
        key=lambda zone: zone["strength"],
        reverse=True,
    )[:8]
