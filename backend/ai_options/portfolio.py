"""Provider-returned daily-return correlation for manually selected market symbols."""
from datetime import date, datetime, timezone as dt_timezone
from math import ceil, isfinite, sqrt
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


def historical_var_metrics(portfolio_returns):
    """Estimate empirical one-session VaR/expected shortfall on gross exposure.

    The input is a chronological series of portfolio returns already normalized
    by gross exposure. No parametric distribution or missing-return imputation
    is used. 95% requires at least 60 observations; 99% requires at least 100.
    """
    values = []
    for value in portfolio_returns or []:
        try:
            parsed = float(value)
        except (TypeError, ValueError, OverflowError):
            continue
        if isfinite(parsed):
            values.append(parsed)

    ordered = sorted(values)
    result = {
        'method': 'EMPIRICAL_HISTORICAL',
        'horizon': '1 trading session',
        'denominator': 'gross-normalized portfolio exposure',
        'observations': len(ordered),
        'confidence_levels': {},
        'limitations': [
            'Historical tail losses are not forecasts or maximum-loss bounds.',
            'The estimate is only as representative as the supplied return window.',
            'No broker holdings, leverage, margin, liquidity, transaction costs or intraday gaps are inferred.',
        ],
    }
    for confidence, minimum in ((0.95, 60), (0.99, 100)):
        key = f'{int(confidence * 100)}'
        if len(ordered) < minimum:
            result['confidence_levels'][key] = {
                'status': 'INSUFFICIENT_HISTORY',
                'minimum_observations': minimum,
                'observations': len(ordered),
                'var_loss_percent': None,
                'expected_shortfall_loss_percent': None,
            }
            continue
        tail_count = max(1, ceil((1 - confidence) * len(ordered)))
        tail = ordered[:tail_count]
        result['confidence_levels'][key] = {
            'status': 'AVAILABLE',
            'minimum_observations': minimum,
            'observations': len(ordered),
            'tail_observations': tail_count,
            'var_loss_percent': round(max(0.0, -tail[-1]) * 100, 4),
            'expected_shortfall_loss_percent': round(max(0.0, -sum(tail) / len(tail)) * 100, 4),
        }
    return result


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
        'historical_var': historical_var_metrics(portfolio_returns),
        'gross_normalized_weights': weights,
        'method': 'Signed user-entered weights normalized by gross absolute exposure; sample covariance and weighted daily returns use only dates present for every symbol; annualization uses 252 sessions.',
        'scope_note': 'Historical model of the supplied weights, not broker holdings, future portfolio risk, margin, or guaranteed diversification. Short weights can produce negative variance contributions because they hedge other exposures.',
    }



def _normalized_sector_symbol(value):
    """Normalize broker trading symbols without guessing unknown instruments."""
    symbol = str(value or '').strip().upper()
    for suffix in ('-EQ', '-BE', '-BL', '-BZ'):
        if symbol.endswith(suffix):
            symbol = symbol[:-len(suffix)]
            break
    return symbol.replace(' ', '').replace('&', 'AND')


def _sector_for_underlying(value, underlying_type=None):
    """Resolve known equity sectors and index buckets; preserve unknowns explicitly."""
    symbol = _normalized_sector_symbol(value)
    index_sectors = {
        'NIFTY': 'Index - Broad Market',
        'NIFTY50': 'Index - Broad Market',
        'NIFTYBANK': 'Index - Banking',
        'BANKNIFTY': 'Index - Banking',
        'NIFTYIT': 'Index - IT',
        'NIFTYFINANCIALSERVICES': 'Index - Financial Services',
        'FINNIFTY': 'Index - Financial Services',
        'SENSEX': 'Index - Broad Market',
    }
    if symbol in index_sectors:
        return index_sectors[symbol]
    kind = str(underlying_type or '').upper()
    if kind == 'COM':
        return 'Commodities'
    if kind == 'CUR':
        return 'Currencies'
    if kind == 'IRD':
        return 'Interest Rates'
    from market.data import STOCK_UNIVERSE
    sector_by_symbol = {
        _normalized_sector_symbol(item.get('symbol')): item.get('sector')
        for item in STOCK_UNIVERSE
        if item.get('symbol') and item.get('sector')
    }
    return sector_by_symbol.get(symbol, 'UNCLASSIFIED')


