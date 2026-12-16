"""Private local daily snapshots for supported broker equity and F&O holdings risk."""
import json
import os
import tempfile
from datetime import date, datetime, timezone as dt_timezone
from math import isfinite
from pathlib import Path
from zoneinfo import ZoneInfo

from django.conf import settings

from .portfolio import historical_var_metrics


MARKET_TIMEZONE = ZoneInfo('Asia/Kolkata')
MAX_SESSION_GAP_DAYS = 3
MIN_COVERAGE_RATIO = 0.8


def _as_market_datetime(value):
    if isinstance(value, datetime):
        parsed = value
    else:
        raw = str(value or '').strip()
        try:
            parsed = datetime.fromisoformat(raw.replace('Z', '+00:00'))
        except (TypeError, ValueError):
            parsed = datetime.now(dt_timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=MARKET_TIMEZONE)
    return parsed.astimezone(MARKET_TIMEZONE)


def _snapshot_directory():
    return Path(settings.BASE_DIR) / 'private_data' / 'broker_portfolio_snapshots'


def record_broker_equity_snapshot(equity_result, captured_at=None, derivatives_result=None):
    """Atomically persist one sanitized supported broker holdings snapshot per local date."""
    captured = _as_market_datetime(captured_at or datetime.now(dt_timezone.utc))
    if captured.weekday() >= 5:
        return {'status': 'NOT_A_TRADING_DAY', 'session_date': captured.date().isoformat(), 'positions': 0}
    positions = []
    position_sources = (
        ('CASH_EQUITY_ETF', equity_result),
        ('DERIVATIVE', derivatives_result),
    )
    for source_class, result in position_sources:
        for item in (result or {}).get('positions') or []:
            try:
                instrument_key = str(item.get('instrument_key') or '').strip()
                quantity = float(item.get('quantity_units'))
                price = float(item.get('last_price'))
                market_value = quantity * price
                if not instrument_key or not all(isfinite(value) for value in (quantity, price, market_value)) or quantity == 0 or price <= 0:
                    continue
            except (TypeError, ValueError, OverflowError):
                continue
            segment = str(item.get('segment') or '').upper()
            underlying_type = str(item.get('underlying_type') or '').upper()
            if source_class == 'CASH_EQUITY_ETF':
                asset_class = 'CASH_EQUITY_ETF'
            elif underlying_type == 'COM' or segment == 'MCX_FO':
                asset_class = 'COMMODITY_FUTURE'
            elif underlying_type == 'CUR' or segment in ('NCD_FO', 'BCD_FO'):
                asset_class = 'CURRENCY_FUTURE'
            elif underlying_type == 'IRD':
                asset_class = 'INTEREST_RATE_DERIVATIVE'
            elif 'INDEX' in underlying_type:
                asset_class = 'INDEX_DERIVATIVE'
            else:
                asset_class = 'EQUITY_DERIVATIVE'
            quote_unit = str(item.get('price_quote_unit') or '').strip()
            history_eligible = True
            history_exclusion_reason = ''
            if asset_class in ('COMMODITY_FUTURE', 'CURRENCY_FUTURE') and not quote_unit:
                history_eligible = False
                history_exclusion_reason = 'Provider contract quote unit is missing; cross-session contract-price units cannot be verified.'
            if asset_class == 'INTEREST_RATE_DERIVATIVE':
                history_eligible = False
                history_exclusion_reason = 'Interest-rate derivatives are not included in historical holdings VaR.'
            positions.append({
                'instrument_key': instrument_key,
                'trading_symbol': str(item.get('trading_symbol') or instrument_key),
                'segment': segment,
                'asset_class': asset_class,
                'underlying_symbol': item.get('underlying_symbol'),
                'underlying_type': underlying_type or None,
                'instrument_type': item.get('instrument_type'),
                'expiry': item.get('expiry'),
                'price_quote_unit': quote_unit or None,
                'quantity_multiplier': item.get('quantity_multiplier'),
                'history_var_eligible': history_eligible,
                'history_exclusion_reason': history_exclusion_reason,
                'quote_timestamp': item.get('quote_timestamp'),
                'quote_age_seconds': item.get('quote_age_seconds'),
                'quantity_units': quantity,
                'last_price': price,
                'market_value': round(market_value, 2),
            })

    payload = {
        'session_date': captured.date().isoformat(),
        'captured_at': captured.isoformat(),
        'provider': 'upstox',
        'scope': 'CASH_EQUITY_ETF_AND_SUPPORTED_FO',
        'positions': positions,
        'gross_exposure': round(sum(abs(item['market_value']) for item in positions), 2),
    }
    directory = _snapshot_directory()
    try:
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(directory, 0o700)
        except OSError:
            pass
        destination = directory / (payload['session_date'] + '.json')
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=directory, prefix='.snapshot-', suffix='.tmp', delete=False) as handle:
                temporary_path = handle.name
                json.dump(payload, handle, separators=(',', ':'), allow_nan=False, default=str)
                handle.flush()
                os.fsync(handle.fileno())
            try:
                os.chmod(temporary_path, 0o600)
            except OSError:
                pass
            os.replace(temporary_path, destination)
        finally:
            if temporary_path and os.path.exists(temporary_path):
                os.unlink(temporary_path)
        return {
            'status': 'RECORDED',
            'session_date': payload['session_date'],
            'positions': len(positions),
            'gross_exposure': payload['gross_exposure'],
            'storage': 'PRIVATE_LOCAL_FILES',
        }
    except (OSError, TypeError, ValueError) as exc:
        return {
            'status': 'PERSISTENCE_UNAVAILABLE',
            'session_date': payload['session_date'],
            'positions': len(positions),
            'detail': str(exc)[:240],
        }


