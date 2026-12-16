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



def build_broker_equity_exposure(snapshot, sector_overrides=None):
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

    from market.data import STOCK_UNIVERSE

    def normalize_symbol(value):
        symbol = str(value or '').strip().upper()
        return symbol[:-3] if symbol.endswith('-EQ') else symbol

    sector_by_symbol = {
        normalize_symbol(item.get('symbol')): item.get('sector')
        for item in STOCK_UNIVERSE
    }
    for symbol, sector in (sector_overrides or {}).items():
        normalized_symbol = normalize_symbol(symbol)
        normalized_sector = str(sector or '').strip()
        if normalized_symbol and normalized_sector:
            sector_by_symbol[normalized_symbol] = normalized_sector

    sector_totals = {}
    for item in positions:
        symbol = normalize_symbol(item.get('trading_symbol'))
        sector = sector_by_symbol.get(symbol) or 'UNCLASSIFIED'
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
        'sector_classification_source': 'TradeX static STOCK_UNIVERSE metadata plus user-owned symbol overrides; unclassified broker symbols remain UNCLASSIFIED.',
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
    """Aggregate supported NSE/BSE equity/index options and equity/index/MCX/currency futures.

    NSE/BSE equity/index options use Upstox V3 option Greeks. Futures across
    supported NSE/BSE, MCX and currency segments use unit delta. Commodity and
    currency options are excluded until validated broker Greeks are available.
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
        active.append({'instrument_key': key, 'trading_symbol': symbol, 'quantity_units': int(raw_quantity)})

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

    contract_map = provider.margin_instruments_for_keys([item['instrument_key'] for item in active])
    matched = []
    for position in active:
        contract = contract_map.get(position['instrument_key'])
        if not contract:
            skipped.append({'instrument': position['trading_symbol'], 'reason': 'Not found in the current supported Upstox margin instrument master.'})
            continue
        segment = str(contract.get('segment') or '').upper()
        kind = str(contract.get('instrument_type') or '').upper()
        if segment not in ('NSE_FO', 'BSE_FO', 'MCX_FO', 'NCD_FO') or kind not in ('CE', 'PE', 'FUT'):
            skipped.append({'instrument': position['trading_symbol'], 'reason': 'Only supported F&O contracts are included in derivatives risk.'})
            continue
        if kind in ('CE', 'PE') and (
            segment not in ('NSE_FO', 'BSE_FO')
            or str(contract.get('underlying_type') or '').upper() not in ('EQUITY', 'INDEX')
        ):
            skipped.append({'instrument': position['trading_symbol'], 'reason': 'Options outside NSE/BSE equity/index contracts are excluded until broker Greeks are validated for that segment.'})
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
            'detail': 'No open supported NSE/BSE equity/index options or supported NSE/BSE/MCX/currency futures matched the current broker instrument master.',
        }

    option_keys = [
        position['instrument_key']
        for position, contract in matched
        if contract.get('instrument_type') in ('CE', 'PE')
    ]
    option_greeks = provider.option_greeks(option_keys) if option_keys else {}
    quote_keys = set()
    for position, contract in matched:
        quote_keys.add(position['instrument_key'])
        if contract.get('instrument_type') in ('CE', 'PE') and contract.get('underlying_key'):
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
        underlying_symbol = str(contract.get('underlying_symbol') or symbol)
        if kind == 'FUT':
            delta = 1.0
            gamma = theta = vega = iv = None
            underlying_price = ltp
            greeks_source = 'FUTURE_UNIT_DELTA'
        elif kind in ('CE', 'PE'):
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

        quantity = position['quantity_units']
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
            'history_symbol': symbol if kind == 'FUT' else underlying_symbol,
            'underlying_type': contract.get('underlying_type'),
            'segment': contract.get('segment'),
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
        'method': 'Signed broker net quantities are treated as underlying units. NSE/BSE equity/index options use Upstox V3 option Greeks; supported NSE/BSE, MCX and currency futures use unit delta. Futures delta notional uses the fresh futures mark. Every derivative quote must have a verifiable V3 exchange timestamp within the configured freshness limit.',
        'limitations': [
            'Delta notional is a first-order directional exposure estimate, not market value, margin, VaR, liquidation value or a forecast.',
            'Upstox-reported theta and vega are exposed in provider units; no unverified per-day or per-volatility-point conversion is applied.',
            'NSE/BSE equity/index CE/PE options and supported NSE/BSE, MCX and currency FUT contracts are included. MCX/currency options and debt instruments are excluded until their broker Greeks and valuation conventions are validated.',
            'No missing/stale quote or Greek is substituted with Yahoo or synthetic data.',
        ],
        'disclaimer': 'Read-only analysis of actual Upstox broker positions. No orders are placed, modified or cancelled.',
    }




def build_historical_portfolio_risk(exposure_by_symbol, return_series, min_observations=60, gross_exposure_total=None):
    """Calculate empirical one-day VaR/ES from fully covered, aligned provider returns.

    Exposure values are signed currency notionals. Missing symbols or insufficient
    aligned history cause an explicit abstention; no partial portfolio VaR is emitted.
    """
    if not isinstance(exposure_by_symbol, dict) or not exposure_by_symbol:
        return {
            'status': 'NO_ELIGIBLE_EXPOSURES',
            'observations': 0,
            'missing_symbols': [],
            'risk': {},
            'detail': 'No eligible marked broker exposures were available.',
        }

    symbols = sorted(str(symbol) for symbol in exposure_by_symbol)
    missing = [
        symbol for symbol in symbols
        if not isinstance(return_series.get(symbol), dict) or not return_series.get(symbol)
    ]
    if missing:
        return {
            'status': 'INCOMPLETE_COVERAGE',
            'observations': 0,
            'missing_symbols': missing,
            'risk': {},
            'detail': 'Historical risk was withheld because one or more open portfolio exposures have no usable history.',
        }

    common_dates = set(return_series[symbols[0]])
    for symbol in symbols[1:]:
        common_dates.intersection_update(return_series[symbol])
    dates = sorted(common_dates)
    if len(dates) < int(min_observations):
        return {
            'status': 'INSUFFICIENT_HISTORY',
            'observations': len(dates),
            'missing_symbols': [],
            'risk': {},
            'detail': f'At least {int(min_observations)} aligned daily return observations are required.',
        }

    portfolio_pnl = []
    for day in dates:
        pnl = 0.0
        for symbol in symbols:
            try:
                exposure = float(exposure_by_symbol[symbol])
                daily_return = float(return_series[symbol][day])
            except (TypeError, ValueError, OverflowError, KeyError):
                return {
                    'status': 'INVALID_HISTORY',
                    'observations': 0,
                    'missing_symbols': [symbol],
                    'risk': {},
                    'detail': 'A non-numeric exposure or return was found; historical risk was withheld.',
                }
            if not isfinite(exposure) or not isfinite(daily_return):
                return {
                    'status': 'INVALID_HISTORY',
                    'observations': 0,
                    'missing_symbols': [symbol],
                    'risk': {},
                    'detail': 'A non-finite exposure or return was found; historical risk was withheld.',
                }
            pnl += exposure * daily_return
        portfolio_pnl.append(pnl)

    losses = sorted(-value for value in portfolio_pnl)

    def percentile(values, probability):
        position = (len(values) - 1) * probability
        lower = int(position)
        upper = min(lower + 1, len(values) - 1)
        weight = position - lower
        return values[lower] * (1 - weight) + values[upper] * weight

    risk = {}
    for confidence in (0.95, 0.99):
        var_value = percentile(losses, confidence)
        tail = [loss for loss in losses if loss >= var_value]
        risk[str(int(confidence * 100))] = {
            'confidence_percent': confidence * 100,
            'var_1d': round(var_value, 2),
            'expected_shortfall_1d': round(sum(tail) / len(tail), 2),
            'tail_observations': len(tail),
        }

    return {
        'status': 'AVAILABLE',
        'observations': len(dates),
        'from_date': dates[0],
        'to_date': dates[-1],
        'symbols': symbols,
        'gross_exposure': round(
            float(gross_exposure_total)
            if gross_exposure_total is not None and isfinite(float(gross_exposure_total))
            else sum(abs(float(value)) for value in exposure_by_symbol.values()),
            2,
        ),
        'net_exposure': round(sum(float(value) for value in exposure_by_symbol.values()), 2),
        'average_daily_pnl': round(sum(portfolio_pnl) / len(portfolio_pnl), 2),
        'worst_historical_day_pnl': round(min(portfolio_pnl), 2),
        'best_historical_day_pnl': round(max(portfolio_pnl), 2),
        'risk': risk,
        'missing_symbols': [],
        'method': 'Empirical historical simulation using aligned provider daily close-to-close returns. Each daily portfolio P&L is the sum of signed current exposure × historical underlying return. VaR is the empirical loss percentile; expected shortfall is the average observed loss at or beyond that percentile.',
        'limitations': [
            'This is a one-day historical sensitivity estimate using today’s positions and exposures; it is not a forecast or guarantee.',
            'Derivative exposures are delta-notional approximations. Historical option repricing, gamma, vega, theta, changing Greeks, basis, margin and liquidation effects are excluded.',
            'All exposure symbols must have aligned historical data. The endpoint abstains rather than silently dropping an uncovered position.',
            'Historical relationships can change; the selected lookback may not represent future market regimes or extreme events absent from the sample.',
        ],
    }


def build_broker_stress_coverage(stress_result, funds_result):
    """Compare deterministic portfolio stress losses with current broker available-to-trade funds.

    This is a coverage indicator only. It does not recompute broker margin or
    predict a margin call, liquidation or post-shock withdrawable balance.
    """
    if not isinstance(funds_result, dict) or funds_result.get('status') != 'AVAILABLE':
        detail = funds_result.get('detail') if isinstance(funds_result, dict) else None
        return {
            'status': 'FUNDS_UNAVAILABLE',
            'scenarios': [],
            'detail': detail or 'A complete Upstox funds and margin snapshot is required.',
        }
    if not isinstance(stress_result, dict):
        return {
            'status': 'STRESS_UNAVAILABLE',
            'scenarios': [],
            'detail': 'A valid cross-asset stress result is required.',
        }
    if stress_result.get('status') == 'NO_ELIGIBLE_EXPOSURES':
        return {
            'status': 'NO_ELIGIBLE_EXPOSURES',
            'available_to_trade': round(float((funds_result.get('available_to_trade') or {}).get('available_to_trade_total') or 0), 2),
            'scenarios': [],
            'detail': 'No eligible broker exposures were available. Zero-risk coverage is not inferred.',
        }
    if stress_result.get('status') not in ('AVAILABLE', 'PARTIAL'):
        return {
            'status': 'STRESS_UNAVAILABLE',
            'scenarios': [],
            'detail': 'The cross-asset stress engine did not return a complete, usable result.',
        }
    try:
        available = float(
            (funds_result.get('available_to_trade') or {}).get('available_to_trade_total')
        )
    except (TypeError, ValueError, OverflowError):
        available = None
    if available is None or not isfinite(available) or available < 0:
        return {
            'status': 'FUNDS_UNAVAILABLE',
            'scenarios': [],
            'detail': 'Upstox available-to-trade total is missing or invalid.',
        }

    raw_scenarios = (stress_result or {}).get('scenarios') or []
    if not raw_scenarios:
        return {
            'status': 'NO_STRESS_SCENARIOS',
            'available_to_trade': round(available, 2),
            'scenarios': [],
            'detail': 'No eligible broker exposures were available for stress coverage.',
        }

    output = []
    for scenario in raw_scenarios:
        try:
            pnl = float(scenario.get('estimated_pnl'))
        except (TypeError, ValueError, OverflowError, AttributeError):
            return {
                'status': 'INVALID_STRESS_DATA',
                'available_to_trade': round(available, 2),
                'scenarios': [],
                'detail': 'A stress scenario contains an invalid P&L estimate.',
            }
        if not isfinite(pnl):
            return {
                'status': 'INVALID_STRESS_DATA',
                'available_to_trade': round(available, 2),
                'scenarios': [],
                'detail': 'A stress scenario contains a non-finite P&L estimate.',
            }
        loss = max(0.0, -pnl)
        remaining = available - loss
        coverage_percent = (available / loss * 100.0) if loss > 0 else None
        output.append({
            'id': scenario.get('id'),
            'name': scenario.get('name'),
            'estimated_pnl': round(pnl, 2),
            'stress_loss': round(loss, 2),
            'available_to_trade': round(available, 2),
            'indicative_remaining_buffer': round(remaining, 2),
            'loss_to_available_percent': round(loss / available * 100.0, 4) if available > 0 else None,
            'available_to_trade_coverage_percent': round(coverage_percent, 4) if coverage_percent is not None else None,
            'status': 'EXCEEDS_AVAILABLE_TO_TRADE' if loss > available else 'WITHIN_AVAILABLE_TO_TRADE',
        })

    worst = max(output, key=lambda item: item['stress_loss'])
    return {
        'status': 'AVAILABLE',
        'available_to_trade': round(available, 2),
        'worst_scenario': worst,
        'scenarios': output,
        'method': 'Each deterministic stress loss is compared with the current Upstox available-to-trade total. Indicative remaining buffer = current available-to-trade − estimated scenario loss.',
        'limitations': [
            'This is not a broker margin recalculation, margin-call prediction, liquidation model or guarantee of post-shock available funds.',
            'Scenario P&L is a first-order sensitivity estimate and inherits the limitations of the cross-asset stress engine.',
            'Actual margin requirements, collateral haircuts, broker risk arrays, intraday changes and liquidation rules may change independently of the estimated P&L.',
        ],
    }


def build_cross_asset_stress_scenarios(equity_result, derivatives_result, sector_overrides=None):
    """Estimate first-order cross-asset P&L under explicit sector/underlying shocks.

    Cash equity uses signed broker market value. Derivatives use signed delta
    notional only. This is a deterministic sensitivity exercise, not VaR,
    full option repricing, margin, liquidation or a forecast.
    """
    from market.data import STOCK_UNIVERSE

    sector_by_symbol = {
        str(item.get('symbol') or '').strip().upper(): str(item.get('sector') or 'UNCLASSIFIED')
        for item in STOCK_UNIVERSE
    }
    sector_by_symbol.update({
        (str(symbol or '').strip().upper()[:-3]
         if str(symbol or '').strip().upper().endswith('-EQ')
         else str(symbol or '').strip().upper()): str(sector or '').strip()
        for symbol, sector in (sector_overrides or {}).items()
        if str(symbol or '').strip() and str(sector or '').strip()
    })
    equity_positions = (equity_result or {}).get('positions') or []
    derivative_positions = (derivatives_result or {}).get('positions') or []

    scenarios = [
        {
            'id': 'broad_selloff_5',
            'name': 'Broad-market selloff',
            'description': 'Uniform 5% decline across cash equity and derivative underlyings.',
            'equity_default_shock_pct': -5.0,
            'derivative_default_shock_pct': -5.0,
            'sector_shocks_pct': {},
            'bank_underlying_shock_pct': None,
            'it_underlying_shock_pct': None,
        },
        {
            'id': 'severe_selloff_10',
            'name': 'Severe market selloff',
            'description': 'Uniform 10% decline across cash equity and derivative underlyings.',
            'equity_default_shock_pct': -10.0,
            'derivative_default_shock_pct': -10.0,
            'sector_shocks_pct': {},
            'bank_underlying_shock_pct': None,
            'it_underlying_shock_pct': None,
        },
        {
            'id': 'banking_sector_stress',
            'name': 'Banking-sector stress',
            'description': 'Bank-sector cash equities and recognized bank underlyings fall 8%; other exposures fall 2%.',
            'equity_default_shock_pct': -2.0,
            'derivative_default_shock_pct': -2.0,
            'sector_shocks_pct': {
                'PSU Banks': -8.0,
                'Private Banks': -8.0,
            },
            'bank_underlying_shock_pct': -8.0,
            'it_underlying_shock_pct': None,
        },
        {
            'id': 'it_sector_stress',
            'name': 'IT-sector correction',
            'description': 'IT-sector cash equities and recognized IT underlyings fall 8%; other exposures fall 2%.',
            'equity_default_shock_pct': -2.0,
            'derivative_default_shock_pct': -2.0,
            'sector_shocks_pct': {'IT': -8.0},
            'bank_underlying_shock_pct': None,
            'it_underlying_shock_pct': -8.0,
        },
        {
            'id': 'relief_rally_5',
            'name': 'Broad relief rally',
            'description': 'Uniform 5% rise across cash equity and derivative underlyings.',
            'equity_default_shock_pct': 5.0,
            'derivative_default_shock_pct': 5.0,
            'sector_shocks_pct': {},
            'bank_underlying_shock_pct': None,
            'it_underlying_shock_pct': None,
        },
        {
            'id': 'commodity_selloff_10',
            'name': 'Commodity futures selloff',
            'description': 'Supported MCX commodity futures fall 10%; other exposures fall 2%.',
            'equity_default_shock_pct': -2.0,
            'derivative_default_shock_pct': -2.0,
            'sector_shocks_pct': {},
            'commodity_shock_pct': -10.0,
        },
        {
            'id': 'currency_shock_down_3',
            'name': 'Currency futures down 3%',
            'description': 'Supported currency futures fall 3%; other exposures fall 2%.',
            'equity_default_shock_pct': -2.0,
            'derivative_default_shock_pct': -2.0,
            'sector_shocks_pct': {},
            'currency_shock_pct': -3.0,
        },
        {
            'id': 'currency_shock_up_3',
            'name': 'Currency futures up 3%',
            'description': 'Supported currency futures rise 3%; other exposures fall 2%.',
            'equity_default_shock_pct': -2.0,
            'derivative_default_shock_pct': -2.0,
            'sector_shocks_pct': {},
            'currency_shock_pct': 3.0,
        },
    ]

    def finite_number(value):
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return number if isfinite(number) else None

    results = []
    for scenario in scenarios:
        equity_pnl = 0.0
        derivative_pnl = 0.0
        equity_count = 0
        derivative_count = 0
        sector_contributions = {}

        for position in equity_positions:
            market_value = finite_number(position.get('market_value'))
            if market_value is None:
                continue
            sector = str(position.get('sector') or 'UNCLASSIFIED')
            shock_pct = scenario['sector_shocks_pct'].get(
                sector,
                scenario['equity_default_shock_pct'],
            )
            pnl = market_value * shock_pct / 100.0
            equity_pnl += pnl
            equity_count += 1
            sector_contributions[sector] = sector_contributions.get(sector, 0.0) + pnl

        for position in derivative_positions:
            exposure = position.get('exposure') or {}
            delta_notional = finite_number(exposure.get('delta_notional'))
            if delta_notional is None:
                continue
            underlying = str(position.get('underlying_symbol') or '').strip().upper()
            sector = sector_by_symbol.get(underlying, '')
            shock_pct = scenario['derivative_default_shock_pct']
            segment = str(position.get('segment') or '').upper()
            underlying_type = str(position.get('underlying_type') or '').upper()
            if scenario.get('commodity_shock_pct') is not None and (
                segment == 'MCX_FO' or underlying_type == 'COMMODITY'
            ):
                shock_pct = scenario['commodity_shock_pct']
            elif scenario.get('currency_shock_pct') is not None and (
                segment == 'NCD_FO' or underlying_type == 'CURRENCY'
            ):
                shock_pct = scenario['currency_shock_pct']
            elif scenario.get('bank_underlying_shock_pct') is not None and (
                'BANK' in underlying or 'BANK' in sector.upper()
            ):
                shock_pct = scenario.get('bank_underlying_shock_pct')
            elif scenario.get('it_underlying_shock_pct') is not None and (
                sector.upper() == 'IT' or underlying in ('NIFTY IT', 'NIFTYIT', 'CNX IT')
            ):
                shock_pct = scenario.get('it_underlying_shock_pct')
            derivative_pnl += delta_notional * shock_pct / 100.0
            derivative_count += 1

        total_pnl = equity_pnl + derivative_pnl
        gross = (
            finite_number((equity_result or {}).get('summary', {}).get('gross_market_value')) or 0.0
        ) + (
            finite_number((derivatives_result or {}).get('summary', {}).get('gross_delta_notional')) or 0.0
        )
        results.append({
            'id': scenario['id'],
            'name': scenario['name'],
            'description': scenario['description'],
            'estimated_pnl': round(total_pnl, 2),
            'cash_equity_pnl': round(equity_pnl, 2),
            'derivatives_delta_pnl': round(derivative_pnl, 2),
            'gross_exposure_return_percent': round(total_pnl / gross * 100, 4) if gross > 0 else None,
            'coverage': {
                'cash_equity_positions': equity_count,
                'derivative_positions': derivative_count,
            },
            'sector_contributions': [
                {'sector': sector, 'estimated_pnl': round(value, 2)}
                for sector, value in sorted(
                    sector_contributions.items(),
                    key=lambda pair: abs(pair[1]),
                    reverse=True,
                )
            ],
            'assumptions': {
                'equity_default_shock_pct': scenario['equity_default_shock_pct'],
                'derivative_default_underlying_shock_pct': scenario['derivative_default_shock_pct'],
                'sector_shocks_pct': scenario['sector_shocks_pct'],
                'bank_underlying_shock_pct': scenario.get('bank_underlying_shock_pct'),
                'it_underlying_shock_pct': scenario.get('it_underlying_shock_pct'),
                'commodity_shock_pct': scenario.get('commodity_shock_pct'),
                'currency_shock_pct': scenario.get('currency_shock_pct'),
            },
        })

    available = bool(results and (
        results[0]['coverage']['cash_equity_positions']
        or results[0]['coverage']['derivative_positions']
    ))
    return {
        'status': 'AVAILABLE' if available else 'NO_ELIGIBLE_EXPOSURES',
        'method': 'Cash-equity P&L = signed broker market value × sector shock. Derivative P&L = current signed delta-notional × underlying price shock. Derivatives are first-order delta-only; option gamma, vega, theta, basis, correlation changes and nonlinear repricing are excluded.',
        'limitations': [
            'Scenarios are deterministic sensitivities, not historical or parametric VaR, expected shortfall, probability estimates, margin or liquidation estimates.',
            'Cash equity marks and derivative delta-notional are different exposure measures; the P&L estimates are combined only as scenario sensitivities.',
            'Bank and IT derivative shocks are assigned only when the underlying symbol or local static sector metadata identifies the sector; other derivatives receive the default underlying shock.',
            'Only positions with valid marks and fresh eligible derivative quotes returned by the broker exposure builders are included.',
        ],
        'scenarios': results,
        'worst_scenario': min(results, key=lambda item: item['estimated_pnl']) if available else None,
        'best_scenario': max(results, key=lambda item: item['estimated_pnl']) if available else None,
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
        buckets.append({
            'asset_class': 'CASH_EQUITY_ETF',
            'instrument': item.get('trading_symbol'),
            'exposure': float(item.get('market_value') or 0),
            'gross_exposure': abs(float(item.get('market_value') or 0)),
            'sector': item.get('sector') or 'UNCLASSIFIED',
        })
    for item in derivative_positions:
        value = float((item.get('exposure') or {}).get('delta_notional') or 0)
        buckets.append({
            'asset_class': 'FUTURES_OPTIONS_DELTA',
            'instrument': item.get('trading_symbol'),
            'exposure': value,
            'gross_exposure': abs(value),
            'sector': 'DERIVATIVES',
            'underlying_symbol': item.get('underlying_symbol'),
        })
    combined_gross = equity_gross + derivative_gross
    combined_net = equity_net + derivative_net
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
        },
        'buckets': buckets,
        'limitations': [
            'This is a marked exposure dashboard, not a unified VaR, expected shortfall, margin or liquidation engine.',
            'Cash equity market value and derivative delta notional are different exposure measures; combining them is a directional comparison, not an accounting balance.',
            'Derivative gamma, theta and vega remain separate sensitivities and are not added to cash-equity market value.',
        ],
    }
