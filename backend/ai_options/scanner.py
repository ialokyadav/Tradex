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
                      limit=30):
    """Rank only broker-returned contracts with fresh, valid two-sided quotes.

    Scores are transparent screening heuristics, not probabilities or trade calls.
    """
    allowed = {'all', 'call_momentum', 'put_momentum', 'high_activity',
               'oi_build_up', 'volatility'}
    if scan_type not in allowed:
        raise ValueError('Unsupported scan_type.')
    min_oi = _number(min_oi)
    min_volume = _number(min_volume)
    max_spread_percent = _number(max_spread_percent)
    max_quote_age_seconds = _number(max_quote_age_seconds)
    if None in (min_oi, min_volume, max_spread_percent, max_quote_age_seconds):
        raise ValueError('Scanner thresholds must be finite numbers.')
    if min_oi < 0 or min_volume < 0 or max_spread_percent <= 0 or max_quote_age_seconds <= 0:
        raise ValueError('Scanner thresholds must be non-negative; spread and quote age must be positive.')
    if isinstance(limit, bool):
        raise ValueError('limit must be an integer.')
    try:
        limit = int(limit)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('limit must be an integer.') from exc
    if not 1 <= limit <= 100:
        raise ValueError('limit must be between 1 and 100.')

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

            oi_change = _number(leg.get('change_oi'))\n            if oi_change is None and oi is not None:\n                previous_oi = _number(leg.get('prev_oi'))\n                if previous_oi is not None:\n                    oi_change = oi - previous_oi
            iv = _number(leg.get('iv'))
            delta = _number(leg.get('delta'))
            score = 0.0
            reasons = []
            if volume > 0 and oi > 0:
                activity = min(25.0, math.log1p(volume / max(oi, 1)) * 12)
                score += activity
                reasons.append('Volume relative to open interest')
            if oi_change is not None and oi > 0:
                change_pct = oi_change / max(oi - oi_change, 1) * 100
                score += max(-20.0, min(20.0, change_pct * 0.5))
                reasons.append('Reported change in open interest')
            else:
                change_pct = None
            if iv is not None and iv > 0:
                score += 10.0
                reasons.append('Implied volatility available')
            score += max(0.0, 15.0 - spread_pct * 3.0)
            reasons.append('Tight two-sided spread')
            if scan_type == 'call_momentum' and option_type != 'CE':
                continue
            if scan_type == 'put_momentum' and option_type != 'PE':
                continue
            if scan_type == 'oi_build_up' and (change_pct is None or change_pct <= 0):
                continue
            if scan_type == 'volatility' and iv is None:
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
        'method': 'Transparent heuristic ranking of actual provider-returned CE/PE contracts. Every result requires a fresh two-sided quote, positive bid, non-crossed ask, OI/volume thresholds and spread ceiling.',
        'disclaimer': 'A scanner rank is not a probability, prediction, recommendation or execution signal. Verify live liquidity, contract specifications, Greeks, risk and broker entitlements independently. No market values are synthesized.',
    }
