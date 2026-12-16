import math
import os
from datetime import datetime, timezone

from .analytics import option_analytics
from .ml import predict, shap_explanation


def _limit(name, default, minimum=0.0):
    try:
        value = float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        value = float(default)
    if not math.isfinite(value) or value < minimum:
        return float(default)
    return value


def _contract_quality(leg):
    """Fail closed unless quote age, Greeks, spread, displayed depth and OI are usable."""
    limits = {
        'max_spread_percent': _limit('TRADEX_OPTIONS_MAX_SPREAD_PERCENT', 5.0, 0.1),
        'max_quote_age_seconds': _limit('TRADEX_OPTIONS_MAX_QUOTE_AGE_SECONDS', 60.0, 1.0),
        'minimum_open_interest': _limit('TRADEX_OPTIONS_MIN_OPEN_INTEREST', 1000, 0),
        'minimum_volume': _limit('TRADEX_OPTIONS_MIN_VOLUME', 100, 0),
        'minimum_bid_quantity': _limit('TRADEX_OPTIONS_MIN_BID_QUANTITY', 1, 0),
        'minimum_ask_quantity': _limit('TRADEX_OPTIONS_MIN_ASK_QUANTITY', 1, 0),
    }

    def number(key):
        try:
            value = float(leg.get(key))
        except (TypeError, ValueError, OverflowError):
            return None
        return value if math.isfinite(value) else None

    bid, ask = number('bid'), number('ask')
    bid_qty, ask_qty = number('bid_qty'), number('ask_qty')
    volume, open_interest = number('volume'), number('oi')
    iv, delta = number('iv'), number('delta')
    gamma, theta, vega = number('gamma'), number('theta'), number('vega')
    reasons = []

    if bid is None or ask is None:
        reasons.append('Timestamped two-sided bid and ask prices are not both available.')
    elif bid <= 0 or ask <= 0:
        reasons.append('Bid and ask prices must both be positive.')
    elif ask < bid:
        reasons.append('The option quote is crossed (ask below bid).')

    timestamp_text = leg.get('quote_timestamp')
    quote_timestamp = None
    if timestamp_text:
        try:
            quote_timestamp = datetime.fromisoformat(str(timestamp_text).replace('Z', '+00:00'))
            if quote_timestamp.tzinfo is None:
                quote_timestamp = quote_timestamp.replace(tzinfo=timezone.utc)
            quote_timestamp = quote_timestamp.astimezone(timezone.utc)
        except (TypeError, ValueError, OverflowError):
            quote_timestamp = None

    quote_age_seconds = None
    quote_timestamp_status = 'UNVERIFIABLE'
    if quote_timestamp is None:
        reasons.append('A timestamped exchange quote snapshot is unavailable; untimestamped option-chain prices are not eligible.')
    else:
        quote_age_seconds = (datetime.now(timezone.utc) - quote_timestamp).total_seconds()
        if quote_age_seconds < -5:
            quote_timestamp_status = 'FUTURE_TIMESTAMP'
            reasons.append('Quote timestamp is more than five seconds in the future; check server clock synchronization.')
        elif quote_age_seconds > limits['max_quote_age_seconds']:
            quote_timestamp_status = 'STALE'
            reasons.append(
                f'Quote snapshot is {quote_age_seconds:.1f}s old; the configured maximum is '
                f'{limits["max_quote_age_seconds"]:.1f}s.'
            )
        else:
            quote_timestamp_status = 'FRESH'

    spread_percent = None
    if bid is not None and ask is not None and bid > 0 and ask >= bid:
        midpoint = (bid + ask) / 2
        spread_percent = ((ask - bid) / midpoint) * 100 if midpoint > 0 else None
        if spread_percent is not None and spread_percent > limits['max_spread_percent']:
            reasons.append(
                f'Spread {spread_percent:.2f}% exceeds the configured '
                f'{limits["max_spread_percent"]:.2f}% maximum.'
            )

    if bid_qty is None or bid_qty < limits['minimum_bid_quantity']:
        reasons.append('Bid depth is missing or below the configured minimum.')
    if ask_qty is None or ask_qty < limits['minimum_ask_quantity']:
        reasons.append('Ask depth is missing or below the configured minimum.')
    if volume is None or volume < limits['minimum_volume']:
        reasons.append('Traded volume is missing or below the configured minimum.')
    if open_interest is None or open_interest < limits['minimum_open_interest']:
        reasons.append('Open interest is missing or below the configured minimum.')

    if iv is None or iv <= 0 or iv > 1000:
        reasons.append('Implied volatility is missing or outside the supported positive range.')
    if delta is None or not -1.0 <= delta <= 1.0:
        reasons.append('Delta is missing or outside the valid option sensitivity range [-1, 1].')
    if gamma is None or gamma < 0:
        reasons.append('Gamma is missing or negative.')
    if theta is None:
        reasons.append('Theta is unavailable.')
    if vega is None or vega < 0:
        reasons.append('Vega is missing or negative.')

    return {
        'eligible': not reasons,
        'bid': bid,
        'ask': ask,
        'bid_quantity': bid_qty,
        'ask_quantity': ask_qty,
        'volume': volume,
        'open_interest': open_interest,
        'iv': iv,
        'delta': delta,
        'gamma': gamma,
        'theta': theta,
        'vega': vega,
        'quote_timestamp': quote_timestamp.isoformat() if quote_timestamp else None,
        'quote_age_seconds': round(quote_age_seconds, 3) if quote_age_seconds is not None else None,
        'quote_timestamp_status': quote_timestamp_status,
        'spread_percent': round(spread_percent, 4) if spread_percent is not None else None,
        'limits': limits,
        'rejection_reasons': reasons,
    }


