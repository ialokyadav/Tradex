import math
from datetime import date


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
        strike = _finite_number(leg.get('strike', 0) or 0, 'strike')
        premium = _finite_number(leg['premium'], 'premium')
        raw_quantity = _finite_number(leg['quantity'], 'quantity')
        if not raw_quantity.is_integer():
            raise ValueError('quantity must be a positive integer.')
        quantity = int(raw_quantity)
        if kind not in ('CE', 'PE', 'EQ') or side not in ('BUY', 'SELL') or (kind != 'EQ' and strike <= 0) or premium < 0 or quantity <= 0 or (kind == 'EQ' and premium <= 0):
            raise ValueError('Each leg requires CE/PE/EQ, BUY/SELL, valid strike for options, positive stock entry price and quantity.')
        intrinsic = expiry_spot if kind == 'EQ' else (max(0, expiry_spot - strike) if kind == 'CE' else max(0, strike - expiry_spot))
        leg_pnl = (intrinsic - premium) * quantity
        pnl += leg_pnl if side == 'BUY' else -leg_pnl
    return round(pnl, 2)


def calendar_diagonal_strategy_payoff(legs, spot_scenarios, target_date, risk_free_rate_percent=7, charges=0, valuation_date=None):
    """Mark multi-expiry option legs at a target date using intrinsic or BSM value."""
    from .greeks import black_scholes_greeks

    if not isinstance(legs, list) or not 2 <= len(legs) <= 4:
        raise ValueError('Provide between two and four option legs.')
    if not isinstance(spot_scenarios, list) or not 3 <= len(spot_scenarios) <= 101:
        raise ValueError('Provide between three and 101 spot scenarios.')
    valuation = date.fromisoformat(str(valuation_date)) if valuation_date else date.today()
    target = date.fromisoformat(str(target_date))
    if target <= valuation:
        raise ValueError('Target date must be after the valuation date.')
    rate_percent = _finite_number(risk_free_rate_percent, 'risk_free_rate_percent')
    if not -100 <= rate_percent <= 100:
        raise ValueError('risk_free_rate_percent must be between -100 and 100.')
    rate = rate_percent / 100
    total_charges = _finite_number(charges, 'charges')
    if total_charges < 0:
        raise ValueError('charges cannot be negative.')

    normalized_legs = []
    expiries = []
    for index, leg in enumerate(legs):
        if not isinstance(leg, dict):
            raise ValueError('Each leg must be an object.')
        try:
            expiry = date.fromisoformat(str(leg.get('expiry') or ''))
        except ValueError as exc:
            raise ValueError(f'Leg {index + 1} requires expiry in YYYY-MM-DD format.') from exc
        if expiry < valuation:
            raise ValueError(f'Leg {index + 1} expiry cannot be in the past.')
        kind = str(leg.get('option_type') or '').upper()
        side = str(leg.get('side') or '').upper()
        strike = _finite_number(leg.get('strike'), f'legs[{index}].strike')
        premium = _finite_number(leg.get('entry_premium'), f'legs[{index}].entry_premium')
        quantity_number = _finite_number(leg.get('quantity'), f'legs[{index}].quantity')
        iv_percent = _finite_number(leg.get('implied_volatility_percent'), f'legs[{index}].implied_volatility_percent')
        if kind not in ('CE', 'PE') or side not in ('BUY', 'SELL'):
            raise ValueError(f'Leg {index + 1} requires CE/PE and BUY/SELL.')
        if strike <= 0 or premium < 0 or quantity_number <= 0 or not quantity_number.is_integer():
            raise ValueError(f'Leg {index + 1} requires positive strike/quantity and non-negative entry premium; quantity must be an integer.')
        if iv_percent <= 0 or iv_percent > 500:
            raise ValueError(f'Leg {index + 1} implied volatility must be greater than 0 and at most 500 percent.')
        normalized_legs.append({
            'expiry': expiry,
            'option_type': kind,
            'side': side,
            'strike': strike,
            'entry_premium': premium,
            'quantity': int(quantity_number),
            'iv_percent': iv_percent,
            'volatility': iv_percent / 100,
        })
        expiries.append(expiry)
    if target > max(expiries):
        raise ValueError('Target date cannot be later than every option expiry.')

    spots = sorted(set(_finite_number(value, 'spot_scenario') for value in spot_scenarios))
    if len(spots) < 3 or any(value <= 0 for value in spots):
        raise ValueError('Spot scenarios must contain at least three distinct positive values.')

    scenarios = []
    for spot in spots:
        total_gross_pnl = 0.0
        leg_marks = []
        for index, leg in enumerate(normalized_legs):
            sign = 1 if leg['side'] == 'BUY' else -1
            if leg['expiry'] <= target:
                model_value = max(0.0, spot - leg['strike']) if leg['option_type'] == 'CE' else max(0.0, leg['strike'] - spot)
                method = 'INTRINSIC_AT_EXPIRY'
                remaining_days = 0
            else:
                remaining_days = (leg['expiry'] - target).days
                model = black_scholes_greeks(
                    spot=spot,
                    strike=leg['strike'],
                    days=remaining_days,
                    rate=rate,
                    volatility=leg['volatility'],
                    option_type=leg['option_type'],
                )
                model_value = model['theoretical_price']
                method = 'BLACK_SCHOLES_MARK_TO_MODEL'
            leg_pnl = sign * (model_value - leg['entry_premium']) * leg['quantity']
            total_gross_pnl += leg_pnl
            leg_marks.append({
                'leg': index + 1,
                'expiry': leg['expiry'].isoformat(),
                'option_type': leg['option_type'],
                'side': leg['side'],
                'strike': leg['strike'],
                'quantity': leg['quantity'],
                'entry_premium': round(leg['entry_premium'], 4),
                'implied_volatility_percent': leg['iv_percent'],
                'remaining_days': remaining_days,
                'valuation_method': method,
                'target_value': round(model_value, 4),
                'gross_pnl': round(leg_pnl, 2),
            })
        scenarios.append({
            'spot': round(spot, 4),
            'gross_pnl': round(total_gross_pnl, 2),
            'charges': round(total_charges, 2),
            'net_pnl_after_supplied_charges': round(total_gross_pnl - total_charges, 2),
            'legs': leg_marks,
        })

    best = max(scenarios, key=lambda item: item['gross_pnl'])
    worst = min(scenarios, key=lambda item: item['gross_pnl'])
    return {
        'status': 'AVAILABLE',
        'valuation_date': valuation.isoformat(),
        'target_date': target.isoformat(),
        'risk_free_rate_percent': rate_percent,
        'scenario_count': len(scenarios),
        'summary': {
            'best_tested_scenario': best,
            'worst_tested_scenario': worst,
            'maximum_gross_pnl_in_tested_range': best['gross_pnl'],
            'maximum_gross_loss_in_tested_range': worst['gross_pnl'],
            'charges_supplied': round(total_charges, 2),
        },
        'scenarios': scenarios,
        'limitations': [
            'Expired legs are valued at intrinsic value on the target date; unexpired legs are valued with Black-Scholes-Merton using each leg’s supplied IV held constant.',
            'This is a scenario mark-to-model, not a forecast, guaranteed exit price or broker margin calculation.',
            'Volatility skew/term-structure changes, dividends, early exercise, liquidity, bid/ask spread, market impact and unprovided transaction charges are not modeled.',
            'Results depend on user-supplied entry premiums, implied volatilities, target date and spot scenarios; no demo or synthetic market quotes are inserted.',
        ],
    }


