"""Provider-candle follow-through measurement for saved SMC review snapshots.

The calculation compares later closes with the saved reference close. It does not
evaluate fills, option premium, brokerage, realized P&L or profitability.
"""
from datetime import datetime, timezone as dt_timezone
from decimal import Decimal

from django.utils import timezone

from market.services import MarketDataError, get_provider


def _time_key(value):
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value or '').strip()
        try:
            numeric = float(text)
            return (0, numeric)
        except (TypeError, ValueError):
            pass
        try:
            parsed = datetime.fromisoformat(text.replace('Z', '+00:00'))
        except (TypeError, ValueError):
            return (2, text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt_timezone.utc)
    return (1, parsed.timestamp())


def evaluate_smc_review(review, neutral_band_percent=0.15):
    """Consume up to the configured number of new provider candles for one review."""
    if review.market_followthrough != 'PENDING':
        return {
            'id': review.id,
            'market_followthrough': review.market_followthrough,
            'updated': False,
            'observed_bars': review.observed_bars,
        }

    if review.bias not in ('bullish', 'bearish'):
        review.market_followthrough = 'NOT_DIRECTIONAL'
        review.tracking_completed_at = timezone.now()
        review.save(update_fields=['market_followthrough', 'tracking_completed_at', 'updated_at'])
        return {
            'id': review.id,
            'market_followthrough': 'NOT_DIRECTIONAL',
            'updated': True,
            'detail': 'The saved SMC snapshot had no bullish or bearish directional bias.',
        }

    if review.reference_price is None or float(review.reference_price) <= 0:
        review.tracking_last_error = 'The review has no valid reference price; follow-through cannot be measured.'
        review.save(update_fields=['tracking_last_error', 'updated_at'])
        raise MarketDataError(review.tracking_last_error)

    provider = get_provider(review.provider)
    request_size = min(max(review.tracking_horizon_bars + 20, 30), 250)
    candles = provider.candles(review.symbol, review.interval, request_size)
    if not candles:
        raise MarketDataError(f'No provider candles are currently available for {review.symbol}.')

    baseline = review.last_candle_time or review.baseline_candle_time
    new_rows = []
    for row in candles:
        try:
            stamp = row.get('time') or row.get('timestamp') or row.get('ts')
            close = float(row.get('close'))
            if stamp is None or close <= 0:
                continue
            if _time_key(stamp) > _time_key(baseline):
                new_rows.append((stamp, close))
        except (TypeError, ValueError, OverflowError):
            continue
    new_rows.sort(key=lambda item: _time_key(item[0]))

    remaining = max(0, review.tracking_horizon_bars - review.observed_bars)
    consumed = new_rows[:remaining]
    if not consumed:
        return {
            'id': review.id,
            'market_followthrough': review.market_followthrough,
            'updated': False,
            'observed_bars': review.observed_bars,
            'tracking_horizon_bars': review.tracking_horizon_bars,
            'detail': 'No new completed candle is available after the saved snapshot.',
        }

    stamp, latest_price = consumed[-1]
    review.observed_bars += len(consumed)
    review.last_candle_time = str(stamp)
    review.latest_price = Decimal(str(latest_price))
    change = (latest_price / float(review.reference_price) - 1.0) * 100.0
    review.price_change_percent = Decimal(str(round(change, 4)))
    review.tracking_last_error = ''

    if review.observed_bars >= review.tracking_horizon_bars:
        if abs(change) <= neutral_band_percent:
            result = 'FLAT'
        elif review.bias == 'bullish':
            result = 'FAVOURABLE' if change > 0 else 'ADVERSE'
        else:
            result = 'FAVOURABLE' if change < 0 else 'ADVERSE'
        review.market_followthrough = result
        review.tracking_completed_at = timezone.now()

    review.save(update_fields=[
        'observed_bars',
        'last_candle_time',
        'latest_price',
        'price_change_percent',
        'market_followthrough',
        'tracking_last_error',
        'tracking_completed_at',
        'updated_at',
    ])
    return {
        'id': review.id,
        'market_followthrough': review.market_followthrough,
        'updated': True,
        'observed_bars': review.observed_bars,
        'tracking_horizon_bars': review.tracking_horizon_bars,
        'reference_price': float(review.reference_price),
        'latest_price': float(review.latest_price),
        'price_change_percent': float(review.price_change_percent),
        'bias': review.bias,
        'outcome_basis': 'UNDERLYING_CANDLE_CLOSES_ONLY',
        'detail': (
            'Favourable/adverse/flat describes price movement relative to saved bias after the configured provider-candle horizon. '
            'It is not a trade fill, realized P&L or validation that the SMC pattern caused the movement.'
        ),
    }
