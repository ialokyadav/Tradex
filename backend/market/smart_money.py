"""Estimated live order-flow pressure from real Upstox V3 ticks.

This module deliberately does not identify institutions or claim that displayed
orders belong to funds. It summarizes observable price, cumulative-volume and
visible-depth changes for instruments subscribed by the stream worker.
"""
from datetime import datetime, timezone

from django.core.cache import cache

HISTORY_PREFIX = 'tradex_smart_money_ticks:'
HISTORY_LIMIT = 90
HISTORY_TTL = 300
STALE_AFTER_SECONDS = 20


def record_live_tick(payload):
    instrument = str(payload.get('instrument_key') or '').strip()
    ltp = payload.get('ltp')
    if not instrument or not isinstance(ltp, (int, float)) or ltp <= 0:
        return
    depth = payload.get('market_depth') or []
    bid_qty = sum(max(0, int(level.get('bid_quantity') or 0)) for level in depth[:5])
    ask_qty = sum(max(0, int(level.get('ask_quantity') or 0)) for level in depth[:5])
    point = {
        'ltp': float(ltp),
        'volume': payload.get('total_traded_volume'),
        'bid_qty': bid_qty if depth else None,
        'ask_qty': ask_qty if depth else None,
        'received_at': payload.get('received_at') or datetime.now(timezone.utc).isoformat(),
    }
    key = HISTORY_PREFIX + instrument
    history = cache.get(key) or []
    history.append(point)
    cache.set(key, history[-HISTORY_LIMIT:], timeout=HISTORY_TTL)


def _age_seconds(timestamp):
    try:
        parsed = datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
        return max(0, (datetime.now(timezone.utc) - parsed).total_seconds())
    except (TypeError, ValueError):
        return None


def _pressure_row(instrument, history, symbol=None):
    if not history:
        return None
    latest = history[-1]
    age = _age_seconds(latest.get('received_at'))
    if age is None or age > STALE_AFTER_SECONDS:
        return {
            'instrument_key': instrument, 'symbol': symbol or instrument.split('|')[-1],
            'status': 'STALE', 'last_tick_age_seconds': round(age, 1) if age is not None else None,
            'ltp': latest.get('ltp'), 'pressure_score': None,
            'reason': 'No fresh Upstox tick received within the freshness window.',
        }
    if len(history) < 3:
        return {
            'instrument_key': instrument, 'symbol': symbol or instrument.split('|')[-1],
            'status': 'COLLECTING', 'last_tick_age_seconds': round(age, 1),
            'ltp': latest.get('ltp'), 'pressure_score': None,
            'reason': 'Collecting enough live ticks to estimate short-term pressure.',
        }

    first = history[max(0, len(history) - 30)]
    start_price = first.get('ltp') or 0
    price_change = ((latest['ltp'] - start_price) / start_price * 100) if start_price else None
    volumes = [point.get('volume') for point in history if isinstance(point.get('volume'), (int, float))]
    volume_delta = None
    if len(volumes) >= 2 and volumes[-1] >= volumes[-2]:
        volume_delta = volumes[-1] - volumes[-2]
    bid = latest.get('bid_qty')
    ask = latest.get('ask_qty')
    depth_imbalance = ((bid - ask) / (bid + ask) * 100) if bid is not None and ask is not None and bid + ask else None

    components = []
    if price_change is not None:
        components.append(max(-1, min(1, price_change / 0.25)) * 50)
    if depth_imbalance is not None:
        components.append(max(-1, min(1, depth_imbalance / 50)) * 50)
    score = round(sum(components) / len(components)) if components else None
    if score is None:
        status = 'INSUFFICIENT_DATA'
    elif score >= 25:
        status = 'BUYING_PRESSURE'
    elif score <= -25:
        status = 'SELLING_PRESSURE'
    else:
        status = 'MIXED'
    return {
        'instrument_key': instrument,
        'symbol': symbol or instrument.split('|')[-1],
        'ltp': latest.get('ltp'),
        'price_change_pct': round(price_change, 4) if price_change is not None else None,
        'volume_delta': volume_delta,
        'bid_quantity': bid,
        'ask_quantity': ask,
        'depth_imbalance_pct': round(depth_imbalance, 2) if depth_imbalance is not None else None,
        'pressure_score': score,
        'status': status,
        'last_tick_age_seconds': round(age, 1),
        'sample_count': len(history),
        'reason': 'Heuristic from recent price movement and visible top-five depth; not an identified investor flow.',
    }


def get_live_pressure_snapshot():
    from .streaming import STREAM_STATUS_CACHE_KEY

    worker = cache.get(STREAM_STATUS_CACHE_KEY) or {}
    instruments = worker.get('instruments') or []
    rows = []
    # The Upstox instrument master is cached by the market-data provider as symbol -> key.
    symbol_by_key = {key: symbol for symbol, key in (cache.get('tradex_upstox_instrument_keys_v3') or {}).items()}
    for instrument in instruments:
        history = cache.get(HISTORY_PREFIX + instrument) or []
        row = _pressure_row(instrument, history, symbol_by_key.get(instrument))
        if row:
            rows.append(row)
    rows.sort(key=lambda row: abs(row.get('pressure_score') or 0), reverse=True)
    connected = worker.get('status') == 'CONNECTED'
    return {
        'provider': 'upstox',
        'status': 'LIVE' if connected and any(row.get('status') not in ('STALE', 'COLLECTING') for row in rows) else 'UNAVAILABLE',
        'worker_status': worker.get('status', 'NOT_STARTED'),
        'updated_at': datetime.now(timezone.utc).isoformat(),
        'instruments_configured': len(instruments),
        'rows': rows,
        'disclaimer': 'Estimated market pressure only. This feed cannot identify FII, DII, mutual funds or other institutions, and visible depth can be cancelled.',
    }
