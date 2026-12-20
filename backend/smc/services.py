"""Adapter from the reusable SMC engine to TradeX's selected market-data provider."""
from concurrent.futures import ThreadPoolExecutor, as_completed

from django.core.cache import cache

from market.services import MarketDataError, get_provider
from .engine import analyze_market_structure, backtest_order_block_retests, walk_forward_backtest_order_blocks, rolling_walk_forward_backtest_order_blocks


ALLOWED_INTERVALS = {"1min", "5min", "15min", "30min", "1h", "4h", "1day"}


def _provider(provider_name=None):
    return get_provider(provider_name)


def analyze_symbol(symbol, provider_name=None, interval="15min", outputsize=240):
    interval = interval if interval in ALLOWED_INTERVALS else "15min"
    size = min(max(int(outputsize), 40), 500)
    provider = _provider(provider_name)
    cache_key = f"tradex_smc_analysis:{provider.name}:{symbol.upper()}:{interval}:{size}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    candles = provider.candles(symbol.upper(), interval, size)
    if not candles:
        raise MarketDataError(f"No {provider.name} candle history is available for {symbol.upper()} at {interval}.")
    result = analyze_market_structure(candles)
    payload = {
        "symbol": symbol.upper(), "provider": provider.name, "interval": interval,
        "candle_count": result["summary"]["valid_candles"],
        "candles": candles, **result,
    }
    cache.set(cache_key, payload, timeout=20)
    return payload


def backtest_symbol(
    symbol, provider_name=None, interval="15min", outputsize=300,
    reward_risk=2.0, max_hold=30, spread_bps=0.0, slippage_bps=0.0,
    fee_per_unit_round_trip=0.0, risk_budget=None, point_value=1.0,
    quantity_step=1,
):
    interval = interval if interval in ALLOWED_INTERVALS else "15min"
    size = min(max(int(outputsize), 40), 500)
    provider = _provider(provider_name)
    candles = provider.candles(symbol.upper(), interval, size)
    if not candles:
        raise MarketDataError(f"No {provider.name} candle history is available for {symbol.upper()}.")
    return {
        "symbol": symbol.upper(), "provider": provider.name, "interval": interval,
        **backtest_order_block_retests(
            candles,
            reward_risk=reward_risk,
            max_hold=max_hold,
            spread_bps=spread_bps,
            slippage_bps=slippage_bps,
            fee_per_unit_round_trip=fee_per_unit_round_trip,
            risk_budget=risk_budget,
            point_value=point_value,
            quantity_step=quantity_step,
        ),
    }


def walk_forward_backtest_symbol(
    symbol, provider_name=None, interval="15min", outputsize=300,
    train_fraction=0.7, reward_risk=2.0, max_hold=30, spread_bps=0.0,
    slippage_bps=0.0, fee_per_unit_round_trip=0.0, risk_budget=None,
    point_value=1.0, quantity_step=1,
):
    interval = interval if interval in ALLOWED_INTERVALS else "15min"
    size = min(max(int(outputsize), 80), 500)
    provider = _provider(provider_name)
    candles = provider.candles(symbol.upper(), interval, size)
    if not candles:
        raise MarketDataError(f"No {provider.name} candle history is available for {symbol.upper()}.")
    return {
        "symbol": symbol.upper(), "provider": provider.name, "interval": interval,
        **walk_forward_backtest_order_blocks(
            candles, train_fraction=train_fraction, reward_risk=reward_risk,
            max_hold=max_hold, spread_bps=spread_bps, slippage_bps=slippage_bps,
            fee_per_unit_round_trip=fee_per_unit_round_trip,
            risk_budget=risk_budget, point_value=point_value, quantity_step=quantity_step,
        ),
    }


def rolling_walk_forward_backtest_symbol(
    symbol, provider_name=None, interval="15min", outputsize=300,
    initial_train_fraction=0.5, folds=3, reward_risk=2.0, max_hold=30,
    spread_bps=0.0, slippage_bps=0.0, fee_per_unit_round_trip=0.0,
    risk_budget=None, point_value=1.0, quantity_step=1,
):
    interval = interval if interval in ALLOWED_INTERVALS else "15min"
    size = min(max(int(outputsize), 100), 500)
    provider = _provider(provider_name)
    candles = provider.candles(symbol.upper(), interval, size)
    if not candles:
        raise MarketDataError(f"No {provider.name} candle history is available for {symbol.upper()}.")
    return {
        "symbol": symbol.upper(), "provider": provider.name, "interval": interval,
        **rolling_walk_forward_backtest_order_blocks(
            candles, initial_train_fraction=initial_train_fraction, folds=folds,
            reward_risk=reward_risk, max_hold=max_hold, spread_bps=spread_bps,
            slippage_bps=slippage_bps,
            fee_per_unit_round_trip=fee_per_unit_round_trip,
            risk_budget=risk_budget, point_value=point_value, quantity_step=quantity_step,
        ),
    }


