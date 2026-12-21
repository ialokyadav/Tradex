from datetime import date

from django.core.cache import cache

from .services import MarketDataError


UNDERLYINGS = {
    'NIFTY': ('NSE_INDEX|Nifty 50', 'NIFTY'),
    'NIFTY 50': ('NSE_INDEX|Nifty 50', 'NIFTY'),
    'BANKNIFTY': ('NSE_INDEX|Nifty Bank', 'BANKNIFTY'),
    'BANK NIFTY': ('NSE_INDEX|Nifty Bank', 'BANKNIFTY'),
}


def _number(value):
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if result == result and abs(result) != float('inf') else None


def _side(option):
    option = option if isinstance(option, dict) else {}
    market = option.get('market_data') or {}
    greeks = option.get('option_greeks') or {}
    return {
        'instrument_key': option.get('instrument_key'),
        'ltp': _number(market.get('ltp')),
        'close_price': _number(market.get('close_price')),
        'volume': _number(market.get('volume')),
        'oi': _number(market.get('oi')),
        'previous_oi': _number(market.get('prev_oi')),
        'oi_change': (
            _number(market.get('oi')) - _number(market.get('prev_oi'))
            if _number(market.get('oi')) is not None and _number(market.get('prev_oi')) is not None
            else None
        ),
        'bid_price': _number(market.get('bid_price')),
        'bid_qty': _number(market.get('bid_qty')),
        'ask_price': _number(market.get('ask_price')),
        'ask_qty': _number(market.get('ask_qty')),
        'iv': _number(greeks.get('iv')),
        'delta': _number(greeks.get('delta')),
        'gamma': _number(greeks.get('gamma')),
        'theta': _number(greeks.get('theta')),
        'vega': _number(greeks.get('vega')),
    }


