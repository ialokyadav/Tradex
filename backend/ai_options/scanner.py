import math


def _number(value):
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def scan_option_chain(payload, scan_type='all', min_oi=0, min_volume=0,
                      max_spread_percent=5.0, max_quote_age_seconds=60,
                      limit=30, max_atm_distance_percent=1.5, min_iv=20,
                      max_iv=15, min_volume_oi_ratio=0.5, min_score=0,
                      activity_weight=12, oi_change_weight=0.5, iv_bonus=10,
                      spread_base_bonus=15, spread_penalty=3):
    """Rank only broker-returned contracts with fresh, valid two-sided quotes.

    Scores are transparent screening heuristics, not probabilities or trade calls.
    """
    allowed = {'all', 'call_momentum', 'put_momentum', 'high_activity',
               'oi_build_up', 'volatility', 'near_atm', 'high_iv', 'low_iv',
               'oi_unwinding', 'volume_surge'}
    if scan_type not in allowed:
        raise ValueError('Unsupported scan_type.')
    min_oi = _number(min_oi)
    min_volume = _number(min_volume)
    max_spread_percent = _number(max_spread_percent)
    max_quote_age_seconds = _number(max_quote_age_seconds)
    max_atm_distance_percent = _number(max_atm_distance_percent)
    min_iv = _number(min_iv)
    max_iv = _number(max_iv)
    min_volume_oi_ratio = _number(min_volume_oi_ratio)
    min_score = _number(min_score)
    activity_weight = _number(activity_weight)
    oi_change_weight = _number(oi_change_weight)
    iv_bonus = _number(iv_bonus)
    spread_base_bonus = _number(spread_base_bonus)
    spread_penalty = _number(spread_penalty)
    if None in (min_oi, min_volume, max_spread_percent, max_quote_age_seconds,
                max_atm_distance_percent, min_iv, max_iv, min_volume_oi_ratio,
                min_score, activity_weight, oi_change_weight, iv_bonus,
                spread_base_bonus, spread_penalty):
        raise ValueError('Scanner thresholds must be finite numbers.')
    if (min_oi < 0 or min_volume < 0 or max_spread_percent <= 0 or max_quote_age_seconds <= 0
            or max_atm_distance_percent <= 0 or min_iv < 0 or max_iv < 0
            or min_volume_oi_ratio < 0 or min_score < 0
            or min(activity_weight, oi_change_weight, iv_bonus, spread_base_bonus, spread_penalty) < 0):
        raise ValueError('Scanner thresholds and ranking weights must be non-negative; spread, quote age and ATM distance must be positive.')
    if isinstance(limit, bool):
        raise ValueError('limit must be an integer.')
    try:
        limit = int(limit)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('limit must be an integer.') from exc
    if not 1 <= limit <= 100:
        raise ValueError('limit must be between 1 and 100.')

    spot = _number(payload.get('spot'))
    if scan_type == 'near_atm' and payload.get('chain') and (spot is None or spot <= 0):
        raise ValueError('near_atm scan requires a valid provider-returned NIFTY spot price.')

    results = []
    rejected = {'missing_quote': 0, 'stale_quote': 0, 'invalid_market': 0,
                'below_liquidity': 0, 'spread': 0}
    for row in payload.get('chain') or []:
        strike = _number(row.get('strike'))
        if strike is None or strike <= 0:
            continue
        for kind, option_type in (('call', 'CE'), ('put', 'PE')):
            leg = row.get(kind) or {}
            instrument_key = leg.get('instrument_key')
            bid, ask = _number(leg.get('bid')), _number(leg.get('ask'))
            age = _number(leg.get('quote_age_seconds'))
            oi, volume = _number(leg.get('oi')), _number(leg.get('volume'))
            if not instrument_key or bid is None or ask is None:
                rejected['missing_quote'] += 1
                continue
            if leg.get('quote_status') != 'FRESH' or age is None or age < -5 or age > max_quote_age_seconds:
                rejected['stale_quote'] += 1
                continue
            if bid <= 0 or ask < bid or ask <= 0:
                rejected['invalid_market'] += 1
                continue
            if oi is None or volume is None or oi < min_oi or volume < min_volume:
                rejected['below_liquidity'] += 1
                continue
            mid = (bid + ask) / 2
            spread_pct = ((ask - bid) / mid) * 100 if mid > 0 else None
            if spread_pct is None or spread_pct > max_spread_percent:
                rejected['spread'] += 1
                continue

            oi_change = _number(leg.get('change_oi'))
            if oi_change is None and oi is not None:
                previous_oi = _number(leg.get('prev_oi'))
                if previous_oi is not None:
                    oi_change = oi - previous_oi
            iv = _number(leg.get('iv'))
            delta = _number(leg.get('delta'))
            score = 0.0
            reasons = []
            if volume > 0 and oi > 0:
                activity = min(25.0, math.log1p(volume / max(oi, 1)) * activity_weight)
                score += activity
                reasons.append('Volume relative to open interest')
            if oi_change is not None and oi > 0:
                change_pct = oi_change / max(oi - oi_change, 1) * 100
                score += max(-20.0, min(20.0, change_pct * oi_change_weight))
                reasons.append('Reported change in open interest')
            else:
                change_pct = None
            if iv is not None and iv > 0:
                score += iv_bonus
                reasons.append('Implied volatility available')
            score += max(0.0, spread_base_bonus - spread_pct * spread_penalty)
            reasons.append('Tight two-sided spread')
            if scan_type == 'call_momentum' and option_type != 'CE':
                continue
            if scan_type == 'put_momentum' and option_type != 'PE':
                continue
            if scan_type == 'oi_build_up' and (change_pct is None or change_pct <= 0):
                continue
            if scan_type == 'volatility' and iv is None:
                continue
            if scan_type == 'near_atm' and abs(strike - spot) / spot * 100 > max_atm_distance_percent:
                continue
            if scan_type == 'high_iv' and (iv is None or iv < min_iv):
                continue
            if scan_type == 'low_iv' and (iv is None or iv > max_iv):
                continue
            if scan_type == 'oi_unwinding' and (change_pct is None or change_pct >= 0):
                continue
            if scan_type == 'volume_surge' and volume / max(oi, 1) < min_volume_oi_ratio:
                continue
            if score < min_score:
                continue
            results.append({
                'instrument_key': str(instrument_key), 'option_type': option_type,
                'strike': strike, 'expiry': payload.get('expiry'),
                'bid': bid, 'ask': ask, 'mid': round(mid, 4),
                'spread_percent': round(spread_pct, 4),
                'quote_age_seconds': round(age, 3), 'quote_timestamp': leg.get('quote_timestamp'),
                'volume': volume, 'open_interest': oi, 'change_oi': oi_change,
                'oi_change_percent': round(change_pct, 4) if change_pct is not None else None,
                'iv': iv, 'delta': delta, 'score': round(score, 3),
                'reasons': reasons,
            })
    results.sort(key=lambda item: (-item['score'], item['spread_percent'], -item['volume']))
    return {
        'source': payload.get('source'), 'underlying': payload.get('underlying', 'NIFTY'),
        'expiry': payload.get('expiry'), 'spot': payload.get('spot'),
        'scan_type': scan_type, 'count': min(limit, len(results)),
        'results': results[:limit], 'rejected_contracts': rejected,
        'method': 'Transparent heuristic ranking of actual provider-returned CE/PE contracts. Results require a fresh two-sided quote, positive bid, non-crossed ask, OI/volume thresholds and spread ceiling. Ranking weights are user-configurable screening heuristics.',
        'disclaimer': 'A scanner rank is not a probability, prediction, recommendation or execution signal. Verify live liquidity, contract specifications, Greeks, risk and broker entitlements independently. No market values are synthesized.',
    }
