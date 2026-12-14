def option_analytics(chain):
    rows = chain.get('chain', [])
    calls = [r for r in rows if r.get('call', {}).get('oi') is not None]
    puts = [r for r in rows if r.get('put', {}).get('oi') is not None]
    total_call = sum(r['call']['oi'] for r in calls)
    total_put = sum(r['put']['oi'] for r in puts)
    pain = []
    for candidate in rows:
        settlement = candidate['strike']
        payout = sum(max(0, settlement-r['strike'])*(r['call'].get('oi') or 0) + max(0, r['strike']-settlement)*(r['put'].get('oi') or 0) for r in rows)
        pain.append((payout, settlement))
    return {'pcr': round(total_put/total_call, 4) if total_call else None, 'max_pain': min(pain)[1] if pain else None, 'call_oi_total': total_call, 'put_oi_total': total_put, 'highest_call_oi_strike': max(calls, key=lambda r:r['call']['oi'])['strike'] if calls else None, 'highest_put_oi_strike': max(puts, key=lambda r:r['put']['oi'])['strike'] if puts else None}

def strategy_payoff(legs, expiry_spot):
    if not isinstance(legs, list) or not legs or len(legs) > 8:
        raise ValueError('Provide between one and eight strategy legs.')
    pnl = 0.0
    for leg in legs:
        kind, side = str(leg.get('type', '')).upper(), str(leg.get('side', '')).upper()
        strike, premium, quantity = float(leg['strike']), float(leg['premium']), int(leg['quantity'])
        if kind not in ('CE', 'PE') or side not in ('BUY', 'SELL') or strike <= 0 or premium < 0 or quantity <= 0:
            raise ValueError('Each leg requires valid CE/PE, BUY/SELL, strike, premium and quantity.')
        intrinsic = max(0, expiry_spot-strike) if kind == 'CE' else max(0, strike-expiry_spot)
        leg_pnl = (intrinsic-premium)*quantity
        pnl += leg_pnl if side == 'BUY' else -leg_pnl
    return round(pnl, 2)
