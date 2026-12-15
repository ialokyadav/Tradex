"""Extended market internals derived from provider-returned daily OHLCV candles."""
from math import isfinite


def _valid_daily_rows(candles):
    rows = []
    for candle in candles or []:
        try:
            row = {
                "time": candle.get("time"),
                "high": float(candle["high"]),
                "low": float(candle["low"]),
                "close": float(candle["close"]),
                "volume": float(candle.get("volume") or 0),
            }
            if not all(isfinite(row[key]) for key in ("high", "low", "close", "volume")):
                continue
            if row["low"] <= 0 or row["high"] < row["low"] or row["close"] <= 0 or row["volume"] < 0:
                continue
            rows.append(row)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    return rows


def _return_over_20_sessions(rows):
    if len(rows) < 21:
        return None
    start = rows[-21]["close"]
    return (rows[-1]["close"] / start - 1.0) * 100 if start > 0 else None


def summarize_market_internals(candles_by_symbol, benchmark_candles):
    """Summarize only symbols with at least 21 usable daily observations.

    Breakouts compare the latest close with the previous 20 sessions, excluding
    the latest candle. Volume compares the latest daily bar with the preceding
    20-bar average. The latest bar may still be forming during the session.
    """
    benchmark_rows = _valid_daily_rows(benchmark_candles)
    benchmark_return = _return_over_20_sessions(benchmark_rows)
    results = []
    errors = []

    for symbol, candles in candles_by_symbol.items():
        rows = _valid_daily_rows(candles)
        if len(rows) < 21:
            errors.append({
                "symbol": symbol,
                "detail": f"Need at least 21 valid daily candles; received {len(rows)}.",
            })
            continue

        latest = rows[-1]
        previous = rows[-21:-1]
        prior_high = max(row["high"] for row in previous)
        prior_low = min(row["low"] for row in previous)
        average_volume = sum(row["volume"] for row in previous) / len(previous)
        volume_ratio = latest["volume"] / average_volume if average_volume > 0 else None
        return_20d = _return_over_20_sessions(rows)
        relative_strength = (
            return_20d - benchmark_return
            if return_20d is not None and benchmark_return is not None
            else None
        )
        previous_close = rows[-2]["close"]
        results.append({
            "symbol": symbol,
            "as_of": latest["time"],
            "last_close": round(latest["close"], 4),
            "change_20_session_percent": round(return_20d, 3) if return_20d is not None else None,
            "relative_strength_vs_nifty_percent": round(relative_strength, 3) if relative_strength is not None else None,
            "new_20_session_high": latest["close"] > prior_high,
            "new_20_session_low": latest["close"] < prior_low,
            "volume_vs_previous_20_session_average": round(volume_ratio, 3) if volume_ratio is not None else None,
            "volume_surge_1_5x": bool(volume_ratio is not None and volume_ratio >= 1.5),
            "advancing_latest_bar": latest["close"] > previous_close,
            "latest_volume": latest["volume"],
            "previous_20_session_average_volume": round(average_volume, 2),
        })

    results.sort(
        key=lambda row: row["relative_strength_vs_nifty_percent"]
        if row["relative_strength_vs_nifty_percent"] is not None else float("-inf"),
        reverse=True,
    )
    relative_rows = [row for row in results if row["relative_strength_vs_nifty_percent"] is not None]
    advancing_volume = sum(row["latest_volume"] for row in results if row["advancing_latest_bar"])
    declining_volume = sum(row["latest_volume"] for row in results if not row["advancing_latest_bar"])
    total_volume = advancing_volume + declining_volume
    return {
        "benchmark": "NIFTY 50",
        "benchmark_change_20_session_percent": round(benchmark_return, 3) if benchmark_return is not None else None,
        "eligible_symbols": len(results),
        "new_20_session_highs": sum(1 for row in results if row["new_20_session_high"]),
        "new_20_session_lows": sum(1 for row in results if row["new_20_session_low"]),
        "volume_surge_1_5x_count": sum(1 for row in results if row["volume_surge_1_5x"]),
        "advancing_volume": round(advancing_volume, 2),
        "declining_volume": round(declining_volume, 2),
        "up_volume_share_percent": round(advancing_volume / total_volume * 100, 2) if total_volume else None,
        "relative_strength_leaders": relative_rows[:5],
        "relative_strength_laggards": list(reversed(relative_rows[-5:])),
        "results": results,
        "errors": errors,
        "method": "20-session close return and relative strength versus NIFTY 50; new highs/lows compare the latest close with the prior 20 daily highs/lows; volume compares the latest daily bar with the prior 20-bar average.",
        "caveat": "Coverage is limited to the requested/tracked symbols with at least 21 valid provider-returned daily candles. The latest daily candle may be incomplete during market hours. These are descriptive breadth statistics, not exchange-wide official breadth or trading signals.",
    }
