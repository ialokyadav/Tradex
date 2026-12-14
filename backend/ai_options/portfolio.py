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


def weighted_portfolio_metrics(return_series, raw_weights, min_observations=20):
    """Compute gross-normalized weighted portfolio risk on complete aligned dates only.

    raw_weights are signed percentage allocations supplied by the user. They are
    normalized by gross absolute exposure so a long/short book has an unambiguous
    denominator and can be compared consistently.
    """
    symbols = list(return_series)
    if not isinstance(raw_weights, dict) or set(raw_weights) != set(symbols):
        raise ValueError('Provide one signed percentage weight for every requested symbol, with no extra symbols.')

    parsed = {}
    for symbol in symbols:
        try:
            value = float(raw_weights[symbol])
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f'Weight for {symbol} must be a finite number.') from exc
        if not isfinite(value):
            raise ValueError(f'Weight for {symbol} must be a finite number.')
        parsed[symbol] = value

    gross_total = sum(abs(value) for value in parsed.values())
    if gross_total <= 0:
        raise ValueError('At least one portfolio weight must be non-zero.')

    weights = {symbol: value / gross_total for symbol, value in parsed.items()}
    common_dates = sorted(set.intersection(*[
        set(return_series[symbol]) for symbol in symbols
    ])) if symbols else []

    if len(common_dates) < min_observations:
        return {
            'status': 'INSUFFICIENT_OVERLAP',
            'observations': len(common_dates),
            'minimum_observations': min_observations,
            'common_date_start': common_dates[0] if common_dates else None,
            'common_date_end': common_dates[-1] if common_dates else None,
            'detail': 'Weighted portfolio metrics require at least the configured number of complete dates across every weighted symbol. No missing return was filled.',
            'gross_normalized_weights': weights,
        }

    series = {
        symbol: [float(return_series[symbol][day]) for day in common_dates]
        for symbol in symbols
    }
    count = len(common_dates)
    means = {
        symbol: sum(values) / count
        for symbol, values in series.items()
    }
    covariance = {}
    for left in symbols:
        covariance[left] = {}
        for right in symbols:
            covariance[left][right] = sum(
                (series[left][index] - means[left])
                * (series[right][index] - means[right])
                for index in range(count)
            ) / (count - 1)

    weighted_covariance = {
        symbol: sum(covariance[symbol][other] * weights[other] for other in symbols)
        for symbol in symbols
    }
    variance = sum(weights[symbol] * weighted_covariance[symbol] for symbol in symbols)
    variance = max(0.0, variance)
    volatility = sqrt(variance)
    portfolio_returns = [
        sum(weights[symbol] * series[symbol][index] for symbol in symbols)
        for index in range(count)
    ]
    portfolio_mean = sum(portfolio_returns) / count
    annualization = sqrt(252)
    hhi = sum(value * value for value in weights.values())
    contributions = []
    for symbol in symbols:
        contribution = (
            weights[symbol] * weighted_covariance[symbol] / variance * 100
            if variance > 0 else None
        )
        contributions.append({
            'symbol': symbol,
            'input_weight_percent': parsed[symbol],
            'gross_normalized_weight_percent': round(weights[symbol] * 100, 4),
            'variance_contribution_percent': round(contribution, 4) if contribution is not None else None,
            'standalone_annualized_volatility_percent': round(
                sqrt(max(0.0, covariance[symbol][symbol])) * annualization * 100,
                4,
            ),
        })
    contributions.sort(
        key=lambda item: abs(item['variance_contribution_percent'] or 0),
        reverse=True,
    )

    return {
        'status': 'AVAILABLE',
        'observations': count,
        'common_date_start': common_dates[0],
        'common_date_end': common_dates[-1],
        'gross_input_weight_percent': round(gross_total, 4),
        'annualized_volatility_percent': round(volatility * annualization * 100, 4),
        'annualized_mean_return_percent': round(portfolio_mean * 252 * 100, 4),
        'worst_daily_return_percent': round(min(portfolio_returns) * 100, 4),
        'best_daily_return_percent': round(max(portfolio_returns) * 100, 4),
        'concentration_hhi': round(hhi, 6),
        'effective_number_of_positions': round(1 / hhi, 4) if hhi > 0 else None,
        'risk_contributions': contributions,
        'gross_normalized_weights': weights,
        'method': 'Signed user-entered weights normalized by gross absolute exposure; sample covariance and weighted daily returns use only dates present for every symbol; annualization uses 252 sessions.',
        'scope_note': 'Historical model of the supplied weights, not broker holdings, future portfolio risk, margin, or guaranteed diversification. Short weights can produce negative variance contributions because they hedge other exposures.',
    }