def _load_snapshots():
    directory = _snapshot_directory()
    if not directory.exists():
        return []
    snapshots = []
    for path in sorted(directory.glob('????-??-??.json')):
        try:
            with path.open('r', encoding='utf-8') as handle:
                item = json.load(handle)
            if item.get('scope') in ('CASH_EQUITY_ETF_ONLY', 'CASH_EQUITY_ETF_AND_EQUITY_INDEX_FO', 'CASH_EQUITY_ETF_AND_SUPPORTED_FO') and item.get('session_date'):
                snapshots.append(item)
        except (OSError, ValueError, TypeError):
            continue
    return snapshots


def broker_equity_historical_var():
    """Estimate gross-normalized historical VaR from consecutive daily broker snapshots.

    Each return marks the previous session's signed quantities against today's
    broker marks. Only common instrument keys are used; days with large gaps or
    less than 80% gross-notional mark coverage are skipped. The scope includes
    supported cash equities/ETFs, equity/index F&O and matched currency/commodity
    futures whose provider quote units are present and unchanged between sessions.
    """
    snapshots = _load_snapshots()
    returns = []
    intervals = []
    skipped_intervals = 0
    all_history_exclusions = []
    for previous, current in zip(snapshots, snapshots[1:]):
        try:
            previous_day = date.fromisoformat(previous['session_date'])
            current_day = date.fromisoformat(current['session_date'])
            gap = (current_day - previous_day).days
        except (KeyError, TypeError, ValueError):
            skipped_intervals += 1
            continue
        if gap < 1 or gap > MAX_SESSION_GAP_DAYS:
            skipped_intervals += 1
            continue

        previous_positions = previous.get('positions') or []
        current_prices = {}
        for item in current.get('positions') or []:
            try:
                price = float(item.get('last_price'))
                if item.get('instrument_key') and isfinite(price) and price > 0:
                    current_prices[str(item['instrument_key'])] = {
                        'price': price,
                        'quote_unit': str(item.get('price_quote_unit') or '').strip(),
                        'asset_class': item.get('asset_class') or '',
                        'history_var_eligible': item.get('history_var_eligible', True),
                        'history_exclusion_reason': item.get('history_exclusion_reason') or '',
                    }
            except (TypeError, ValueError, OverflowError):
                continue

        prior_gross = 0.0
        covered_gross = 0.0
        pnl = 0.0
        common_count = 0
        class_counts = {}
        interval_history_exclusions = []
        for item in previous_positions:
            try:
                key = str(item.get('instrument_key') or '')
                quantity = float(item.get('quantity_units'))
                old_price = float(item.get('last_price'))
                exposure = abs(quantity * old_price)
                asset_class = str(item.get('asset_class') or '')
                if not key or not all(isfinite(value) for value in (quantity, old_price, exposure)) or old_price <= 0:
                    continue
            except (TypeError, ValueError, OverflowError):
                continue
            if not item.get('history_var_eligible', True):
                interval_history_exclusions.append({'instrument': item.get('trading_symbol') or key, 'reason': item.get('history_exclusion_reason') or 'Position is not eligible for historical VaR.'})
                continue
            prior_gross += exposure
            current_mark = current_prices.get(key)
            if current_mark is None:
                continue
            if not current_mark['history_var_eligible']:
                interval_history_exclusions.append({'instrument': item.get('trading_symbol') or key, 'reason': current_mark['history_exclusion_reason'] or 'Current contract mark is not eligible for historical VaR.'})
                continue
            old_quote_unit = str(item.get('price_quote_unit') or '').strip()
            if asset_class in ('COMMODITY_FUTURE', 'CURRENCY_FUTURE') and (not old_quote_unit or current_mark['quote_unit'] != old_quote_unit or current_mark['asset_class'] != asset_class):
                interval_history_exclusions.append({'instrument': item.get('trading_symbol') or key, 'reason': 'Contract quote unit is missing or changed between snapshots; the mark-to-market interval is excluded.'})
                continue
            covered_gross += exposure
            pnl += quantity * (current_mark['price'] - old_price)
            common_count += 1
            class_counts[asset_class] = class_counts.get(asset_class, 0) + 1

        all_history_exclusions.extend(interval_history_exclusions)
        coverage = covered_gross / prior_gross if prior_gross > 0 else 0.0
        if prior_gross <= 0 or coverage < MIN_COVERAGE_RATIO or common_count == 0:
            skipped_intervals += 1
            continue
        portfolio_return = pnl / prior_gross
        if not isfinite(portfolio_return):
            skipped_intervals += 1
            continue
        returns.append(portfolio_return)
        intervals.append({
            'from': previous_day.isoformat(),
            'to': current_day.isoformat(),
            'calendar_gap_days': gap,
            'mark_coverage_percent': round(coverage * 100, 2),
            'positions_marked': common_count,
            'asset_class_positions': class_counts,
            'gross_normalized_return_percent': round(portfolio_return * 100, 4),
        })

    metrics = historical_var_metrics(returns)
    metrics['denominator'] = 'prior-session gross marked cash-equity/ETF plus eligible matched supported F&O exposure'
    metrics['limitations'] = [
        'This includes supported cash-equity/ETF holdings, matched equity/index F&O and matched currency/commodity futures only when contract quote units are present and unchanged; cash balance, leverage, external deposits/withdrawals, interest-rate/debt instruments and account NAV are excluded.',
        'Each interval marks prior-session signed quantities using matching current broker marks. Intraday trades, dividends, corporate actions, expired or missing contracts and position changes can make returns incomplete.',
        'The gross denominator uses marked cash-equity/ETF value and matched derivative contract notional using normalized broker quantities; it is not account NAV or delta-adjusted capital.',
        'Only intervals with at least 80% gross-notional mark coverage and no more than three calendar days between snapshots are included.',
        'Empirical VaR and Expected Shortfall are historical estimates, not forecasts, maximum-loss guarantees, broker margin or liquidation estimates.',
    ]
    return {
        'status': 'AVAILABLE' if metrics['confidence_levels']['95']['status'] == 'AVAILABLE' else 'INSUFFICIENT_HISTORY',
        'scope': 'CASH_EQUITY_ETF_AND_SUPPORTED_FO',
        'source': 'UPSTOX_BROKER_SNAPSHOTS',
        'storage': 'PRIVATE_LOCAL_FILES',
        'snapshot_count': len(snapshots),
        'observations': len(returns),
        'skipped_intervals': skipped_intervals,
        'minimum_mark_coverage_percent': MIN_COVERAGE_RATIO * 100,
        'maximum_calendar_gap_days': MAX_SESSION_GAP_DAYS,
        'historical_var': metrics,
        'recent_intervals': intervals[-10:],
        'recent_history_exclusions': all_history_exclusions[-20:],
        'limitations': [
            'This includes supported cash-equity/ETF holdings, matched equity/index F&O and matched currency/commodity futures only when contract quote units are present and unchanged; cash balance, leverage, external deposits/withdrawals, interest-rate/debt instruments and account NAV are excluded.',
            'Returns mark prior-session signed quantities using instruments present in both snapshots. Commodity/currency contracts with missing or changed quote units are excluded. Trades during the interval, missing marks and position changes can make the result incomplete.',
            'Snapshots are captured only when the broker portfolio risk view is requested. Missing sessions and gaps longer than three calendar days are excluded; 95% requires 60 usable intervals and 99% requires 100.',
            'VaR and Expected Shortfall are empirical historical estimates, not forecasts, maximum-loss guarantees, broker margin or liquidation estimates.',
        ],
        'disclaimer': 'Read-only risk analysis. No broker orders are placed, modified or cancelled.',
    }