from datetime import datetime, timedelta, timezone
from market.services import MarketDataError, get_provider

NIFTY_INSTRUMENT_KEY = 'NSE_INDEX|Nifty 50'


def _leg(value):
    value = value or {}
    market = value.get('market_data') or {}
    greeks = value.get('option_greeks') or {}

    def number(source, key):
        raw = source.get(key)
        return float(raw) if isinstance(raw, (int, float)) else None

    ltp = number(market, 'ltp')
    previous_close = number(market, 'close_price')
    return {
        'instrument_key': value.get('instrument_key'),
        'ltp': ltp,
        'previous_close': previous_close,
        'change': round(ltp - previous_close, 2) if ltp is not None and previous_close is not None else None,
        'change_oi': None,
        'bid': number(market, 'bid_price'),
        'ask': number(market, 'ask_price'),
        'bid_qty': number(market, 'bid_qty'),
        'ask_qty': number(market, 'ask_qty'),
        'volume': number(market, 'volume'),
        'oi': number(market, 'oi'),
        'prev_oi': number(market, 'prev_oi'),
        'iv': number(greeks, 'iv'),
        'delta': number(greeks, 'delta'),
        'gamma': number(greeks, 'gamma'),
        'theta': number(greeks, 'theta'),
        'vega': number(greeks, 'vega'),
    }


def _annualized_atm_iv(chain_payload):
    rows = chain_payload.get('chain') or []
    if not rows:
        return None
    spot = float(chain_payload['spot'])
    atm = min(rows, key=lambda row: abs(float(row['strike']) - spot))
    values = []
    for kind in ('call', 'put'):
        value = (atm.get(kind) or {}).get('iv')
        if isinstance(value, (int, float)) and value > 0:
            values.append(float(value) / 100 if float(value) > 1 else float(value))
    return sum(values) / len(values) if values else None


def archive_option_chain(payload):
    """Persist one observed broker snapshot; never synthesizes missing option fields."""
    from decimal import Decimal
    from django.utils import timezone as django_timezone
    from .models import OptionChainSnapshot

    if payload.get('source') != 'upstox' or not payload.get('chain'):
        return None
    expiry = str(payload['expiry'])
    recent = OptionChainSnapshot.objects.filter(
        provider=payload['source'],
        underlying=payload.get('underlying', 'NIFTY'),
        expiry=expiry,
        captured_at__gte=django_timezone.now() - timedelta(minutes=15),
    ).first()
    if recent is not None:
        return recent
    iv = _annualized_atm_iv(payload)
    snapshot = OptionChainSnapshot.objects.create(
        provider=payload['source'],
        underlying=payload.get('underlying', 'NIFTY'),
        expiry=expiry,
        spot=Decimal(str(payload['spot'])),
        atm_iv=Decimal(str(iv)) if iv is not None else None,
        chain=payload['chain'],
        provider_timestamp=str(payload.get('quote_timestamp') or ''),
    )
    return snapshot


def get_option_chain(provider_name='upstox', expiry=None):
    provider = get_provider(provider_name)
    if provider.name != 'upstox':
        raise MarketDataError(
            'Yahoo Finance does not provide a supported NSE index option-chain feed. '
            'Select Upstox; no option data has been substituted.'
        )
    instrument_key = provider._instruments().get('NIFTY 50') or NIFTY_INSTRUMENT_KEY
    if not expiry:
        contracts = provider._request(
            f'{provider.base_url}/v2/option/contract',
            {'instrument_key': instrument_key},
        )
        dates = sorted({row.get('expiry') for row in contracts if row.get('expiry')})
        if not dates:
            raise MarketDataError('Upstox returned no NIFTY option expiries.')
        expiry = dates[0]
    rows = provider._request(
        f'{provider.base_url}/v2/option/chain',
        {'instrument_key': instrument_key, 'expiry_date': expiry},
    )
    if not isinstance(rows, list) or not rows:
        raise MarketDataError('Upstox returned an empty NIFTY option chain for the selected expiry.')
    normalized, spot = [], None
    for row in rows:
        spot = row.get('underlying_spot_price', spot)
        normalized.append({
            'strike': row.get('strike_price'),
            'call': _leg(row.get('call_options')),
            'put': _leg(row.get('put_options')),
        })
    normalized = [row for row in normalized if isinstance(row['strike'], (int, float))]
    if not normalized or not isinstance(spot, (int, float)) or spot <= 0:
        raise MarketDataError('Upstox option-chain response failed validation.')
    atm = min(normalized, key=lambda row: abs(row['strike'] - spot))['strike']
    call_oi = sum(row['call'].get('oi') or 0 for row in normalized)
    put_oi = sum(row['put'].get('oi') or 0 for row in normalized)
    max_call = max(normalized, key=lambda row: row['call'].get('oi') or 0)
    max_put = max(normalized, key=lambda row: row['put'].get('oi') or 0)
    return {
        'underlying': 'NIFTY',
        'spot': float(spot),
        'expiry': expiry,
        'source': 'upstox',
        'status': 'BROKER_SNAPSHOT',
        'retrieved_at': datetime.now(timezone.utc).isoformat(),
        'quote_timestamp': None,
        'atm_strike': atm,
        'pcr': round(put_oi / call_oi, 4) if call_oi else None,
        'max_call_oi_strike': max_call['strike'],
        'max_put_oi_strike': max_put['strike'],
        'total_call_oi': call_oi,
        'total_put_oi': put_oi,
        'chain': normalized,
        'disclaimer': (
            'Values are returned by the selected Upstox option-chain endpoint. '
            'Snapshots are archived when the chain endpoint is requested. '
            'Confirm exchange entitlements and quote freshness before acting.'
        ),
    }