def _no_trade(status, reason, model, analytics=None, explanations=None, liquidity=None):
    return {
        'signal': 'NO TRADE',
        'status': status,
        'reason': reason,
        'option': None,
        'entry': None,
        'stop_loss': None,
        'targets': [],
        'explanations': explanations or [],
        'model': model,
        'analytics': analytics,
        'liquidity': liquidity,
        'execution': 'DISABLED_RECOMMENDATION_ONLY',
    }


def build_recommendation(candles, chain, provider_name='upstox', interval='15min'):
    model = predict(candles, provider_name, interval)
    if not model.get('available'):
        return _no_trade(
            'MODEL_UNAVAILABLE',
            model.get('reason'),
            model,
        )

    analytics = option_analytics(chain)
    bull, bear = model['bullish_score'], model['bearish_score']
    if max(bull, bear) < 0.58 or abs(bull - bear) < 0.12:
        return _no_trade(
            'LOW_CONVICTION',
            'Directional model scores do not clear configured confidence and separation thresholds. Scores are not calibrated probabilities.',
            model,
            analytics,
            ['Abstention rule prevented a directional recommendation.'],
        )

    side = 'CE' if bull > bear else 'PE'
    candidates = []
    rejected = []
    for row in chain.get('chain', []):
        try:
            strike = float(row.get('strike'))
        except (TypeError, ValueError, OverflowError):
            continue
        leg = row.get('call' if side == 'CE' else 'put') or {}
        if not leg.get('instrument_key'):
            continue
        quality = _contract_quality(leg)
        quality['strike'] = strike
        quality['instrument_key'] = leg.get('instrument_key')
        if not quality['eligible']:
            rejected.append(quality)
            continue
        candidates.append((
            abs(strike - float(chain['atm_strike'])),
            quality['spread_percent'],
            -min(quality['bid_quantity'], quality['ask_quantity']),
            strike,
            leg,
            quality,
        ))

    if not candidates:
        reasons = []
        for item in rejected:
            reasons.extend(item['rejection_reasons'])
        unique_reasons = list(dict.fromkeys(reasons))
        if not unique_reasons:
            unique_reasons = ['No broker-returned CE/PE contract with a valid instrument key was available.']
        return _no_trade(
            'INSUFFICIENT_LIQUIDITY',
            'No contract passed the two-sided quote, spread, displayed depth, volume and open-interest safeguards.',
            model,
            analytics,
            ['The liquidity gate forced NO TRADE.', *unique_reasons[:6]],
            {
                'eligible_contracts': 0,
                'rejected_contracts': len(rejected),
                'rejection_reasons': unique_reasons[:10],
                'limits': _contract_quality({}).get('limits'),
            },
        )

    _, _, _, strike, contract, quality = min(candidates, key=lambda item: item[:3])
    entry = quality['ask']
    stop = round(entry * 0.75, 2)
    risk = round(entry - stop, 2)
    explanation = [
        f'XGBoost directional scores: bullish {bull:.1%}, bearish {bear:.1%}, neutral {model["neutral_score"]:.1%}; these are uncalibrated model scores.',
        f'PCR {analytics.get("pcr")} and max-pain strike {analytics.get("max_pain")} are context only, not standalone triggers.',
        f'Nearest ATM {side} selected at strike {strike}; entry uses the provider-returned ask, not LTP.',
        f'Bid/ask spread is {quality["spread_percent"]:.2f}% with displayed bid/ask depth {quality["bid_quantity"]:g}/{quality["ask_quantity"]:g}; volume {quality["volume"]:g}, OI {quality["open_interest"]:g}.',
        f'Quote snapshot age is {quality["quote_age_seconds"]:.1f}s from Upstox V3 Full Market Quotes; configured maximum age is {quality["limits"]["max_quote_age_seconds"]:.1f}s.',
        'All five option Greeks (IV, delta, gamma, theta and vega) must be present and valid; incomplete Greeks force NO TRADE.',
        'Stop is a mechanical 25% premium-risk level; targets are 1R, 2R and 3R, not model-predicted prices.',
    ]
    shap = shap_explanation(candles, provider_name, interval)
    if isinstance(shap, list):
        explanation.extend([
            f'SHAP {item["feature"]}: {item["contribution"]:+.4f}'
            for item in shap
        ])

    return {
        'signal': side,
        'status': 'RECOMMENDATION_ONLY',
        'reason': 'Directional, timestamp freshness, complete-Greeks and contract-liquidity gates passed. Verify expiry, charges and risk manually.',
        'option': {
            'type': side,
            'strike': strike,
            'expiry': chain.get('expiry'),
            'instrument_key': contract['instrument_key'],
            'ltp': contract.get('ltp'),
            'bid': quality['bid'],
            'ask': quality['ask'],
            'bid_qty': quality['bid_quantity'],
            'ask_qty': quality['ask_quantity'],
            'volume': quality['volume'],
            'oi': quality['open_interest'],
            'spread_percent': quality['spread_percent'],
            'iv': quality['iv'],
            'delta': quality['delta'],
            'gamma': quality['gamma'],
            'theta': quality['theta'],
            'vega': quality['vega'],
            'quote_timestamp': quality['quote_timestamp'],
            'quote_age_seconds': quality['quote_age_seconds'],
            'quote_max_age_seconds': quality['limits']['max_quote_age_seconds'],
            'quote_timestamp_status': quality['quote_timestamp_status'],
            'quote_source': contract.get('quote_source'),
            'last_trade_time': contract.get('last_trade_time'),
            'chain_retrieved_at': chain.get('retrieved_at'),
        },
        'entry': round(entry, 2),
        'stop_loss': stop,
        'targets': [round(entry + risk * multiple, 2) for multiple in (1, 2, 3)],
        'risk_per_unit': risk,
        'risk_reward': [1, 2, 3],
        'liquidity': {
            **quality,
            'eligible_contracts': len(candidates),
            'rejected_contracts': len(rejected),
        },
        'explanations': explanation,
        'model': model,
        'analytics': analytics,
        'execution': 'DISABLED_RECOMMENDATION_ONLY',
    }