def build_broker_equity_exposure(snapshot):
    """Summarize broker-reported NSE/BSE cash-equity and ETF exposure.

    Uses only signed broker quantities and broker-reported last prices. It does
    not infer missing prices, fetch substitute prices, or treat F&O/index rows
    as cash holdings.
    """
    if not isinstance(snapshot, dict):
        raise ValueError('Broker portfolio snapshot must be an object.')

    grouped = {}
    skipped = []
    sources = (
        ('holdings', snapshot.get('holdings') or []),
        ('positions', snapshot.get('positions') or []),
    )
    for source, rows in sources:
        if not isinstance(rows, list):
            skipped.append({'source': source, 'instrument': 'Unknown', 'reason': 'Broker response section is not a list.'})
            continue
        for row in rows:
            if not isinstance(row, dict):
                skipped.append({'source': source, 'instrument': 'Unknown', 'reason': 'Malformed broker row.'})
                continue
            key = str(row.get('instrument_token') or row.get('instrument_key') or '').strip()
            symbol = str(row.get('trading_symbol') or row.get('tradingsymbol') or row.get('company_name') or key or 'Unknown').strip()
            segment = str(row.get('segment') or (key.split('|', 1)[0] if '|' in key else '')).upper()
            instrument_type = str(row.get('instrument_type') or '').upper()
            if segment not in ('NSE_EQ', 'BSE_EQ') or (instrument_type and instrument_type not in ('EQ', 'ETF')):
                if row:
                    skipped.append({'source': source, 'instrument': symbol, 'reason': 'Only NSE/BSE cash-equity and ETF instruments are included.'})
                continue
            try:
                quantity = float(row.get('quantity') or 0)
                if source == 'holdings':
                    quantity += float(row.get('quantity_t1') or 0)
                price = float(row.get('last_price') if row.get('last_price') is not None else row.get('ltp'))
            except (TypeError, ValueError, OverflowError):
                skipped.append({'source': source, 'instrument': symbol, 'reason': 'Broker quantity or last price is invalid.'})
                continue
            if not isfinite(quantity) or not quantity.is_integer() or not isfinite(price) or price <= 0:
                skipped.append({'source': source, 'instrument': symbol, 'reason': 'Quantity must be a finite whole number and broker last price must be positive.'})
                continue
            if quantity == 0:
                continue
            if not key:
                skipped.append({'source': source, 'instrument': symbol, 'reason': 'Broker instrument key is missing; exposure cannot be safely grouped.'})
                continue
            item = grouped.setdefault(key, {
                'instrument_key': key,
                'trading_symbol': symbol,
                'segment': segment,
                'quantity_units': 0,
                'last_price': price,
                'sources': [],
            })
            if abs(item['last_price'] - price) > max(0.01, price * 0.0001):
                skipped.append({'source': source, 'instrument': symbol, 'reason': 'Conflicting broker marks for the same instrument; conflicting row excluded.'})
                continue
            item['quantity_units'] += int(quantity)
            if source not in item['sources']:
                item['sources'].append(source)

    positions = []
    gross_value = 0.0
    net_value = 0.0
    for item in grouped.values():
        quantity = item['quantity_units']
        if quantity == 0:
            continue
        market_value = quantity * item['last_price']
        gross_value += abs(market_value)
        net_value += market_value
        positions.append({
            **item,
            'market_value': round(market_value, 2),
            'absolute_market_value': round(abs(market_value), 2),
        })
    positions.sort(key=lambda item: item['absolute_market_value'], reverse=True)
    if gross_value > 0:
        for item in positions:
            item['gross_exposure_weight_percent'] = round(item['absolute_market_value'] / gross_value * 100, 4)

    sector_totals = {}
    for item in positions:
        sector = _sector_for_underlying(item.get('trading_symbol'))
        item['sector'] = sector
        bucket = sector_totals.setdefault(sector, {'sector': sector, 'instrument_count': 0, 'gross_market_value': 0.0, 'net_market_value': 0.0})
        bucket['instrument_count'] += 1
        bucket['gross_market_value'] += item['absolute_market_value']
        bucket['net_market_value'] += item['market_value']
    sectors = sorted(sector_totals.values(), key=lambda item: item['gross_market_value'], reverse=True)
    for item in sectors:
        item['gross_market_value'] = round(item['gross_market_value'], 2)
        item['net_market_value'] = round(item['net_market_value'], 2)
        item['gross_exposure_weight_percent'] = round(item['gross_market_value'] / gross_value * 100, 4) if gross_value else None
    hhi = sum((item['absolute_market_value'] / gross_value) ** 2 for item in positions) if gross_value > 0 else None
    return {
        'status': 'AVAILABLE' if positions else 'NO_ELIGIBLE_EQUITY_HOLDINGS',
        'source': 'upstox',
        'captured_at': snapshot.get('captured_at'),
        'positions': positions,
        'sector_breakdown': sectors,
        'sector_classification_source': 'TradeX local static STOCK_UNIVERSE metadata; unlisted broker symbols remain UNCLASSIFIED.',
        'summary': {
            'instrument_count': len(positions),
            'gross_market_value': round(gross_value, 2),
            'net_market_value': round(net_value, 2),
            'concentration_hhi': round(hhi, 6) if hhi is not None else None,
            'effective_number_of_positions': round(1 / hhi, 4) if hhi else None,
            'largest_position_weight_percent': positions[0]['gross_exposure_weight_percent'] if positions else None,
        },
        'skipped_positions': skipped,
        'method': 'Signed broker quantities multiplied by broker-reported last prices. Holdings quantity includes quantity_t1. Same instrument keys are combined across holdings and short-term positions; gross exposure weights use absolute market values.',
        'limitations': [
            'Broker-reported last prices are snapshot marks and are not guaranteed executable prices.',
            'This cash-equity/ETF concentration view is not VaR, volatility, drawdown, tax cost basis or broker margin. Sector labels are only as complete as the local static STOCK_UNIVERSE metadata; unknown symbols remain unclassified.',
            'No missing or stale price is replaced with Yahoo or synthetic data; rows without valid broker marks are excluded.',
        ],
        'disclaimer': 'Read-only analysis of the Upstox account snapshot. No orders are placed, modified or cancelled.',
    }



def _provider_quote_timestamp(value):
    if value is None:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except (TypeError, ValueError):
        try:
            stamp = float(value)
            if stamp > 100_000_000_000:
                stamp /= 1000
            parsed = datetime.fromtimestamp(stamp, tz=dt_timezone.utc)
        except (TypeError, ValueError, OverflowError, OSError):
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt_timezone.utc)
    return parsed.astimezone(dt_timezone.utc)


def _provider_quote_map(payload):
    result = {}
    if not isinstance(payload, dict):
        return result
    for key, item in payload.items():
        if not isinstance(item, dict):
            continue
        instrument_key = str(item.get('instrument_token') or str(key).replace(':', '|', 1))
        result[instrument_key] = item
    return result


