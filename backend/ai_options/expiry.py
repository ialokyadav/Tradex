import math
import statistics
from datetime import date, datetime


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
        if isinstance(value, (int, float)) and math.isfinite(float(value)) and value > 0
    ]
    iv = sum(available_ivs) / len(available_ivs) if available_ivs else None
    if iv is not None and iv > 1:
        iv /= 100

    expected_move = chain['spot'] * iv * math.sqrt(days / 365) if iv is not None else None
    closes = [
        float(row['close']) for row in daily_candles
        if float(row.get('close') or 0) > 0 and math.isfinite(float(row.get('close') or 0))
    ]
    returns = [
        math.log(closes[index] / closes[index - 1])
        for index in range(1, len(closes))
    ]
    historical_vol = statistics.stdev(returns) * math.sqrt(252) if len(returns) > 1 else None

    history = []
    history_dates = set()
    for observation in historical_iv_series or []:
        try:
            if isinstance(observation, (tuple, list)) and len(observation) >= 2:
                raw_value, raw_timestamp = observation[0], observation[1]
                if hasattr(raw_timestamp, 'date'):
                    observation_date = raw_timestamp.date()
                else:
                    observation_date = datetime.fromisoformat(str(raw_timestamp).replace('Z', '+00:00')).date()
            else:
                raw_value = observation
                observation_date = None
            value = float(raw_value)
            if math.isfinite(value) and value > 0:
                history.append(value)
                if observation_date is not None:
                    history_dates.add(observation_date)
        except (TypeError, ValueError, OverflowError):
            continue

    iv_rank = None
    iv_percentile = None
    history_status = 'INSUFFICIENT_HISTORY'
    enough_history = len(history) >= 20 and len(history_dates) >= 3
    if iv is not None and enough_history:
        low, high = min(history), max(history)
        iv_rank = ((iv - low) / (high - low) * 100) if high > low else 0.0
        iv_percentile = sum(value <= iv for value in history) / len(history) * 100
        history_status = 'CALCULATED_FROM_ARCHIVED_EXPIRY_OBSERVATIONS'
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
        'iv_history_dates': len(history_dates),
        'iv_rank_status': history_status,
        'method': (
            'Expected move = spot × ATM IV × sqrt(days/365); historical volatility uses daily log returns '
            'annualized by sqrt(252). The archived IV range score requires at least 20 observations over at '
            'least 3 distinct dates for this expiry. It describes the captured archive only; it is not a '
            '52-week exchange-wide IV Rank and does not backfill observations from before TradeX collection began.'
        ),
    }
