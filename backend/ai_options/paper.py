"""Paper-signal capture and outcome evaluation.

This module tracks the direction of the NIFTY underlying after a saved signal.
It deliberately does not infer option-premium P&L from an underlying move.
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


def evaluate_paper_signal(signal, neutral_band_percent=0.05):
    """Consume up to the configured number of new underlying candles."""
    if signal.outcome != 'PENDING':
        return {'id': signal.id, 'status': signal.outcome, 'updated': False}

    provider = get_provider(signal.provider)
    request_size = min(max(signal.horizon_bars + 20, 30), 250)
    candles = provider.candles('NIFTY 50', signal.interval, request_size)
    if not candles:
        raise MarketDataError('No fresh underlying candles are available to evaluate this paper signal.')

    baseline = signal.last_candle_time or signal.baseline_candle_time
    new_rows = []
    for row in candles:
        try:
            stamp = row.get('time')
            close = float(row.get('close'))
            if stamp is None or close <= 0:
                continue
            if _time_key(stamp) > _time_key(baseline):
                new_rows.append((stamp, close))
        except (TypeError, ValueError, OverflowError):
            continue
    new_rows.sort(key=lambda item: _time_key(item[0]))
    remaining = max(0, signal.horizon_bars - signal.observed_bars)
    consumed = new_rows[:remaining]
    if not consumed:
        return {
            'id': signal.id,
            'status': 'PENDING',
            'updated': False,
            'observed_bars': signal.observed_bars,
            'horizon_bars': signal.horizon_bars,
            'detail': 'No completed candle newer than the last recorded observation.',
        }

    stamp, latest_spot = consumed[-1]
    signal.observed_bars += len(consumed)
    signal.last_candle_time = str(stamp)
    signal.latest_spot = Decimal(str(latest_spot))
    change = (latest_spot / float(signal.reference_spot) - 1.0) * 100.0
    signal.change_percent = Decimal(str(round(change, 4)))

    if signal.observed_bars >= signal.horizon_bars:
        if change > neutral_band_percent:
            direction = 'UP'
        elif change < -neutral_band_percent:
            direction = 'DOWN'
        else:
            direction = 'FLAT'
        expected = 'UP' if signal.signal == 'CE' else 'DOWN'
        signal.outcome = 'FLAT' if direction == 'FLAT' else 'CORRECT' if direction == expected else 'INCORRECT'
        signal.resolved_at = timezone.now()

    signal.save(update_fields=[
        'observed_bars', 'last_candle_time', 'latest_spot',
        'change_percent', 'outcome', 'resolved_at', 'updated_at',
    ])
    return {
        'id': signal.id,
        'status': signal.outcome,
        'updated': True,
        'observed_bars': signal.observed_bars,
        'horizon_bars': signal.horizon_bars,
        'reference_spot': float(signal.reference_spot),
        'latest_spot': float(signal.latest_spot),
        'underlying_change_percent': float(signal.change_percent),
        'outcome_basis': 'UNDERLYING_DIRECTION_ONLY',
        'detail': (
            'Outcome compares the NIFTY spot move with the CE/PE direction after the configured candle horizon. '
            'It is not option-premium return, realized P&L or evidence of a profitable strategy.'
        ),
    }