def build_broker_derivatives_exposure(snapshot, provider, max_quote_age_seconds=60):
    """Aggregate equity/index F&O and currency/commodity futures from Upstox.

    Equity/index options use Upstox option Greeks. Futures use unit delta and
    their own fresh V3 mark. Commodity/currency futures require the broker's
    position multiplier to translate broker quantities into exposure units.
    Currency/commodity options and interest-rate derivatives remain excluded.
    """
    if not isinstance(snapshot, dict):
        raise ValueError('Broker portfolio snapshot must be an object.')
    if getattr(provider, 'name', None) != 'upstox':
        raise ValueError('Broker derivatives risk is available only from Upstox.')
    raw_positions = snapshot.get('positions') or []
    if not isinstance(raw_positions, list):
        raise ValueError('Broker positions section is not a list.')

    active = []
    skipped = []
    for row in raw_positions:
        if not isinstance(row, dict):
            skipped.append({'instrument': 'Unknown', 'reason': 'Malformed broker position row.'})
            continue
        key = str(row.get('instrument_token') or row.get('instrument_key') or '').strip()
        symbol = str(row.get('trading_symbol') or row.get('tradingsymbol') or key or 'Unknown')
        try:
            raw_quantity = float(row.get('quantity') or 0)
        except (TypeError, ValueError, OverflowError):
            skipped.append({'instrument': symbol, 'reason': 'Broker net quantity is invalid.'})
            continue
        if not isfinite(raw_quantity) or not raw_quantity.is_integer():
            skipped.append({'instrument': symbol, 'reason': 'Broker net quantity is not a finite whole number.'})
            continue
        if raw_quantity == 0:
            continue
        if not key:
            skipped.append({'instrument': symbol, 'reason': 'Broker instrument key is missing.'})
            continue
        raw_multiplier = row.get('multiplier')
        try:
            broker_multiplier = float(raw_multiplier) if raw_multiplier is not None else None
        except (TypeError, ValueError, OverflowError):
            broker_multiplier = None
        if broker_multiplier is not None and (not isfinite(broker_multiplier) or broker_multiplier <= 0):
            broker_multiplier = None
        active.append({
            'instrument_key': key,
            'trading_symbol': symbol,
            'raw_quantity': int(raw_quantity),
            'broker_multiplier': broker_multiplier,
        })

    if not active:
        return {
            'status': 'AVAILABLE',
            'source': 'upstox',
            'captured_at': snapshot.get('captured_at'),
            'positions': [],
            'underlyings': [],
            'summary': {'position_count': 0, 'delta_notional': 0, 'gross_delta_notional': 0},
            'skipped_positions': skipped,
            'detail': 'No non-zero open derivatives positions were returned.',
        }

    contract_map = provider.option_contracts_for_keys([item['instrument_key'] for item in active])
    matched = []
    supported_segments = ('NSE_FO', 'BSE_FO', 'NCD_FO', 'BCD_FO', 'MCX_FO')
    for position in active:
        contract = contract_map.get(position['instrument_key'])
        if not contract:
            skipped.append({'instrument': position['trading_symbol'], 'reason': 'Not found in the current supported Upstox F&O instrument master.'})
            continue
        kind = str(contract.get('instrument_type') or '').upper()
        segment = str(contract.get('segment') or '').upper()
        underlying_type = str(contract.get('underlying_type') or '').upper()
        if segment not in supported_segments:
            skipped.append({'instrument': position['trading_symbol'], 'reason': 'Derivative segment is not supported for portfolio risk.'})
            continue
        if kind == 'FUT' and underlying_type in ('COM', 'CUR'):
            multiplier = position.get('broker_multiplier')
            if multiplier is None:
                skipped.append({'instrument': position['trading_symbol'], 'reason': 'Broker quantity multiplier is missing or invalid; commodity/currency exposure is not estimated.'})
                continue
            position['quantity_units'] = position['raw_quantity'] * multiplier
        elif kind == 'FUT' and underlying_type in ('EQUITY', 'INDEX'):
            position['quantity_units'] = position['raw_quantity']
        elif kind in ('CE', 'PE') and segment in ('NSE_FO', 'BSE_FO') and underlying_type in ('EQUITY', 'INDEX'):
            position['quantity_units'] = position['raw_quantity']
        else:
            skipped.append({'instrument': position['trading_symbol'], 'reason': 'Only equity/index CE/PE options and equity/index/currency/commodity futures are supported; currency/commodity options and interest-rate derivatives are excluded.'})
            continue
        matched.append((position, contract))

    if not matched:
        return {
            'status': 'NO_ELIGIBLE_DERIVATIVES',
            'source': 'upstox',
            'captured_at': snapshot.get('captured_at'),
            'positions': [],
            'underlyings': [],
            'summary': {'position_count': 0, 'delta_notional': 0, 'gross_delta_notional': 0},
            'skipped_positions': skipped,
            'detail': 'No open NSE/BSE equity/index futures or options matched the current broker instrument master.',
        }

    option_keys = [
        position['instrument_key']
        for position, contract in matched
        if contract.get('instrument_type') in ('CE', 'PE') and contract.get('segment') in ('NSE_FO', 'BSE_FO') and contract.get('underlying_type') in ('EQUITY', 'INDEX')
    ]
    option_greeks = provider.option_greeks(option_keys) if option_keys else {}
    quote_keys = set()
    for position, contract in matched:
        quote_keys.add(position['instrument_key'])
        if contract.get('instrument_type') in ('CE', 'PE') and contract.get('segment') in ('NSE_FO', 'BSE_FO') and contract.get('underlying_type') in ('EQUITY', 'INDEX') and contract.get('underlying_key'):
            quote_keys.add(contract['underlying_key'])
    quote_keys = sorted(quote_keys)
    quote_payload = {}
    for offset in range(0, len(quote_keys), 500):
        quote_payload.update(provider.full_market_quotes(quote_keys[offset:offset + 500]) or {})
    quotes = _provider_quote_map(quote_payload)

    now = datetime.now(dt_timezone.utc)
    try:
        max_age = float(max_quote_age_seconds)
    except (TypeError, ValueError, OverflowError):
        max_age = 60.0
    if not isfinite(max_age) or max_age <= 0:
        max_age = 60.0

    output = []
    by_underlying = {}
    for position, contract in matched:
        key = position['instrument_key']
        symbol = position['trading_symbol']
        kind = str(contract.get('instrument_type') or '').upper()
        option_quote = quotes.get(key)
        if not isinstance(option_quote, dict):
            skipped.append({'instrument': symbol, 'reason': 'No V3 full-market quote was returned for this derivative.'})
            continue
        quote_time = _provider_quote_timestamp(option_quote.get('timestamp'))
        age = (now - quote_time).total_seconds() if quote_time else None
        if age is None or age < -5 or age > max_age:
            skipped.append({'instrument': symbol, 'reason': 'Derivative quote is stale or has no verifiable exchange timestamp.'})
            continue
        try:
            ltp = float(option_quote.get('last_price'))
            if not isfinite(ltp) or ltp <= 0:
                raise ValueError
        except (TypeError, ValueError, OverflowError):
            skipped.append({'instrument': symbol, 'reason': 'Derivative broker last price is invalid.'})
            continue

        underlying_key = str(contract.get('underlying_key') or '')
        underlying_symbol = str(contract.get('underlying_symbol') or 'Unknown')
        if kind == 'FUT':
            delta = 1.0
            gamma = theta = vega = iv = None
            underlying_price = ltp
            greeks_source = 'FUTURE_UNIT_DELTA'
        elif kind in ('CE', 'PE') and contract.get('segment') in ('NSE_FO', 'BSE_FO') and contract.get('underlying_type') in ('EQUITY', 'INDEX'):
            greek_row = option_greeks.get(key)
            if not isinstance(greek_row, dict):
                skipped.append({'instrument': symbol, 'reason': 'Upstox returned no option-Greeks record for this contract.'})
                continue
            underlying_quote = quotes.get(underlying_key)
            if not isinstance(underlying_quote, dict):
                skipped.append({'instrument': symbol, 'reason': 'No broker quote was returned for the underlying instrument.'})
                continue
            underlying_time = _provider_quote_timestamp(underlying_quote.get('timestamp'))
            underlying_age = (now - underlying_time).total_seconds() if underlying_time else None
            if underlying_age is None or underlying_age < -5 or underlying_age > max_age:
                skipped.append({'instrument': symbol, 'reason': 'Underlying quote is stale or has no verifiable exchange timestamp.'})
                continue
            try:
                underlying_price = float(underlying_quote.get('last_price'))
                delta = float(greek_row.get('delta'))
                gamma = float(greek_row.get('gamma'))
                theta = float(greek_row.get('theta'))
                vega = float(greek_row.get('vega'))
                iv = float(greek_row.get('iv'))
                if not all(isfinite(value) for value in (underlying_price, delta, gamma, theta, vega, iv)):
                    raise ValueError
                if underlying_price <= 0 or not -1.5 <= delta <= 1.5 or iv < 0:
                    raise ValueError
            except (TypeError, ValueError, OverflowError):
                skipped.append({'instrument': symbol, 'reason': 'Upstox option Greeks or underlying price failed numeric validation.'})
                continue
            greeks_source = 'UPSTOX_V3_OPTION_GREEK'
        else:
            skipped.append({'instrument': symbol, 'reason': 'Only CE/PE options and FUT contracts are supported.'})
            continue

        quantity = float(position['quantity_units'])
        delta_notional = delta * quantity * underlying_price
        exposure = {
            'delta_units': delta * quantity,
            'delta_notional': delta_notional,
            'gamma_units': gamma * quantity if gamma is not None else None,
            'theta_provider_units': theta * quantity if theta is not None else None,
            'vega_provider_units': vega * quantity if vega is not None else None,
        }
        item = {
            'instrument_key': key,
            'trading_symbol': symbol,
            'underlying_key': underlying_key,
            'underlying_symbol': underlying_symbol,
            'underlying_type': contract.get('underlying_type'),
            'segment': contract.get('segment'),
            'price_quote_unit': contract.get('price_quote_unit'),
            'quantity_multiplier': position.get('broker_multiplier') if contract.get('underlying_type') in ('COM', 'CUR') else 1,
            'instrument_type': kind,
            'expiry': contract.get('expiry'),
            'strike_price': contract.get('strike_price'),
            'quantity_units': quantity,
            'side': 'BUY' if quantity > 0 else 'SELL',
            'last_price': ltp,
            'underlying_price': underlying_price,
            'iv_decimal': iv,
            'greeks_source': greeks_source,
            'quote_timestamp': quote_time.isoformat(),
            'quote_age_seconds': round(age, 3),
            'exposure': {name: round(value, 6) if value is not None else None for name, value in exposure.items()},
        }
        output.append(item)
        group = by_underlying.setdefault(underlying_symbol, {
            'underlying_symbol': underlying_symbol,
            'underlying_type': contract.get('underlying_type'),
            'position_count': 0,
            'delta_notional': 0.0,
            'gross_delta_notional': 0.0,
            'delta_units': 0.0,
        })
        group['position_count'] += 1
        group['delta_notional'] += delta_notional
        group['gross_delta_notional'] += abs(delta_notional)
        group['delta_units'] += delta * quantity

    net_delta_notional = sum(item['exposure']['delta_notional'] for item in output)
    gross_delta_notional = sum(abs(item['exposure']['delta_notional']) for item in output)
    for item in by_underlying.values():
        item['delta_notional'] = round(item['delta_notional'], 2)
        item['gross_delta_notional'] = round(item['gross_delta_notional'], 2)
        item['delta_units'] = round(item['delta_units'], 6)
    return {
        'status': 'AVAILABLE' if output and not skipped else ('PARTIAL' if output else 'NO_FRESH_ELIGIBLE_QUOTES'),
        'source': 'upstox',
        'captured_at': snapshot.get('captured_at'),
        'positions': output,
        'underlyings': sorted(by_underlying.values(), key=lambda item: item['gross_delta_notional'], reverse=True),
        'summary': {
            'position_count': len(output),
            'delta_notional': round(net_delta_notional, 2),
            'gross_delta_notional': round(gross_delta_notional, 2),
            'skipped_count': len(skipped),
        },
        'skipped_positions': skipped,
        'method': 'Signed broker net quantities are treated as underlying units. Equity/index options use Upstox V3 option Greeks; futures use unit delta. Commodity/currency futures multiply broker net quantity by the broker-reported position multiplier. Delta notional is first-order delta × normalized signed quantity × fresh derivative mark. All derivative and required underlying marks must have a verifiable V3 exchange timestamp within the configured freshness limit.',
        'limitations': [
            'Delta notional is a first-order directional exposure estimate, not market value, margin, VaR, liquidation value or a forecast.',
            'Upstox-reported theta and vega are exposed in provider units; no unverified per-day or per-volatility-point conversion is applied.',
            'Equity/index CE/PE options and futures are supported on NSE/BSE. MCX commodity futures and NSE/BSE currency futures are included only when the broker supplies a valid position multiplier. Currency/commodity options, interest-rate derivatives, debt and expired contracts are excluded.',
            'Currency and commodity futures notional uses broker quantity × broker position multiplier × futures mark; confirm contract-specific quote units before comparing exposures across different commodities or currencies.',
            'No missing/stale quote or Greek is substituted with Yahoo or synthetic data.',
        ],
        'disclaimer': 'Read-only analysis of actual Upstox broker positions. No orders are placed, modified or cancelled.',
    }