def scan_market(provider_name=None, interval="15min", symbols=None, limit=40, filters=None, weights=None):
    provider = _provider(provider_name)
    if interval not in ALLOWED_INTERVALS:
        interval = "15min"
    if symbols:
        universe = [item.strip().upper() for item in symbols.split(",") if item.strip()]
    else:
        overview = provider.overview()
        universe = [item.get("symbol", "").upper() for item in overview.get("stocks", []) if item.get("symbol")]
    universe = list(dict.fromkeys(universe))[:min(max(int(limit), 1), 250)]

    filters = filters or {}
    bias_filter = str(filters.get("bias", "any")).lower()
    if bias_filter not in {"any", "bullish", "bearish", "neutral"}:
        raise ValueError("bias must be any, bullish, bearish or neutral.")
    min_score = float(filters.get("min_score", 0))
    min_relative_volume = filters.get("min_relative_volume")
    min_relative_volume = float(min_relative_volume) if min_relative_volume not in (None, "") else None
    require_fresh_ob = bool(filters.get("require_fresh_ob", False))
    if not 0 <= min_score <= 100 or (min_relative_volume is not None and min_relative_volume < 0):
        raise ValueError("min_score must be 0-100 and min_relative_volume cannot be negative.")

    defaults = {"structure": 35, "momentum": 25, "volume": 20, "indicator_alignment": 20}
    weights = weights or defaults
    active_weights = {}
    for key, fallback in defaults.items():
        value = float(weights.get(key, fallback))
        if value < 0:
            raise ValueError("Scanner weights cannot be negative.")
        active_weights[key] = value
    total_weight = sum(active_weights.values())
    if total_weight <= 0:
        raise ValueError("At least one scanner score weight must be greater than zero.")

    component_max = {"structure": 35, "momentum": 25, "volume": 20, "indicator_alignment": 20}
    results, errors = [], []

    def scan_one(symbol):
        analysis = analyze_symbol(symbol, provider.name, interval, 180)
        summary = analysis["summary"]
        components = summary.get("score_components", {})
        weighted = sum(
            (float(components.get(key, 0)) / component_max[key]) * active_weights[key]
            for key in active_weights
        ) / total_weight * 100
        fresh_order_blocks = [
            zone for zone in analysis["order_blocks"]
            if zone.get("status") == "fresh"
        ]
        active_order_blocks = len(fresh_order_blocks)
        relative_volume = summary.get("relative_volume")
        item_bias = summary["bias"]
        item = {
            "symbol": symbol,
            "provider": provider.name,
            "interval": analysis["interval"],
            "bias": item_bias,
            "trend": summary["trend"],
            "score": round(weighted, 2),
            "default_score": summary["setup_score"],
            "last_price": summary["last_price"],
            "atr": summary.get("atr"),
            "last_candle_time": summary.get("last_candle_time"),
            "relative_volume": relative_volume,
            "active_order_blocks": active_order_blocks,
            "order_blocks": fresh_order_blocks[-5:],
            "latest_order_block": fresh_order_blocks[-1] if fresh_order_blocks else None,
            "latest_structure_event": analysis["structure_breaks"][-1] if analysis["structure_breaks"] else None,
        }
        return item

    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = {executor.submit(scan_one, symbol): symbol for symbol in universe}
        for future in as_completed(futures):
            symbol = futures[future]
            try:
                results.append(future.result())
            except (MarketDataError, ValueError, TypeError, KeyError) as exc:
                errors.append({"symbol": symbol, "detail": str(exc)})

    if bias_filter != "any":
        results = [item for item in results if item["bias"] == bias_filter]
    results = [item for item in results if item["score"] >= min_score]
    if min_relative_volume is not None:
        results = [
            item for item in results
            if item["relative_volume"] is not None and item["relative_volume"] >= min_relative_volume
        ]
    if require_fresh_ob:
        results = [item for item in results if item["active_order_blocks"] > 0]

    results.sort(key=lambda item: item["score"], reverse=True)
    return {
        "provider": provider.name,
        "interval": interval,
        "count": len(results),
        "results": results,
        "errors": errors,
        "filters": {
            "bias": bias_filter,
            "min_score": min_score,
            "min_relative_volume": min_relative_volume,
            "require_fresh_ob": require_fresh_ob,
        },
        "weights": active_weights,
        "universe_count": len(universe),
        "disclaimer": "Scanner ranks rule-based confluence only; custom weights change ranking, not the underlying evidence or probability of profit.",
    }


