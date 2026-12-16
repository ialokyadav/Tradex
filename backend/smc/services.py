"""Adapter from the reusable SMC engine to TradeX's selected market-data provider."""
from concurrent.futures import ThreadPoolExecutor, as_completed

from django.core.cache import cache

from market.services import MarketDataError, get_provider
from .engine import analyze_market_structure, backtest_order_block_retests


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


def backtest_symbol(symbol, provider_name=None, interval="15min", outputsize=300, reward_risk=2.0, max_hold=30):
    interval = interval if interval in ALLOWED_INTERVALS else "15min"
    size = min(max(int(outputsize), 40), 500)
    provider = _provider(provider_name)
    candles = provider.candles(symbol.upper(), interval, size)
    if not candles:
        raise MarketDataError(f"No {provider.name} candle history is available for {symbol.upper()}.")
    return {
        "symbol": symbol.upper(), "provider": provider.name, "interval": interval,
        **backtest_order_block_retests(candles, reward_risk=reward_risk, max_hold=max_hold),
    }


def scan_market(provider_name=None, interval="15min", symbols=None, limit=40):
    provider = _provider(provider_name)
    if symbols:
        universe = [item.strip().upper() for item in symbols.split(",") if item.strip()]
    else:
        overview = provider.overview()
        universe = [item.get("symbol", "").upper() for item in overview.get("stocks", []) if item.get("symbol")]
    universe = list(dict.fromkeys(universe))[:min(max(int(limit), 1), 50)]
    results, errors = [], []

    def scan_one(symbol):
        analysis = analyze_symbol(symbol, provider.name, interval, 180)
        summary = analysis["summary"]
        return {
            "symbol": symbol, "provider": provider.name, "interval": analysis["interval"],
            "bias": summary["bias"], "trend": summary["trend"],
            "score": summary["setup_score"], "last_price": summary["last_price"],
            "relative_volume": summary["relative_volume"],
            "active_order_blocks": sum(1 for zone in analysis["order_blocks"] if zone["status"] == "fresh"),
            "latest_structure_event": analysis["structure_breaks"][-1] if analysis["structure_breaks"] else None,
        }

    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = {executor.submit(scan_one, symbol): symbol for symbol in universe}
        for future in as_completed(futures):
            symbol = futures[future]
            try:
                results.append(future.result())
            except (MarketDataError, ValueError, TypeError, KeyError) as exc:
                errors.append({"symbol": symbol, "detail": str(exc)})
    results.sort(key=lambda item: item["score"], reverse=True)
    return {"provider": provider.name, "interval": interval, "count": len(results), "results": results, "errors": errors, "disclaimer": "Scanner ranks rule-based confluence only; it does not provide guaranteed trade signals."}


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
                "valid_candles": summary.get("valid_candles", 0),
            })
        except (MarketDataError, ValueError, TypeError) as exc:
            errors.append({"interval": interval, "detail": str(exc)})

    bullish = sum(1 for frame in frames if frame["bias"] == "bullish")
    bearish = sum(1 for frame in frames if frame["bias"] == "bearish")
    overall = "bullish" if bullish > bearish and bullish else "bearish" if bearish > bullish and bearish else "mixed"
    payload = {
        "symbol": symbol.upper(), "provider": provider.name,
        "overall_bias": overall, "bullish_timeframes": bullish,
        "bearish_timeframes": bearish, "timeframes": frames, "errors": errors,
        "disclaimer": "Multi-timeframe agreement is a rule-based context check, not a forecast or probability of profit.",
    }
    cache.set(cache_key, payload, timeout=30)
    return payload