def build_cross_asset_exposure(equity_result, derivatives_result):
    """Combine marked cash equity/ETF values with derivative delta-notional exposures."""
    equity_summary = (equity_result or {}).get('summary') or {}
    derivative_summary = (derivatives_result or {}).get('summary') or {}
    equity_gross = float(equity_summary.get('gross_market_value') or 0)
    equity_net = float(equity_summary.get('net_market_value') or 0)
    derivative_gross = float(derivative_summary.get('gross_delta_notional') or 0)
    derivative_net = float(derivative_summary.get('delta_notional') or 0)
    equity_positions = (equity_result or {}).get('positions') or []
    derivative_positions = (derivatives_result or {}).get('positions') or []
    buckets = []
    for item in equity_positions:
        value = float(item.get('market_value') or 0)
        buckets.append({
            'asset_class': 'CASH_EQUITY_ETF',
            'instrument': item.get('trading_symbol'),
            'exposure': value,
            'gross_exposure': abs(value),
            'sector': item.get('sector') or _sector_for_underlying(item.get('trading_symbol')),
            'underlying_symbol': item.get('trading_symbol'),
        })
    for item in derivative_positions:
        value = float((item.get('exposure') or {}).get('delta_notional') or 0)
        underlying_type = str(item.get('underlying_type') or '').upper()
        segment = str(item.get('segment') or '').upper()
        if underlying_type == 'COM' or segment == 'MCX_FO':
            asset_class = 'COMMODITY_DERIVATIVES'
        elif underlying_type == 'CUR' or segment in ('NCD_FO', 'BCD_FO'):
            asset_class = 'CURRENCY_DERIVATIVES'
        elif underlying_type == 'IRD':
            asset_class = 'INTEREST_RATE_DERIVATIVES'
        elif 'INDEX' in underlying_type or _normalized_sector_symbol(item.get('underlying_symbol')) in (
            'NIFTY', 'NIFTY50', 'NIFTYBANK', 'BANKNIFTY', 'NIFTYIT',
            'NIFTYFINANCIALSERVICES', 'FINNIFTY', 'SENSEX',
        ):
            asset_class = 'INDEX_DERIVATIVES'
        else:
            asset_class = 'EQUITY_DERIVATIVES'
        buckets.append({
            'asset_class': asset_class,
            'instrument': item.get('trading_symbol'),
            'exposure': value,
            'gross_exposure': abs(value),
            'sector': _sector_for_underlying(item.get('underlying_symbol'), underlying_type),
            'underlying_symbol': item.get('underlying_symbol'),
        })
    combined_gross = equity_gross + derivative_gross
    combined_net = equity_net + derivative_net
    sector_totals = {}
    asset_totals = {}
    for item in buckets:
        sector = item['sector'] or 'UNCLASSIFIED'
        sector_bucket = sector_totals.setdefault(sector, {
            'sector': sector, 'instrument_count': 0,
            'gross_exposure': 0.0, 'net_exposure': 0.0,
        })
        sector_bucket['instrument_count'] += 1
        sector_bucket['gross_exposure'] += item['gross_exposure']
        sector_bucket['net_exposure'] += item['exposure']
        asset = item['asset_class']
        asset_bucket = asset_totals.setdefault(asset, {
            'asset_class': asset, 'instrument_count': 0,
            'gross_exposure': 0.0, 'net_exposure': 0.0,
        })
        asset_bucket['instrument_count'] += 1
        asset_bucket['gross_exposure'] += item['gross_exposure']
        asset_bucket['net_exposure'] += item['exposure']
    sector_breakdown = sorted(sector_totals.values(), key=lambda item: item['gross_exposure'], reverse=True)
    asset_class_breakdown = sorted(asset_totals.values(), key=lambda item: item['gross_exposure'], reverse=True)
    for group in sector_breakdown + asset_class_breakdown:
        group['gross_exposure'] = round(group['gross_exposure'], 2)
        group['net_exposure'] = round(group['net_exposure'], 2)
        group['gross_weight_percent'] = round(group['gross_exposure'] / combined_gross * 100, 4) if combined_gross else None
    classified_gross = sum(item['gross_exposure'] for item in buckets if item['sector'] != 'UNCLASSIFIED')
    hhi = sum((item['gross_exposure'] / combined_gross) ** 2 for item in buckets) if combined_gross > 0 else None
    equity_available = (equity_result or {}).get('status') == 'AVAILABLE'
    derivatives_available = (derivatives_result or {}).get('status') in ('AVAILABLE', 'PARTIAL')
    combined_status = 'AVAILABLE' if equity_available and derivatives_available else ('PARTIAL' if buckets else 'NO_ELIGIBLE_EXPOSURES')
    return {
        'status': combined_status,
        'summary': {
            'cash_equity_gross_market_value': round(equity_gross, 2),
            'cash_equity_net_market_value': round(equity_net, 2),
            'derivatives_gross_delta_notional': round(derivative_gross, 2),
            'derivatives_net_delta_notional': round(derivative_net, 2),
            'combined_gross_delta_adjusted_exposure': round(combined_gross, 2),
            'combined_net_delta_adjusted_exposure': round(combined_net, 2),
            'concentration_hhi': round(hhi, 6) if hhi is not None else None,
            'effective_exposure_buckets': round(1 / hhi, 4) if hhi else None,
            'cash_equity_status': (equity_result or {}).get('status', 'UNAVAILABLE'),
            'derivatives_status': (derivatives_result or {}).get('status', 'UNAVAILABLE'),
            'equity_coverage_available': equity_available,
            'derivatives_coverage_available': derivatives_available,
            'sector_count': len(sector_breakdown),
            'classified_gross_exposure_percent': round(classified_gross / combined_gross * 100, 4) if combined_gross else None,
        },
        'buckets': buckets,
        'sector_breakdown': sector_breakdown,
        'asset_class_breakdown': asset_class_breakdown,
        'sector_classification_source': 'TradeX local STOCK_UNIVERSE metadata for known equities plus explicit index buckets; unknown symbols remain UNCLASSIFIED.',
        'limitations': [
            'This is a marked exposure dashboard, not a unified VaR, expected shortfall, margin or liquidation engine.',
            'Cash equity market value and derivative delta notional are different exposure measures; combining them is a directional comparison, not an accounting balance.',
            'Derivative gamma, theta and vega remain separate sensitivities and are not added to cash-equity market value.',
            'Sector aggregation combines cash market value and derivative delta-notional as directional exposure; it is not an accounting balance. Unknown underlyings remain unclassified rather than being guessed.',
        ],
    }

