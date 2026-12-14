import math


def _finite_number(value, field):
    if isinstance(value, bool):
        raise ValueError(f'{field} must be a finite number.')
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f'{field} must be a finite number.') from exc
    if not math.isfinite(number):
        raise ValueError(f'{field} must be a finite number.')
    return number


def option_analytics(chain):
    rows = chain.get('chain', [])
    calls = [row for row in rows if row.get('call', {}).get('oi') is not None]
    puts = [row for row in rows if row.get('put', {}).get('oi') is not None]
    total_call = sum(row['call']['oi'] for row in calls)
    total_put = sum(row['put']['oi'] for row in puts)
    pain = []
    for candidate in rows:
        settlement = candidate['strike']
        payout = sum(
            max(0, settlement - row['strike']) * (row['call'].get('oi') or 0)
            + max(0, row['strike'] - settlement) * (row['put'].get('oi') or 0)
            for row in rows
        )
        pain.append((payout, settlement))
    return {
        'pcr': round(total_put / total_call, 4) if total_call else None,
        'max_pain': min(pain)[1] if pain else None,
        'call_oi_total': total_call,
        'put_oi_total': total_put,
        'highest_call_oi_strike': max(calls, key=lambda row: row['call']['oi'])['strike'] if calls else None,
        'highest_put_oi_strike': max(puts, key=lambda row: row['put']['oi'])['strike'] if puts else None,
    }


def strategy_payoff(legs, expiry_spot):
    if not isinstance(legs, list) or not legs or len(legs) > 8:
        raise ValueError('Provide between one and eight strategy legs.')
    expiry_spot = _finite_number(expiry_spot, 'expiry_spot')
    if expiry_spot <= 0:
        raise ValueError('Expiry spot must be positive.')
    pnl = 0.0
    for leg in legs:
        kind, side = str(leg.get('type', '')).upper(), str(leg.get('side', '')).upper()
        strike = _finite_number(leg['strike'], 'strike')
        premium = _finite_number(leg['premium'], 'premium')
        raw_quantity = _finite_number(leg['quantity'], 'quantity')
        if not raw_quantity.is_integer():
            raise ValueError('quantity must be a positive integer.')
        quantity = int(raw_quantity)
        if kind not in ('CE', 'PE') or side not in ('BUY', 'SELL') or strike <= 0 or premium < 0 or quantity <= 0:
            raise ValueError('Each leg requires valid CE/PE, BUY/SELL, strike, premium and quantity.')
        intrinsic = max(0, expiry_spot - strike) if kind == 'CE' else max(0, strike - expiry_spot)
        leg_pnl = (intrinsic - premium) * quantity
        pnl += leg_pnl if side == 'BUY' else -leg_pnl
    return round(pnl, 2)