STRATEGY_PRESETS = [
    {'id': 'covered_call', 'name': 'Covered Call', 'bias': 'Neutral to mildly bullish', 'risk': 'Stock downside; capped upside', 'legs': [{'type': 'EQ', 'side': 'BUY'}, {'type': 'CE', 'side': 'SELL', 'strike_offset': 1}]},
    {'id': 'protective_put', 'name': 'Protective Put', 'bias': 'Bullish with downside hedge', 'risk': 'Defined downside below put strike', 'legs': [{'type': 'EQ', 'side': 'BUY'}, {'type': 'PE', 'side': 'BUY', 'strike_offset': -1}]},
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
    """Calculate expiry max P/L and break-evens from validated option and equity legs.

    The curve is piecewise linear between option strikes. Above the highest strike,
    signed equity quantity plus net call quantity determines the terminal slope,
    correctly identifying covered calls, protective puts and naked short calls.
    Amounts are before charges, margin and execution costs.
    """
    if not isinstance(legs, list) or not legs or len(legs) > 8:
        raise ValueError('Provide between one and eight strategy legs.')

    normalized = []
    for leg in legs:
        kind = str(leg.get('type', '')).upper()
        side = str(leg.get('side', '')).upper()
        strike = _finite_number(leg.get('strike', 0) or 0, 'strike')
        premium = _finite_number(leg['premium'], 'premium')
        raw_quantity = _finite_number(leg['quantity'], 'quantity')
        if not raw_quantity.is_integer():
            raise ValueError('quantity must be a positive integer.')
        quantity = int(raw_quantity)
        if kind not in ('CE', 'PE', 'EQ') or side not in ('BUY', 'SELL'):
            raise ValueError('Each leg requires CE/PE/EQ and BUY/SELL.')
        if (kind != 'EQ' and strike <= 0) or premium < 0 or quantity <= 0 or (kind == 'EQ' and premium <= 0):
            raise ValueError('Option strikes and quantities must be positive; equity entry price must be positive; premium cannot be negative.')
        if kind == 'EQ':
            strike = 0.0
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
                spot if leg['type'] == 'EQ'
                else max(0.0, spot - leg['strike']) if leg['type'] == 'CE'
                else max(0.0, leg['strike'] - spot)
            )
            leg_pnl = (intrinsic - leg['premium']) * leg['quantity']
            total += leg_pnl if leg['side'] == 'BUY' else -leg_pnl
        return round(total, 2)

    points = [{'spot': spot, 'pnl': expiry_pnl(spot)} for spot in knots]
    pnl_values = [point['pnl'] for point in points]

    terminal_tail_slope = sum(
        leg['quantity'] * (1 if leg['side'] == 'BUY' else -1)
        for leg in normalized if leg['type'] in ('CE', 'EQ')
    )
    max_profit_unlimited = terminal_tail_slope > 0
    max_loss_unlimited = terminal_tail_slope < 0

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
    if terminal_tail_slope:
        tail_root = last['spot'] - last['pnl'] / terminal_tail_slope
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
        'net_call_tail_slope_per_spot_point': terminal_tail_slope,
        'net_equity_plus_call_tail_slope_per_spot_point': terminal_tail_slope,
        'risk_reward_ratio': risk_reward,
        'breakpoint_scenarios': points,
        'method': 'Exact expiry payoff at spot 0 and every strike; the payoff is piecewise linear between strikes. Tail risk is derived from net call quantity above the highest strike.',
        'limitations': 'Before brokerage, statutory charges, slippage, spread, margin, assignment and execution risk. Option exercise and settlement assumptions are simplified.',
    }