def build_cross_asset_volatility_time_stress(
    derivatives_result,
    volatility_shocks_points=(-10, -5, 0, 5, 10),
    time_decay_sessions=(0, 1, 2, 3, 5),
):
    """Estimate option P&L under parallel IV and theta/time shocks using provider Greeks.

    Vega is applied per one absolute implied-volatility point and theta per
    elapsed trading session. Both are linear local sensitivities, not a full
    option repricing model.
    """
    positions = (derivatives_result or {}).get('positions') or []
    valid_options = []
    skipped = []
    for item in positions:
        symbol = item.get('trading_symbol') or 'Unknown'
        if str(item.get('instrument_type') or '').upper() not in ('CE', 'PE'):
            continue
        exposure = item.get('exposure') or {}
        try:
            iv_decimal = float(item.get('iv_decimal'))
            vega_units = float(exposure.get('vega_provider_units'))
            theta_units = float(exposure.get('theta_provider_units'))
            delta_notional = float(exposure.get('delta_notional') or 0)
            if not all(isfinite(value) for value in (iv_decimal, vega_units, theta_units, delta_notional)) or iv_decimal < 0:
                raise ValueError
        except (TypeError, ValueError, OverflowError):
            skipped.append({'instrument': symbol, 'reason': 'Valid IV, provider vega and provider theta are required for volatility/time stress.'})
            continue
        valid_options.append({
            'symbol': symbol,
            'iv_percent': iv_decimal * 100,
            'vega_units': vega_units,
            'theta_units': theta_units,
            'gross_delta_notional': abs(delta_notional),
        })

    gross_delta = sum(item['gross_delta_notional'] for item in valid_options)
    if not valid_options:
        return {
            'status': 'NO_ELIGIBLE_OPTION_GREEKS',
            'source': 'upstox',
            'summary': {'option_positions': 0, 'skipped_positions': len(skipped), 'scenario_count': 0},
            'scenarios': [],
            'skipped_positions': skipped,
            'method': 'Provider vega × absolute IV-point shock plus provider theta × elapsed trading sessions.',
            'limitations': [
                'No eligible option positions with valid provider IV, vega and theta were available.',
                'Futures and cash-equity positions do not have option vega/theta and are excluded.',
            ],
            'disclaimer': 'Read-only scenario sensitivity. No broker orders are placed.',
        }

    scenarios = []
    for raw_vol_shock in volatility_shocks_points:
        try:
            vol_shock = float(raw_vol_shock)
        except (TypeError, ValueError, OverflowError):
            continue
        if not isfinite(vol_shock) or abs(vol_shock) > 100:
            continue
        for raw_sessions in time_decay_sessions:
            try:
                sessions_value = float(raw_sessions)
                if not isfinite(sessions_value) or not sessions_value.is_integer():
                    continue
                sessions = int(sessions_value)
            except (TypeError, ValueError, OverflowError):
                continue
            if sessions < 0 or sessions > 30:
                continue
            eligible = [item for item in valid_options if item['iv_percent'] + vol_shock >= 0]
            vega_pnl = sum(item['vega_units'] * vol_shock for item in eligible)
            theta_pnl = sum(item['theta_units'] * sessions for item in eligible)
            total_pnl = vega_pnl + theta_pnl
            scenarios.append({
                'volatility_shock_points': round(vol_shock, 4),
                'time_decay_sessions': sessions,
                'eligible_option_positions': len(eligible),
                'excluded_negative_iv_positions': len(valid_options) - len(eligible),
                'vega_estimated_pnl': round(vega_pnl, 2),
                'theta_estimated_pnl': round(theta_pnl, 2),
                'combined_estimated_pnl': round(total_pnl, 2),
                'gross_delta_return_percent': round(total_pnl / gross_delta * 100, 4) if gross_delta > 0 else None,
            })

    scenarios.sort(key=lambda item: (item['volatility_shock_points'], item['time_decay_sessions']))
    return {
        'status': 'AVAILABLE' if scenarios else 'NO_VALID_SCENARIOS',
        'source': 'upstox',
        'summary': {
            'option_positions': len(valid_options),
            'skipped_positions': len(skipped),
            'scenario_count': len(scenarios),
            'gross_delta_denominator': round(gross_delta, 2),
            'worst_tested_scenario': min(scenarios, key=lambda item: item['combined_estimated_pnl']) if scenarios else None,
            'best_tested_scenario': max(scenarios, key=lambda item: item['combined_estimated_pnl']) if scenarios else None,
        },
        'assumptions': {
            'vega': 'Provider vega is applied per one absolute implied-volatility point; +5 means IV rises by 5 percentage points.',
            'theta': 'Provider theta is applied linearly per elapsed trading session.',
            'iv_floor': 'Scenarios that would push an option IV below zero exclude that option from that scenario.',
        },
        'method': 'Local linear option sensitivity: signed provider vega × absolute IV-point shock + signed provider theta × elapsed trading sessions.',
        'scenarios': scenarios,
        'skipped_positions': skipped,
        'limitations': [
            'This is a first-order vega/theta sensitivity, not a full option repricing or forecast. Gamma/underlying moves are shown in the separate price-shock stress panel.',
            'Volatility skew/term structure, changes in delta/gamma/vega/theta as spot or IV moves, weekends/holidays, dividends, rates, liquidity, spreads, financing, margin and liquidation are excluded.',
            'The gross-delta denominator is a comparison basis, not account NAV, available capital or broker margin.',
            'Only supported NSE/BSE equity/index CE/PE positions with fresh Upstox Greeks are included; futures and cash holdings are excluded.',
        ],
        'disclaimer': 'Read-only scenario sensitivity. No broker orders are placed, modified or cancelled.',
    }


