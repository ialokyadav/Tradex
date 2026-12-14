import math
import statistics
from datetime import date


def expiry_analytics(chain, daily_candles, historical_iv_series=None):
    expiry = date.fromisoformat(chain['expiry'])
    days = max((expiry - date.today()).days, 0)
    atm = min(
        chain.get('chain', []),
        key=lambda row: abs(row['strike'] - chain['spot']),
    ) if chain.get('chain') else {}
    call_iv = (atm.get('call') or {}).get('iv')
    put_iv = (atm.get('put') or {}).get('iv')
    available_ivs = [
        value for value in (call_iv, put_iv)
        if isinstance(value, (int, float)) and value > 0
    ]
    iv = sum(available_ivs) / len(available_ivs) if available_ivs else None
    if iv is not None and iv > 1:
        iv /= 100

    expected_move = chain['spot'] * iv * math.sqrt(days / 365) if iv is not None else None
    closes = [
        float(row['close']) for row in daily_candles
        if float(row.get('close') or 0) > 0
    ]
    returns = [
        math.log(closes[index] / closes[index - 1])
        for index in range(1, len(closes))
    ]
    historical_vol = statistics.stdev(returns) * math.sqrt(252) if len(returns) > 1 else None

    history = [
        float(value) for value in (historical_iv_series or [])
        if value is not None and float(value) > 0
    ]
    iv_rank = None
    iv_percentile = None
    history_status = 'INSUFFICIENT_HISTORY'
    if iv is not None and len(history) >= 2:
        low, high = min(history), max(history)
        iv_rank = ((iv - low) / (high - low) * 100) if high > low else 0.0
        iv_percentile = sum(value <= iv for value in history) / len(history) * 100
        history_status = 'CALCULATED_FROM_ARCHIVED_SNAPSHOTS'
    elif iv is None:
        history_status = 'CURRENT_ATM_IV_UNAVAILABLE'

    return {
        'underlying': 'NIFTY',
        'expiry': chain['expiry'],
        'days_to_expiry': days,
        'atm_iv_annualized': iv,
        'expected_move_points': round(expected_move, 2) if expected_move is not None else None,
        'historical_volatility_annualized': historical_vol,
        'iv_rank': round(iv_rank, 2) if iv_rank is not None else None,
        'iv_percentile': round(iv_percentile, 2) if iv_percentile is not None else None,
        'iv_history_observations': len(history),
        'iv_rank_status': history_status,
        'method': (
            'Expected move = spot × ATM IV × sqrt(days/365); historical volatility uses daily log returns '
            'annualized by sqrt(252). IV Rank uses the observed ATM IV range for this expiry; IV Percentile '
            'is the share of archived observations at or below the current ATM IV. History starts only when '
            'TradeX is configured to archive broker snapshots.'
        ),
    }
