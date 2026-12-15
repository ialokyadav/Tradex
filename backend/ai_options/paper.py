"""Paper-signal outcome tracking using provider-returned NIFTY and option quotes.

Underlying direction and option-premium mark changes are tracked separately.
Option marks compare the captured entry ask with later fresh exchange bid snapshots;
they are not executions, fills, or realized net P&L.
"""
from datetime import date, datetime, timezone as dt_timezone
from decimal import Decimal

from django.core.cache import cache
from django.utils import timezone

from market.services import MarketDataError, get_provider

from .data import enrich_option_chain_quotes, get_option_chain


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


def _aware_datetime(value):
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value or '').replace('Z', '+00:00'))
        except (TypeError, ValueError):
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt_timezone.utc)
    return parsed.astimezone(dt_timezone.utc)


def _current_contract_quote(signal):
    """Load a short-lived provider snapshot and locate the exact recorded contract."""
    if signal.provider != 'upstox':
        raise MarketDataError('Option-premium observations are available only from the Upstox option-chain and V3 quote APIs.')
    if not signal.expiry or not signal.instrument_key:
        raise MarketDataError('The paper signal does not contain an expiry and contract instrument key.')

    cache_key = f'tradex_paper_option_chain:{signal.provider}:{signal.expiry}'
    chain = cache.get(cache_key)
    if chain is None:
        chain = get_option_chain(signal.provider, signal.expiry)
        chain = enrich_option_chain_quotes(chain)
        cache.set(cache_key, chain, timeout=10)

    for row in chain.get('chain') or []:
        for kind in ('call', 'put'):
            leg = row.get(kind) or {}
            if leg.get('instrument_key') == signal.instrument_key:
                timestamp = _aware_datetime(leg.get('quote_timestamp'))
                if timestamp is None or leg.get('quote_status') != 'FRESH':
                    raise MarketDataError('The selected contract does not have a fresh timestamped V3 quote.')
                try:
                    bid = float(leg.get('bid'))
                    age = float(leg.get('quote_age_seconds'))
                except (TypeError, ValueError, OverflowError):
                    raise MarketDataError('The selected contract has no valid bid price or quote age.')
                if bid <= 0 or age < -5 or age > float(chain.get('quote_max_age_seconds', 60)):
                    raise MarketDataError('The selected contract quote is stale, invalid or outside the configured freshness window.')
                return {
                    'instrument_key': signal.instrument_key,
                    'bid': bid,
                    'timestamp': timestamp,
                    'age_seconds': age,
                    'source': 'UPSTOX_V3_FULL_MARKET_QUOTES',
                }

    raise MarketDataError('The recorded option contract was not present in the latest chain for its saved expiry.')


def _capture_premium_observation(signal, now, neutral_band_percent):
    """Add one unique post-signal exchange snapshot using its bid as exit-side mark."""
    if signal.premium_status != 'PENDING':
        return False
    if signal.entry_premium is None or float(signal.entry_premium) <= 0:
        signal.premium_status = 'UNAVAILABLE'
        signal.premium_last_error = 'No valid entry premium was stored with this recommendation.'
        return True

    try:
        quote = _current_contract_quote(signal)
    except (MarketDataError, ValueError, TypeError) as exc:
        signal.premium_last_checked_at = now
        signal.premium_last_error = str(exc)[:255]
        return True

    if quote['timestamp'] <= signal.created_at:
        signal.premium_last_checked_at = now
        signal.premium_last_error = 'No exchange quote snapshot newer than the paper-signal creation time.'
        return True

    previous_timestamp = _aware_datetime(signal.premium_quote_timestamp)
    if previous_timestamp is not None and quote['timestamp'] <= previous_timestamp:
        signal.premium_last_checked_at = now
        signal.premium_last_error = 'No new option quote snapshot since the prior premium observation.'
        return True

    entry = float(signal.entry_premium)
    mark = quote['bid']
    change = (mark / entry - 1.0) * 100.0
    signal.latest_option_bid = Decimal(str(mark))
    signal.premium_return_percent = Decimal(str(round(change, 4)))
    signal.premium_quote_timestamp = quote['timestamp'].isoformat()
    signal.premium_observations += 1
    signal.premium_last_checked_at = now
    signal.premium_last_error = ''

    if signal.premium_observations >= signal.premium_horizon_observations:
        if change > neutral_band_percent:
            signal.premium_status = 'POSITIVE'
        elif change < -neutral_band_percent:
            signal.premium_status = 'NEGATIVE'
        else:
            signal.premium_status = 'FLAT'
        signal.premium_resolved_at = now
    return True