STRATEGY_PRESETS = [
    {'id': 'long_call', 'name': 'Long Call', 'bias': 'Bullish', 'risk': 'Limited', 'legs': [{'type': 'CE', 'side': 'BUY', 'strike_offset': 0}]},
    {'id': 'long_put', 'name': 'Long Put', 'bias': 'Bearish', 'risk': 'Limited', 'legs': [{'type': 'PE', 'side': 'BUY', 'strike_offset': 0}]},
    {'id': 'bull_call_spread', 'name': 'Bull Call Spread', 'bias': 'Moderately bullish', 'risk': 'Limited', 'legs': [{'type': 'CE', 'side': 'BUY', 'strike_offset': 0}, {'type': 'CE', 'side': 'SELL', 'strike_offset': 1}]},
    {'id': 'bear_put_spread', 'name': 'Bear Put Spread', 'bias': 'Moderately bearish', 'risk': 'Limited', 'legs': [{'type': 'PE', 'side': 'BUY', 'strike_offset': 0}, {'type': 'PE', 'side': 'SELL', 'strike_offset': -1}]},
    {'id': 'bull_put_credit', 'name': 'Bull Put Credit Spread', 'bias': 'Neutral to bullish', 'risk': 'Defined', 'legs': [{'type': 'PE', 'side': 'SELL', 'strike_offset': 0}, {'type': 'PE', 'side': 'BUY', 'strike_offset': -1}]},
    {'id': 'bear_call_credit', 'name': 'Bear Call Credit Spread', 'bias': 'Neutral to bearish', 'risk': 'Defined', 'legs': [{'type': 'CE', 'side': 'SELL', 'strike_offset': 0}, {'type': 'CE', 'side': 'BUY', 'strike_offset': 1}]},
    {'id': 'long_straddle', 'name': 'Long Straddle', 'bias': 'High volatility', 'risk': 'Limited', 'legs': [{'type': 'CE', 'side': 'BUY', 'strike_offset': 0}, {'type': 'PE', 'side': 'BUY', 'strike_offset': 0}]},
    {'id': 'long_strangle', 'name': 'Long Strangle', 'bias': 'High volatility', 'risk': 'Limited', 'legs': [{'type': 'PE', 'side': 'BUY', 'strike_offset': -1}, {'type': 'CE', 'side': 'BUY', 'strike_offset': 1}]},
    {'id': 'iron_condor', 'name': 'Iron Condor', 'bias': 'Range-bound', 'risk': 'Defined', 'legs': [{'type': 'PE', 'side': 'BUY', 'strike_offset': -2}, {'type': 'PE', 'side': 'SELL', 'strike_offset': -1}, {'type': 'CE', 'side': 'SELL', 'strike_offset': 1}, {'type': 'CE', 'side': 'BUY', 'strike_offset': 2}]},
    {'id': 'call_butterfly', 'name': 'Call Butterfly', 'bias': 'Range-bound', 'risk': 'Limited', 'legs': [{'type': 'CE', 'side': 'BUY', 'strike_offset': -1}, {'type': 'CE', 'side': 'SELL', 'strike_offset': 0, 'ratio': 2}, {'type': 'CE', 'side': 'BUY', 'strike_offset': 1}]},
]


def calculate_option_charges(legs, schedule):
    """Calculate costs using user-supplied broker/exchange rates; no rate schedule is guessed."""
    if not isinstance(legs, list) or not legs or len(legs) > 8:
        raise ValueError('Provide between one and eight strategy legs.')

    keys = (
        'brokerage_per_order',
        'exchange_transaction_percent',
        'stt_percent',
        'gst_percent',
        'sebi_per_crore',
        'stamp_duty_percent',
    )
    rates = {key: _finite_number(schedule.get(key, 0) or 0, key) for key in keys}
    if any(value < 0 for value in rates.values()):
        raise ValueError('Charge rates cannot be negative.')

    buy_turnover = 0.0
    sell_turnover = 0.0
    for leg in legs:
        side = str(leg.get('side', '')).upper()
        premium = _finite_number(leg['premium'], 'premium')
        raw_quantity = _finite_number(leg['quantity'], 'quantity')
        if not raw_quantity.is_integer():
            raise ValueError('quantity must be a positive integer.')
        quantity = int(raw_quantity)
        if side not in ('BUY', 'SELL') or premium < 0 or quantity <= 0:
            raise ValueError('Each leg requires BUY/SELL, a non-negative premium and positive quantity.')
        turnover = premium * quantity
        if side == 'BUY':
            buy_turnover += turnover
        else:
            sell_turnover += turnover

    total_turnover = buy_turnover + sell_turnover
    brokerage = rates['brokerage_per_order'] * len(legs)
    exchange = total_turnover * rates['exchange_transaction_percent'] / 100
    stt = sell_turnover * rates['stt_percent'] / 100
    stamp = buy_turnover * rates['stamp_duty_percent'] / 100
    sebi = total_turnover * rates['sebi_per_crore'] / 10_000_000
    gst = (brokerage + exchange + sebi) * rates['gst_percent'] / 100
    total = brokerage + exchange + stt + stamp + sebi + gst

    return {
        'buy_premium_turnover': round(buy_turnover, 2),
        'sell_premium_turnover': round(sell_turnover, 2),
        'total_premium_turnover': round(total_turnover, 2),
        'brokerage': round(brokerage, 2),
        'exchange_transaction_charges': round(exchange, 2),
        'stt_estimate': round(stt, 2),
        'stamp_duty_estimate': round(stamp, 2),
        'sebi_charges_estimate': round(sebi, 2),
        'gst_estimate': round(gst, 2),
        'total_estimated_charges': round(total, 2),
        'rate_schedule': rates,
        'disclaimer': 'Illustrative calculator only. Enter the current schedule for your broker, segment and trade date; confirm statutory rates and rounding with your broker before trading.',
    }