def get_index_derivatives(provider, symbol='NIFTY', expiry_date=None):
    normalized = str(symbol or 'NIFTY').strip().upper()
    if normalized not in UNDERLYINGS:
        raise ValueError('Supported underlyings are NIFTY and BANKNIFTY.')
    underlying_key, canonical = UNDERLYINGS[normalized]
    if provider.name != 'upstox':
        return {
            'supported': False,
            'source': provider.name,
            'underlying': canonical,
            'detail': 'Live option chain and index-futures open interest require the Upstox derivatives feed. Yahoo Finance does not provide this exchange chain.',
        }

    cache_key = f'tradex_pulse_derivatives_v1_{canonical}_{expiry_date or "current_week"}'
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    contracts = provider._request(
        f'{provider.base_url}/v2/option/contract',
        {'instrument_key': underlying_key},
    )
    if not isinstance(contracts, list):
        raise MarketDataError('Upstox returned an invalid option-contract response.')
    expiries = sorted({
        str(row.get('expiry'))
        for row in contracts
        if isinstance(row, dict) and row.get('expiry') and str(row.get('expiry')) >= date.today().isoformat()
    })
    selected_expiry = str(expiry_date or (expiries[0] if expiries else ''))
    if not selected_expiry:
        raise MarketDataError(f'No upcoming {canonical} option expiry was returned by Upstox.')
    if expiry_date and selected_expiry not in expiries:
        raise ValueError('Requested expiry is not present in the current Upstox contract list.')

    raw_chain = provider._request(
        f'{provider.base_url}/v2/option/chain',
        {'instrument_key': underlying_key, 'expiry_date': selected_expiry},
    )
    if not isinstance(raw_chain, list) or not raw_chain:
        raise MarketDataError('Upstox returned no option-chain strikes for the selected expiry.')

    spot = _number(raw_chain[0].get('underlying_spot_price'))
    rows = []
    for strike in raw_chain:
        if not isinstance(strike, dict):
            continue
        rows.append({
            'strike': _number(strike.get('strike_price')),
            'pcr': _number(strike.get('pcr')),
            'call': _side(strike.get('call_options')),
            'put': _side(strike.get('put_options')),
        })
    rows = [row for row in rows if row['strike'] is not None]
    rows.sort(key=lambda row: row['strike'])
    call_oi = sum(row['call']['oi'] or 0 for row in rows)
    put_oi = sum(row['put']['oi'] or 0 for row in rows)
    pcr = put_oi / call_oi if call_oi else None
    atm = min(rows, key=lambda row: abs(row['strike'] - spot)) if spot is not None else None
    straddle = (
        (atm['call']['ltp'] or 0) + (atm['put']['ltp'] or 0)
        if atm and (atm['call']['ltp'] is not None or atm['put']['ltp'] is not None)
        else None
    )
    max_pain = None
    min_payout = None
    for candidate in rows:
        settlement = candidate['strike']
        payout = sum(
            max(0, settlement - row['strike']) * (row['call']['oi'] or 0)
            + max(0, row['strike'] - settlement) * (row['put']['oi'] or 0)
            for row in rows
        )
        if min_payout is None or payout < min_payout:
            min_payout, max_pain = payout, settlement

    nearest = rows
    if atm:
        atm_index = rows.index(atm)
        nearest = rows[max(0, atm_index - 10):atm_index + 11]
    top_call = sorted(rows, key=lambda row: row['call']['oi'] or 0, reverse=True)[:5]
    top_put = sorted(rows, key=lambda row: row['put']['oi'] or 0, reverse=True)[:5]

    futures = []
    try:
        master = provider._margin_instrument_master()
        futures = [
            row for row in master
            if row.get('segment') == 'NSE_FO'
            and row.get('instrument_type') == 'FUT'
            and str(row.get('underlying_symbol') or '').upper() in {canonical, 'NIFTY 50' if canonical == 'NIFTY' else canonical}
            and row.get('expiry') and row['expiry'] >= date.today().isoformat()
        ]
        futures.sort(key=lambda row: row['expiry'])
        futures = futures[:1]
    except MarketDataError:
        futures = []

    future_snapshot = None
    if futures:
        future = futures[0]
        try:
            quote_data = provider.full_market_quotes([future['instrument_key']])
            quote = next(iter(quote_data.values()), {}) if isinstance(quote_data, dict) else {}
            future_snapshot = {
                'trading_symbol': future.get('trading_symbol'),
                'expiry': future.get('expiry'),
                'instrument_key': future.get('instrument_key'),
                'last_price': _number(quote.get('last_price')),
                'open_interest': _number(quote.get('oi')),
                'previous_open_interest': _number(quote.get('previous_oi')),
                'volume': _number(quote.get('volume')),
                'as_of': quote.get('timestamp') or quote.get('last_trade_time'),
                'source': 'Upstox full-market quote',
            }
            if future_snapshot['open_interest'] is not None and future_snapshot['previous_open_interest'] is not None:
                future_snapshot['oi_change'] = future_snapshot['open_interest'] - future_snapshot['previous_open_interest']
            else:
                future_snapshot['oi_change'] = None
        except MarketDataError:
            future_snapshot = {
                'trading_symbol': future.get('trading_symbol'),
                'expiry': future.get('expiry'),
                'supported': False,
                'detail': 'The current futures quote was unavailable from Upstox.',
            }

    payload = {
        'supported': True,
        'source': 'upstox',
        'underlying': canonical,
        'underlying_key': underlying_key,
        'expiry': selected_expiry,
        'available_expiries': expiries,
        'as_of': None,
        'spot': spot,
        'put_call_ratio_oi': round(pcr, 4) if pcr is not None else None,
        'call_oi_total': call_oi,
        'put_oi_total': put_oi,
        'atm_strike': atm['strike'] if atm else None,
        'atm_call_ltp': atm['call']['ltp'] if atm else None,
        'atm_put_ltp': atm['put']['ltp'] if atm else None,
        'atm_straddle_premium': round(straddle, 2) if straddle is not None else None,
        'implied_move_percent_proxy': round(straddle / spot * 100, 2) if straddle is not None and spot else None,
        'max_pain_strike': max_pain,
        'top_call_oi': [{'strike': row['strike'], 'oi': row['call']['oi']} for row in top_call],
        'top_put_oi': [{'strike': row['strike'], 'oi': row['put']['oi']} for row in top_put],
        'chain': nearest,
        'front_month_future': future_snapshot,
        'methodology': {
            'expected_move': 'ATM call premium + ATM put premium, expressed as a spot percentage. This is a rough straddle-implied move proxy, not a statistical confidence interval.',
            'max_pain': 'Settlement strike minimizing aggregate intrinsic payout using the returned chain open interest; descriptive only.',
            'pcr': 'Total put open interest divided by total call open interest across returned strikes.',
            'futures': 'Front-expiry index future snapshot from Upstox. OI change is shown only when the provider supplies previous OI.',
        },
        'disclaimer': 'Exchange/provider data can be delayed, incomplete or revised. OI and PCR are positioning context, not participant identity or a directional guarantee. No order is placed.',
    }
    cache.set(cache_key, payload, timeout=15)
    return payload