def build_cross_asset_stress(equity_result, derivatives_result, shock_percentages=(-10, -5, -2, 2, 5, 10)):
    """Estimate parallel percentage-shock P&L across supported cash and derivative assets.

    Equity/index options use first- and second-order delta/gamma approximation.
    Equity/index, currency and commodity futures use unit delta. Unsupported
    interest-rate and commodity/currency option products are excluded. Volatility,
    time, financing, margin, liquidation and execution costs are not modeled.
    """
    equity_positions = (equity_result or {}).get('positions') or []
    derivative_positions = (derivatives_result or {}).get('positions') or []
    skipped = []
    valid_equity = []
    valid_derivatives = []

    for item in equity_positions:
        try:
            value = float(item.get('market_value'))
            if not isfinite(value):
                raise ValueError
        except (TypeError, ValueError, OverflowError):
            skipped.append({'instrument': item.get('trading_symbol') or 'Unknown', 'reason': 'Cash-equity market value is missing or invalid.'})
            continue
        valid_equity.append((item, value))

    for item in derivative_positions:
        exposure = item.get('exposure') or {}
        try:
            underlying_price = float(item.get('underlying_price'))
            delta_units = float(exposure.get('delta_units'))
            gamma_units = float(exposure.get('gamma_units') or 0)
            if not all(isfinite(value) for value in (underlying_price, delta_units, gamma_units)) or underlying_price <= 0:
                raise ValueError
        except (TypeError, ValueError, OverflowError):
            skipped.append({'instrument': item.get('trading_symbol') or 'Unknown', 'reason': 'Derivative underlying mark or delta/gamma exposure is missing or invalid.'})
            continue
        underlying_type = str(item.get('underlying_type') or '').upper()
        segment = str(item.get('segment') or '').upper()
        instrument_type = str(item.get('instrument_type') or '').upper()
        if underlying_type == 'COM' or segment == 'MCX_FO':
            asset_class = 'COMMODITY_DERIVATIVES'
            if instrument_type != 'FUT':
                skipped.append({'instrument': item.get('trading_symbol') or 'Unknown', 'reason': 'Only supported commodity futures have validated parallel-shock semantics.'})
                continue
        elif underlying_type == 'CUR' or segment in ('NCD_FO', 'BCD_FO'):
            asset_class = 'CURRENCY_DERIVATIVES'
            if instrument_type != 'FUT':
                skipped.append({'instrument': item.get('trading_symbol') or 'Unknown', 'reason': 'Only supported currency futures have validated parallel-shock semantics.'})
                continue
        elif underlying_type == 'IRD':
            skipped.append({'instrument': item.get('trading_symbol') or 'Unknown', 'reason': 'Interest-rate derivatives are not included in portfolio stress.'})
            continue
        elif 'INDEX' in underlying_type or _normalized_sector_symbol(item.get('underlying_symbol')) in (
            'NIFTY', 'NIFTY50', 'NIFTYBANK', 'BANKNIFTY', 'NIFTYIT',
            'NIFTYFINANCIALSERVICES', 'FINNIFTY', 'SENSEX',
        ):
            asset_class = 'INDEX_DERIVATIVES'
        else:
            asset_class = 'EQUITY_DERIVATIVES'
        valid_derivatives.append((item, underlying_price, delta_units, gamma_units, asset_class))

    equity_gross = float(((equity_result or {}).get('summary') or {}).get('gross_market_value') or 0)
    derivative_gross = sum(abs(delta_units * underlying_price) for _, underlying_price, delta_units, _, _ in valid_derivatives)
    derivative_class_counts = {}
    for item, _, _, _, asset_class in valid_derivatives:
        derivative_class_counts[asset_class] = derivative_class_counts.get(asset_class, 0) + 1
    gross_exposure = equity_gross + derivative_gross
    scenarios = []

    for raw_shock in shock_percentages:
        try:
            shock = float(raw_shock)
        except (TypeError, ValueError, OverflowError):
            continue
        if not isfinite(shock) or shock <= -100 or abs(shock) > 100:
            continue
        equity_pnl = sum(value * shock / 100 for _, value in valid_equity)
        delta_pnl = 0.0
        gamma_pnl = 0.0
        class_pnl = {}
        for _, underlying_price, delta_units, gamma_units, asset_class in valid_derivatives:
            move = underlying_price * shock / 100
            position_delta_pnl = delta_units * move
            position_gamma_pnl = 0.5 * gamma_units * move * move
            delta_pnl += position_delta_pnl
            gamma_pnl += position_gamma_pnl
            bucket = class_pnl.setdefault(asset_class, {'asset_class': asset_class, 'delta_pnl': 0.0, 'gamma_pnl': 0.0, 'total_pnl': 0.0})
            bucket['delta_pnl'] += position_delta_pnl
            bucket['gamma_pnl'] += position_gamma_pnl
            bucket['total_pnl'] += position_delta_pnl + position_gamma_pnl
        combined_pnl = equity_pnl + delta_pnl + gamma_pnl
        scenarios.append({
            'underlying_shock_percent': round(shock, 4),
            'cash_equity_pnl': round(equity_pnl, 2),
            'derivatives_delta_pnl': round(delta_pnl, 2),
            'derivatives_gamma_pnl': round(gamma_pnl, 2),
            'derivative_asset_class_pnl': [
                {**row, 'delta_pnl': round(row['delta_pnl'], 2), 'gamma_pnl': round(row['gamma_pnl'], 2), 'total_pnl': round(row['total_pnl'], 2)}
                for row in sorted(class_pnl.values(), key=lambda value: value['asset_class'])
            ],
            'combined_estimated_pnl': round(combined_pnl, 2),
            'gross_exposure_return_percent': round(combined_pnl / gross_exposure * 100, 4) if gross_exposure > 0 else None,
        })

    scenarios.sort(key=lambda item: item['underlying_shock_percent'])
    available = bool(valid_equity or valid_derivatives)
    return {
        'status': 'AVAILABLE' if available else 'NO_ELIGIBLE_EXPOSURES',
        'source': 'upstox',
        'method': 'Parallel percentage shock applied independently to each supported underlying. Cash-equity P&L uses signed broker market value × shock. Derivatives use signed delta × underlying move plus 0.5 × signed gamma × move squared; currency and commodity futures use unit delta.',
        'summary': {
            'cash_equity_positions': len(valid_equity),
            'derivative_positions': len(valid_derivatives),
            'derivative_positions_by_asset_class': derivative_class_counts,
            'skipped_positions': len(skipped),
            'gross_exposure_denominator': round(gross_exposure, 2),
            'worst_tested_scenario': min(scenarios, key=lambda item: item['combined_estimated_pnl']) if scenarios else None,
            'best_tested_scenario': max(scenarios, key=lambda item: item['combined_estimated_pnl']) if scenarios else None,
        },
        'scenarios': scenarios,
        'skipped_positions': skipped,
        'limitations': [
            'This is a parallel percentage-shock sensitivity for supported NSE/BSE cash equities/ETFs, equity/index F&O and matched currency/commodity futures; it is not historical VaR, expected shortfall, a forecast or a maximum-loss guarantee.',
            'Options use a local delta/gamma approximation. Implied-volatility/skew shifts, theta/time decay, dividends, financing, basis, liquidity, spreads, taxes, transaction costs, broker margin and liquidation are excluded.',
            'Commodity and currency futures are shocked independently by the same percentage, not by a historically calibrated joint scenario. Currency/commodity options, interest-rate derivatives and debt are excluded. A partial or stale broker snapshot must not be interpreted as complete portfolio risk.',
            'Gross exposure return uses cash-equity gross market value plus derivative gross delta-notional as a comparison denominator, not account NAV or available capital.',
        ],
        'disclaimer': 'Read-only scenario analysis. No broker orders are placed, modified or cancelled.',
    }