def evaluate_paper_signal(
    signal,
    neutral_band_percent=0.05,
    premium_neutral_band_percent=0.25,
):
    """Consume new underlying candles and unique post-signal option quote snapshots."""
    if signal.outcome != 'PENDING' and signal.premium_status != 'PENDING':
        return {
            'id': signal.id,
            'status': signal.outcome,
            'premium_status': signal.premium_status,
            'updated': False,
        }

    now = timezone.now()
    changed = False
    new_underlying_observations = 0

    if signal.outcome == 'PENDING':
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
        if consumed:
            stamp, latest_spot = consumed[-1]
            new_underlying_observations = len(consumed)
            signal.observed_bars += new_underlying_observations
            signal.last_candle_time = str(stamp)
            signal.latest_spot = Decimal(str(latest_spot))
            change = (latest_spot / float(signal.reference_spot) - 1.0) * 100.0
            signal.change_percent = Decimal(str(round(change, 4)))
            changed = True

            if signal.observed_bars >= signal.horizon_bars:
                if change > neutral_band_percent:
                    direction = 'UP'
                elif change < -neutral_band_percent:
                    direction = 'DOWN'
                else:
                    direction = 'FLAT'
                expected = 'UP' if signal.signal == 'CE' else 'DOWN'
                signal.outcome = 'FLAT' if direction == 'FLAT' else 'CORRECT' if direction == expected else 'INCORRECT'
                signal.resolved_at = now

    premium_changed = _capture_premium_observation(signal, now, premium_neutral_band_percent)
    changed = changed or premium_changed

    signal.save(update_fields=[
        'observed_bars', 'last_candle_time', 'latest_spot', 'change_percent',
        'outcome', 'resolved_at', 'latest_option_bid', 'premium_return_percent',
        'premium_observations', 'premium_status', 'premium_quote_timestamp',
        'premium_last_checked_at', 'premium_resolved_at', 'premium_last_error',
        'updated_at',
    ])
    return {
        'id': signal.id,
        'status': signal.outcome,
        'updated': changed,
        'observed_bars': signal.observed_bars,
        'horizon_bars': signal.horizon_bars,
        'reference_spot': float(signal.reference_spot),
        'latest_spot': float(signal.latest_spot) if signal.latest_spot is not None else None,
        'underlying_change_percent': float(signal.change_percent) if signal.change_percent is not None else None,
        'outcome_basis': 'UNDERLYING_DIRECTION_ONLY',
        'premium_status': signal.premium_status,
        'entry_premium_ask': float(signal.entry_premium) if signal.entry_premium is not None else None,
        'latest_option_bid': float(signal.latest_option_bid) if signal.latest_option_bid is not None else None,
        'premium_return_percent': float(signal.premium_return_percent) if signal.premium_return_percent is not None else None,
        'premium_observations': signal.premium_observations,
        'premium_horizon_observations': signal.premium_horizon_observations,
        'premium_quote_timestamp': signal.premium_quote_timestamp or None,
        'premium_last_error': signal.premium_last_error or None,
        'premium_basis': 'CAPTURED_ENTRY_ASK_VS_LATER_FRESH_EXCHANGE_BID',
        'detail': (
            'Underlying direction and option-premium mark observations are reported separately. '
            'Premium change compares the captured entry ask with later fresh V3 bid snapshots. '
            'It is an indicative mark change only: no order fill, position size, brokerage, taxes, slippage or realized P&L is inferred.'
        ),
    }