def get_option_contracts(provider_name='upstox', expiry=None):
    """Fetch the live NIFTY option contract master from the selected supported broker."""
    provider = get_provider(provider_name)
    if provider.name != 'upstox':
        raise MarketDataError(
            'Yahoo Finance does not expose the supported Upstox NIFTY option contract master.'
        )
    instrument_key = provider._instruments().get('NIFTY 50') or NIFTY_INSTRUMENT_KEY
    params = {'instrument_key': instrument_key}
    if expiry:
        params['expiry_date'] = expiry
    rows = provider._request(f'{provider.base_url}/v2/option/contract', params)
    if not isinstance(rows, list) or not rows:
        raise MarketDataError('Upstox returned no NIFTY option contracts for the requested expiry.')
    contracts = []
    rejected = 0
    for row in rows:
        try:
            contract = {
                'name': row.get('name'),
                'exchange': row.get('exchange'),
                'segment': row.get('segment'),
                'expiry': str(row.get('expiry') or ''),
                'instrument_key': str(row.get('instrument_key') or ''),
                'exchange_token': str(row.get('exchange_token') or ''),
                'trading_symbol': str(row.get('trading_symbol') or ''),
                'instrument_type': str(row.get('instrument_type') or '').upper(),
                'underlying_key': str(row.get('underlying_key') or instrument_key),
                'underlying_symbol': str(row.get('underlying_symbol') or 'NIFTY'),
                'strike_price': float(row.get('strike_price')),
                'lot_size': int(row.get('lot_size')),
                'tick_size': float(row.get('tick_size')),
                'freeze_quantity': int(float(row.get('freeze_quantity') or 0)),
                'minimum_lot': int(row.get('minimum_lot') or row.get('lot_size')),
                'weekly': bool(row.get('weekly', False)),
            }
            if (
                contract['instrument_type'] not in ('CE', 'PE')
                or not contract['instrument_key']
                or not contract['expiry']
                or contract['strike_price'] <= 0
                or contract['lot_size'] <= 0
                or contract['tick_size'] <= 0
                or contract['minimum_lot'] <= 0
            ):
                raise ValueError('invalid option contract')
            contracts.append(contract)
        except (TypeError, ValueError, OverflowError):
            rejected += 1
    contracts.sort(key=lambda item: (item['strike_price'], item['instrument_type']))
    if not contracts:
        raise MarketDataError('Upstox option-contract response contained no valid CE/PE NIFTY contracts.')
    return {
        'underlying': 'NIFTY',
        'source': 'upstox',
        'status': 'BROKER_CONTRACT_MASTER',
        'expiry_filter': expiry,
        'retrieved_at': datetime.now(timezone.utc).isoformat(),
        'count': len(contracts),
        'rejected_rows': rejected,
        'contracts': contracts,
        'disclaimer': 'Contract specifications are returned by the selected Upstox contract endpoint. Refresh them before using lot/tick/freeze constraints; do not assume a value remains valid after expiry or exchange updates.',
    }