def _aggregate_timeframe_confluence(frames):
    """Combine timeframe direction with explicit horizon weights; this is not a probability."""
    horizon_weights = {
        "1min": 0.5, "5min": 1.0, "15min": 1.5, "30min": 2.0,
        "1h": 3.0, "4h": 4.0, "1day": 5.0,
    }
    totals = {"bullish": 0.0, "bearish": 0.0, "neutral": 0.0}
    used = []
    for frame in frames:
        bias = str(frame.get("bias", "unknown")).lower()
        if bias not in totals:
            continue
        weight = horizon_weights.get(frame.get("interval"), 1.0)
        score = max(0.0, min(100.0, float(frame.get("score", 0) or 0))) / 100.0
        # Weight directional influence by the frame's rule-based setup score.
        influence = weight * max(0.25, score)
        totals[bias] += influence
        used.append({"interval": frame.get("interval"), "bias": bias, "weight": weight, "influence": round(influence, 4)})

    directional = totals["bullish"] + totals["bearish"]
    total = directional + totals["neutral"]
    if directional <= 0:
        direction = "neutral"
        alignment = 0.0
        net = 0.0
    else:
        direction = "bullish" if totals["bullish"] > totals["bearish"] else "bearish" if totals["bearish"] > totals["bullish"] else "mixed"
        alignment = max(totals["bullish"], totals["bearish"]) / directional * 100.0
        net = (totals["bullish"] - totals["bearish"]) / max(total, 1e-9) * 100.0

    if direction in ("bullish", "bearish") and alignment >= 80 and abs(net) >= 50:
        label = "STRONG_ALIGNMENT"
    elif direction in ("bullish", "bearish") and alignment >= 65:
        label = "PARTIAL_ALIGNMENT"
    elif direction == "mixed":
        label = "BALANCED_CONFLICT"
    else:
        label = "LOW_CONVICTION"

    return {
        "direction": direction,
        "label": label,
        "alignment_score": round(alignment, 1),
        "net_directional_score": round(net, 1),
        "bullish_weight": round(totals["bullish"], 4),
        "bearish_weight": round(totals["bearish"], 4),
        "neutral_weight": round(totals["neutral"], 4),
        "timeframes_used": used,
        "method": "Horizon-weighted directional agreement scaled by each timeframe's rule-based setup score; not a probability or forecast.",
    }


def analyze_multi_timeframe(symbol, provider_name=None, intervals=None, outputsize=180):
    provider = _provider(provider_name)
    requested = intervals or ["5min", "15min", "1h", "4h"]
    requested = list(dict.fromkeys(item for item in requested if item in ALLOWED_INTERVALS))[:5]
    if not requested:
        requested = ["15min", "1h", "4h"]
    size = min(max(int(outputsize), 40), 500)
    cache_key = f"tradex_smc_mtf:{provider.name}:{symbol.upper()}:{','.join(requested)}:{size}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    frames, errors = [], []
    for interval in requested:
        try:
            candles = provider.candles(symbol.upper(), interval, size)
            if not candles:
                raise MarketDataError(f"No {interval} candles returned.")
            analysis = analyze_market_structure(candles)
            summary = analysis["summary"]
            frames.append({
                "interval": interval,
                "bias": summary.get("bias", "unknown"),
                "trend": summary.get("trend", "unknown"),
                "score": summary.get("setup_score", 0),
                "last_price": summary.get("last_price"),
                "support": summary.get("support"),
                "resistance": summary.get("resistance"),
                "early_warning": analysis.get("early_warning", {}).get("event", "WAIT"),
                "nearest_support_zone": summary.get("nearest_support_zone"),
                "nearest_resistance_zone": summary.get("nearest_resistance_zone"),
                "valid_candles": summary.get("valid_candles", 0),
            })
        except (MarketDataError, ValueError, TypeError) as exc:
            errors.append({"interval": interval, "detail": str(exc)})

    bullish = sum(1 for frame in frames if frame["bias"] == "bullish")
    bearish = sum(1 for frame in frames if frame["bias"] == "bearish")
    neutral = sum(1 for frame in frames if frame["bias"] not in ("bullish", "bearish"))
    confluence = _aggregate_timeframe_confluence(frames)
    overall = confluence["direction"]
    payload = {
        "symbol": symbol.upper(), "provider": provider.name,
        "overall_bias": overall, "bullish_timeframes": bullish,
        "bearish_timeframes": bearish, "neutral_timeframes": neutral,
        "confluence": confluence,
        "timeframes": frames, "errors": errors,
        "disclaimer": "Multi-timeframe agreement is a horizon-weighted rule-based context score, not a forecast or probability of profit.",
    }
    cache.set(cache_key, payload, timeout=30)
    return payload
