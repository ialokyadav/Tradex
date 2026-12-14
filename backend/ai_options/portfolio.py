"""Provider-returned daily-return correlation for manually selected market symbols."""
from datetime import date, datetime, timezone as dt_timezone
from math import isfinite, sqrt
from zoneinfo import ZoneInfo


MARKET_TIMEZONE = ZoneInfo('Asia/Kolkata')


def _session_date(value):
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        return value.isoformat()
    else:
        raw = str(value or '').strip()
        try:
            numeric = float(raw)
            if abs(numeric) > 100_000_000_000:
                numeric /= 1000
            if abs(numeric) > 1_000_000_000:
                parsed = datetime.fromtimestamp(numeric, tz=dt_timezone.utc)
            else:
                return None
        except (TypeError, ValueError, OverflowError, OSError):
            try:
                parsed = datetime.fromisoformat(raw.replace('Z', '+00:00'))
            except (TypeError, ValueError):
                try:
                    return date.fromisoformat(raw[:10]).isoformat()
                except ValueError:
                    return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=MARKET_TIMEZONE)
    return parsed.astimezone(MARKET_TIMEZONE).date().isoformat()


def daily_returns(candles):
    """Return date-keyed close-to-close returns using provider candle order."""
    closes = {}
    for candle in candles or []:
        try:
            session = _session_date(candle.get('time') or candle.get('timestamp') or candle.get('ts'))
            close = float(candle.get('close'))
        except (TypeError, ValueError, OverflowError):
            continue
        if session and isfinite(close) and close > 0:
            closes[session] = close

    sessions = sorted(closes)
    returns = {}
    for previous, current in zip(sessions, sessions[1:]):
        old_close = closes[previous]
        new_close = closes[current]
        if old_close > 0:
            returns[current] = (new_close / old_close) - 1.0
    return returns


def pearson_correlation(left, right):
    """Pearson correlation for already timestamp-aligned paired return values."""
    if len(left) != len(right) or len(left) < 2:
        return None
    mean_left = sum(left) / len(left)
    mean_right = sum(right) / len(right)
    centered_left = [value - mean_left for value in left]
    centered_right = [value - mean_right for value in right]
    sum_left = sum(value * value for value in centered_left)
    sum_right = sum(value * value for value in centered_right)
    if sum_left <= 0 or sum_right <= 0:
        return None
    covariance = sum(a * b for a, b in zip(centered_left, centered_right))
    result = covariance / sqrt(sum_left * sum_right)
    return max(-1.0, min(1.0, result))


def build_correlation_matrix(return_series, min_observations=20):
    """Build a pairwise-complete matrix and expose each pair's actual sample size."""
    symbols = list(return_series)
    matrix = []
    observations = []
    pair_details = []
    for left_symbol in symbols:
        row = []
        obs_row = []
        for right_symbol in symbols:
            common_dates = sorted(set(return_series[left_symbol]) & set(return_series[right_symbol]))
            left_values = [return_series[left_symbol][day] for day in common_dates]
            right_values = [return_series[right_symbol][day] for day in common_dates]
            count = len(common_dates)
            value = pearson_correlation(left_values, right_values) if count >= min_observations else None
            row.append(round(value, 4) if value is not None else None)
            obs_row.append(count)
            if symbols.index(left_symbol) < symbols.index(right_symbol):
                pair_details.append({
                    'left': left_symbol,
                    'right': right_symbol,
                    'correlation': round(value, 4) if value is not None else None,
                    'observations': count,
                    'status': 'AVAILABLE' if value is not None else 'INSUFFICIENT_OVERLAP',
                })
        matrix.append(row)
        observations.append(obs_row)

    return {
        'symbols': symbols,
        'matrix': matrix,
        'observation_counts': observations,
        'pairs': pair_details,
        'minimum_observations': min_observations,
        'method': 'Pearson correlation of close-to-close daily returns, pairwise-aligned on Asia/Kolkata session date.',
    }
