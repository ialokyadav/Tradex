import math
import os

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
    """Fail closed unless the selected option has a valid two-sided quote and liquidity."""
    limits = {
        'max_spread_percent': _limit('TRADEX_OPTIONS_MAX_SPREAD_PERCENT', 5.0, 0.1),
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
    reasons = []

    if bid is None or ask is None:
        reasons.append('Two-sided bid and ask prices are not both available.')
    elif bid <= 0 or ask <= 0:
        reasons.append('Bid and ask prices must both be positive.')
    elif ask < bid:
        reasons.append('The option quote is crossed (ask below bid).')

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

    return {
        'eligible': not reasons,
        'bid': bid,
        'ask': ask,
        'bid_quantity': bid_qty,
        'ask_quantity': ask_qty,
        'volume': volume,
        'open_interest': open_interest,
        'spread_percent': round(spread_percent, 4) if spread_percent is not None else None,
        'limits': limits,
        'rejection_reasons': reasons,
        'quote_timestamp_status': 'NOT_SUPPLIED_BY_OPTION_CHAIN_ENDPOINT',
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
        'The option-chain endpoint does not document a per-contract quote timestamp. Freshness cannot be verified from this snapshot; confirm a current quote manually before any decision.',
        'Stop is a mechanical 25% premium-risk level; targets are 1R, 2R and 3R, not model-predicted prices.',
    ]
    shap = shap_explanation(candles)
    if isinstance(shap, list):
        explanation.extend([
            f'SHAP {item["feature"]}: {item["contribution"]:+.4f}'
            for item in shap
        ])

    return {
        'signal': side,
        'status': 'RECOMMENDATION_ONLY',
        'reason': 'Directional and contract-liquidity gates passed. Verify quote freshness, expiry, charges and risk manually.',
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
            'quote_timestamp_status': quality['quote_timestamp_status'],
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
