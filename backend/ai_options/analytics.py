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
    {'id': 'put_butterfly', 'name': 'Put Butterfly', 'bias': 'Range-bound', 'risk': 'Limited', 'legs': [{'type': 'PE', 'side': 'BUY', 'strike_offset': 1}, {'type': 'PE', 'side': 'SELL', 'strike_offset': 0, 'ratio': 2}, {'type': 'PE', 'side': 'BUY', 'strike_offset': -1}]},
    {'id': 'iron_butterfly', 'name': 'Iron Butterfly', 'bias': 'Range-bound', 'risk': 'Defined', 'legs': [{'type': 'PE', 'side': 'BUY', 'strike_offset': -1}, {'type': 'PE', 'side': 'SELL', 'strike_offset': 0}, {'type': 'CE', 'side': 'SELL', 'strike_offset': 0}, {'type': 'CE', 'side': 'BUY', 'strike_offset': 1}]},
    {'id': 'short_call', 'name': 'Short Call', 'bias': 'Bearish to neutral', 'risk': 'Unlimited upside risk', 'legs': [{'type': 'CE', 'side': 'SELL', 'strike_offset': 0}]},
    {'id': 'short_put', 'name': 'Short Put', 'bias': 'Bullish to neutral', 'risk': 'Large downside risk, bounded at zero', 'legs': [{'type': 'PE', 'side': 'SELL', 'strike_offset': 0}]},
    {'id': 'short_straddle', 'name': 'Short Straddle', 'bias': 'Range-bound / short volatility', 'risk': 'Unlimited upside risk', 'legs': [{'type': 'CE', 'side': 'SELL', 'strike_offset': 0}, {'type': 'PE', 'side': 'SELL', 'strike_offset': 0}]},
    {'id': 'short_strangle', 'name': 'Short Strangle', 'bias': 'Range-bound / short volatility', 'risk': 'Unlimited upside risk', 'legs': [{'type': 'PE', 'side': 'SELL', 'strike_offset': -1}, {'type': 'CE', 'side': 'SELL', 'strike_offset': 1}]},
    {'id': 'call_ratio_backspread', 'name': 'Call Ratio Backspread', 'bias': 'Strongly bullish / volatility expansion', 'risk': 'Defined middle-range risk', 'legs': [{'type': 'CE', 'side': 'SELL', 'strike_offset': 0}, {'type': 'CE', 'side': 'BUY', 'strike_offset': 1, 'ratio': 2}]},
    {'id': 'put_ratio_backspread', 'name': 'Put Ratio Backspread', 'bias': 'Strongly bearish / volatility expansion', 'risk': 'Defined middle-range risk', 'legs': [{'type': 'PE', 'side': 'SELL', 'strike_offset': 0}, {'type': 'PE', 'side': 'BUY', 'strike_offset': -1, 'ratio': 2}]},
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



def strategy_risk_profile(legs):
    """Calculate expiry max P/L and break-evens from validated option legs.

    The curve is piecewise linear between strikes. Above the highest strike,
    only net call quantity contributes to the terminal slope. Naked short calls
    therefore have explicitly unlimited loss; net long calls have unlimited
    upside. Amounts are before charges, margin and execution costs.
    """
    if not isinstance(legs, list) or not legs or len(legs) > 8:
        raise ValueError('Provide between one and eight strategy legs.')

    normalized = []
    for leg in legs:
        kind = str(leg.get('type', '')).upper()
        side = str(leg.get('side', '')).upper()
        strike = _finite_number(leg['strike'], 'strike')
        premium = _finite_number(leg['premium'], 'premium')
        raw_quantity = _finite_number(leg['quantity'], 'quantity')
        if not raw_quantity.is_integer():
            raise ValueError('quantity must be a positive integer.')
        quantity = int(raw_quantity)
        if kind not in ('CE', 'PE') or side not in ('BUY', 'SELL'):
            raise ValueError('Each leg requires valid CE/PE and BUY/SELL.')
        if strike <= 0 or premium < 0 or quantity <= 0:
            raise ValueError('Strike and quantity must be positive; premium cannot be negative.')
        normalized.append({
            'type': kind,
            'side': side,
            'strike': strike,
            'premium': premium,
            'quantity': quantity,
        })

    knots = sorted({0.0, *[leg['strike'] for leg in normalized]})
    def expiry_pnl(spot):
        total = 0.0
        for leg in normalized:
            intrinsic = (
                max(0.0, spot - leg['strike'])
                if leg['type'] == 'CE'
                else max(0.0, leg['strike'] - spot)
            )
            leg_pnl = (intrinsic - leg['premium']) * leg['quantity']
            total += leg_pnl if leg['side'] == 'BUY' else -leg_pnl
        return round(total, 2)

    points = [{'spot': spot, 'pnl': expiry_pnl(spot)} for spot in knots]
    pnl_values = [point['pnl'] for point in points]

    call_tail_slope = sum(
        leg['quantity'] * (1 if leg['side'] == 'BUY' else -1)
        for leg in normalized if leg['type'] == 'CE'
    )
    max_profit_unlimited = call_tail_slope > 0
    max_loss_unlimited = call_tail_slope < 0

    maximum_pnl = max(pnl_values)
    minimum_pnl = min(pnl_values)
    maximum_profit = None if max_profit_unlimited else round(max(0.0, maximum_pnl), 2)
    maximum_loss = None if max_loss_unlimited else round(max(0.0, -minimum_pnl), 2)

    breakevens = []
    def add_breakeven(value):
        if value < -1e-8 or not math.isfinite(value):
            return
        value = round(max(0.0, value), 6)
        if not any(abs(existing - value) < 1e-5 for existing in breakevens):
            breakevens.append(value)

    for point in points:
        if abs(point['pnl']) < 1e-8:
            add_breakeven(point['spot'])

    for left, right in zip(points, points[1:]):
        left_pnl, right_pnl = left['pnl'], right['pnl']
        if left_pnl * right_pnl < 0:
            root = left['spot'] + (
                -left_pnl * (right['spot'] - left['spot'])
                / (right_pnl - left_pnl)
            )
            add_breakeven(root)

    last = points[-1]
    if call_tail_slope:
        tail_root = last['spot'] - last['pnl'] / call_tail_slope
        if tail_root >= last['spot'] - 1e-8 and abs(last['pnl']) > 1e-8:
            add_breakeven(tail_root)

    breakevens.sort()
    risk_amount = maximum_loss
    reward_amount = maximum_profit
    risk_reward = (
        round(reward_amount / risk_amount, 4)
        if reward_amount is not None and risk_amount not in (None, 0)
        else None
    )
    return {
        'maximum_profit': maximum_profit,
        'maximum_loss': maximum_loss,
        'max_profit_unlimited': max_profit_unlimited,
        'max_loss_unlimited': max_loss_unlimited,
        'breakeven_points': breakevens,
        'net_call_tail_slope_per_spot_point': call_tail_slope,
        'risk_reward_ratio': risk_reward,
        'breakpoint_scenarios': points,
        'method': 'Exact expiry payoff at spot 0 and every strike; the payoff is piecewise linear between strikes. Tail risk is derived from net call quantity above the highest strike.',
        'limitations': 'Before brokerage, statutory charges, slippage, spread, margin, assignment and execution risk. Option exercise and settlement assumptions are simplified.',
    }
