import gzip
import json
import math
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .data import INDEX_UNIVERSE, STOCK_UNIVERSE


class MarketDataError(RuntimeError):
    pass


class UpstoxMarketDataProvider:
    name = 'upstox'
    base_url = 'https://api.upstox.com'
    instruments_url = 'https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz'
    global_instruments_url = 'https://assets.upstox.com/market-quote/instruments/exchange/global.json.gz'
    index_keys = {
        'NIFTY 50': 'NSE_INDEX|Nifty 50',
        'BANK NIFTY': 'NSE_INDEX|Nifty Bank',
        'SENSEX': 'BSE_INDEX|SENSEX',
        'INDIA VIX': 'NSE_INDEX|India VIX',
        'GIFT NIFTY': 'GLOBAL_INDEX|SGX NIFTY',
    }

    def __init__(self):
        self.access_token = os.getenv('UPSTOX_ACCESS_TOKEN', '').strip()
        self.timeout = float(os.getenv('MARKET_DATA_TIMEOUT', '8'))
        retries = Retry(
            total=2,
            connect=2,
            read=2,
            status=2,
            backoff_factor=0.35,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset({'GET'}),
            respect_retry_after_header=True,
            raise_on_status=False,
        )
        self.session = requests.Session()
        adapter = HTTPAdapter(max_retries=retries, pool_connections=8, pool_maxsize=8)
        self.session.mount('https://', adapter)
        self.session.mount('http://', adapter)

    def _require_token(self):
        if not self.access_token:
            raise MarketDataError('UPSTOX_ACCESS_TOKEN is not configured.')

    def _request(self, url, params=None):
        self._require_token()
        try:
            response = self.session.get(
                url,
                params=params,
                headers={
                    'Accept': 'application/json',
                    'Authorization': f'Bearer {self.access_token}',
                },
                timeout=self.timeout,
            )
            response.raise_for_status()
            payload = response.json()
        except requests.HTTPError as exc:
            status_code = exc.response.status_code if exc.response is not None else None
            messages = {
                401: 'Upstox rejected the access token. Generate a valid token and update UPSTOX_ACCESS_TOKEN.',
                403: 'Upstox denied this market-data request. Check API permissions and instrument entitlements.',
                429: 'Upstox rate limit reached after bounded retries. Wait before refreshing again.',
            }
            if status_code in messages:
                raise MarketDataError(messages[status_code]) from exc
            if status_code and status_code >= 500:
                raise MarketDataError(f'Upstox service error ({status_code}) after bounded retries.') from exc
            raise MarketDataError(f'Upstox HTTP request failed ({status_code or "unknown status"}).') from exc
        except requests.Timeout as exc:
            raise MarketDataError('Upstox market-data request timed out after bounded retries.') from exc
        except requests.RequestException as exc:
            raise MarketDataError('Upstox market-data network request failed after bounded retries.') from exc
        except ValueError as exc:
            raise MarketDataError('Upstox returned an invalid response.') from exc
        if payload.get('status') != 'success':
            raise MarketDataError('Upstox did not return market data. Check your access token and API permissions.')
        return payload.get('data', {})

    def margin_estimate(self, instruments):
        """Fetch a hypothetical basket margin estimate from the official Upstox API.

        This is a read-only calculator request; it never submits or modifies orders.
        """
        self._require_token()
        try:
            response = self.session.post(
                f'{self.base_url}/v2/charges/margin',
                json={'instruments': instruments},
                headers={
                    'Accept': 'application/json',
                    'Content-Type': 'application/json',
                    'Authorization': f'Bearer {self.access_token}',
                },
                timeout=self.timeout,
            )
            response.raise_for_status()
            payload = response.json()
        except requests.HTTPError as exc:
            status_code = exc.response.status_code if exc.response is not None else None
            if status_code == 401:
                raise MarketDataError('Upstox rejected the access token for margin estimates.') from exc
            if status_code == 403:
                raise MarketDataError('Upstox denied the margin request. Check account/API permissions.') from exc
            if status_code == 429:
                raise MarketDataError('Upstox margin API rate limit reached. Wait before retrying.') from exc
            raise MarketDataError(f'Upstox margin API request failed ({status_code or "unknown status"}).') from exc
        except requests.Timeout as exc:
            raise MarketDataError('Upstox margin API request timed out.') from exc
        except requests.RequestException as exc:
            raise MarketDataError('Upstox margin API network request failed.') from exc
        except ValueError as exc:
            raise MarketDataError('Upstox returned an invalid margin response.') from exc

        if not isinstance(payload, dict) or payload.get('status') != 'success' or not isinstance(payload.get('data'), dict):
            raise MarketDataError('Upstox did not return a valid margin estimate.')
        return payload['data']

    def portfolio_snapshot(self):
        """Read current Upstox positions and long-term holdings; never changes broker state."""
        self._require_token()
        positions = self._request(f'{self.base_url}/v2/portfolio/short-term-positions')
        holdings = self._request(f'{self.base_url}/v2/portfolio/long-term-holdings')
        if not isinstance(positions, list) or not isinstance(holdings, list):
            raise MarketDataError('Upstox returned an invalid portfolio snapshot.')
        return {
            'source': self.name,
            'positions': positions,
            'holdings': holdings,
            'captured_at': datetime.now(timezone.utc).isoformat(),
            'disclaimer': (
                'Read-only broker snapshot. Positions and holdings are not orders; values may update asynchronously. '
                'This endpoint does not place, modify or close any trade.'
            ),
        }

    def _instruments(self):
        from django.core.cache import cache

        cached = cache.get('tradex_upstox_instrument_keys_v2')
        if cached is not None:
            return cached
        try:
            response = self.session.get(self.instruments_url, timeout=max(self.timeout, 30))
            response.raise_for_status()
            rows = json.loads(gzip.decompress(response.content))
        except (requests.RequestException, OSError, ValueError) as exc:
            raise MarketDataError('Unable to load the Upstox instrument list.') from exc

        by_symbol = {}
        for row in rows:
            segment = row.get('segment')
            instrument_type = row.get('instrument_type')
            key = row.get('instrument_key')
            if not key:
                continue
            if segment == 'NSE_EQ' and instrument_type == 'EQ':
                by_symbol[row.get('trading_symbol', '').upper()] = key
            elif segment == 'BSE_INDEX' and row.get('trading_symbol', '').upper() == 'SENSEX':
                by_symbol['SENSEX'] = key
            elif segment == 'NSE_INDEX':
                by_symbol[row.get('trading_symbol', '').upper()] = key

        global_meta = []
        try:
            global_response = self.session.get(
                self.global_instruments_url,
                timeout=max(self.timeout, 30),
            )
            global_response.raise_for_status()
            global_payload = global_response.content
            try:
                global_rows = json.loads(gzip.decompress(global_payload))
            except OSError:
                global_rows = json.loads(global_payload)
            for row in global_rows:
                if row.get('segment') != 'GLOBAL_INDEX' or not row.get('instrument_key'):
                    continue
                name = str(row.get('name') or row.get('trading_symbol') or '').strip()
                symbol = str(row.get('trading_symbol') or '').strip()
                by_symbol[name.upper()] = row['instrument_key']
                by_symbol[symbol.upper()] = row['instrument_key']
                global_meta.append({
                    'name': name or symbol,
                    'trading_symbol': symbol,
                    'instrument_key': row['instrument_key'],
                    'country': row.get('country') or '',
                    'latency': row.get('latency') or 'Not specified by provider',
                    'start_time': row.get('start_time'),
                    'end_time': row.get('end_time'),
                    'week_days': row.get('week_days'),
                })
        except (requests.RequestException, OSError, ValueError):
            # The primary NSE/BSE instrument list remains usable even if the
            # separate optional global-instruments file is temporarily offline.
            global_meta = []

        if 'GIFT NIFTY' not in by_symbol:
            by_symbol['GIFT NIFTY'] = self.index_keys['GIFT NIFTY']
            global_meta.append({
                'name': 'GIFT NIFTY',
                'trading_symbol': 'SGX NIFTY',
                'instrument_key': self.index_keys['GIFT NIFTY'],
                'country': 'India',
                'latency': '120 Seconds',
                'start_time': None,
                'end_time': None,
                'week_days': None,
            })
        cache.set('tradex_upstox_global_index_meta_v1', global_meta, timeout=60 * 60 * 12)
        cache.set('tradex_upstox_instrument_keys_v2', by_symbol, timeout=60 * 60 * 12)
        return by_symbol

    def _quotes(self, instrument_keys):
        if not instrument_keys:
            return {}
        payload = self._request(
            f'{self.base_url}/v3/market-quote/quotes',
            params={'instrument_key': ','.join(instrument_keys)},
        )
        return payload

    def order_flow(self, symbol):
        """Return an order-book pressure snapshot, not participant identity."""
        from django.core.cache import cache

        cache_key = f'tradex_upstox_order_flow_{symbol.upper()}'
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

        self._require_token()
        instrument_key = self._instruments().get(symbol.upper())
        if not instrument_key:
            raise MarketDataError(f'No Upstox instrument key found for {symbol.upper()}.')

        quotes = self._quotes([instrument_key])
        quote = self._quote_for(quotes, instrument_key)
        if not quote:
            raise MarketDataError(f'Upstox returned no order-book snapshot for {symbol.upper()}.')

        depth = quote.get('depth') or {}
        buy_levels = depth.get('buy') or []
        sell_levels = depth.get('sell') or []

        def normalize(levels):
            normalized = []
            for level in levels[:5]:
                try:
                    price = float(level.get('price'))
                    quantity = int(level.get('quantity') or 0)
                    orders = int(level.get('orders') or 0)
                except (AttributeError, TypeError, ValueError, OverflowError):
                    continue
                if not math.isfinite(price) or price <= 0 or quantity < 0 or orders < 0:
                    continue
                normalized.append({'price': price, 'quantity': quantity, 'orders': orders})
            return normalized

        buy = normalize(buy_levels)
        sell = normalize(sell_levels)
        bid_quantity = sum(level['quantity'] for level in buy)
        ask_quantity = sum(level['quantity'] for level in sell)
        if not bid_quantity:
            try:
                bid_quantity = max(0, int(quote.get('total_buy_quantity') or 0))
            except (TypeError, ValueError, OverflowError):
                bid_quantity = 0
        if not ask_quantity:
            try:
                ask_quantity = max(0, int(quote.get('total_sell_quantity') or 0))
            except (TypeError, ValueError, OverflowError):
                ask_quantity = 0

        total_depth = bid_quantity + ask_quantity
        imbalance = (
            round((bid_quantity - ask_quantity) / total_depth * 100, 2)
            if total_depth else None
        )
        if imbalance is None:
            interpretation = 'insufficient depth data'
        elif imbalance >= 15:
            interpretation = 'bid-side depth stronger'
        elif imbalance <= -15:
            interpretation = 'ask-side depth stronger'
        else:
            interpretation = 'balanced displayed depth'

        current_oi = quote.get('oi')
        previous_oi = quote.get('previous_oi')
        oi_change = (
            float(current_oi) - float(previous_oi)
            if current_oi is not None and previous_oi is not None else None
        )
        raw_timestamp = quote.get('timestamp') or quote.get('last_trade_time')
        as_of = self._order_flow_timestamp(raw_timestamp)
        freshness = self._order_flow_freshness(as_of)
        exchange = 'NSE' if instrument_key.startswith('NSE_') else 'BSE' if instrument_key.startswith('BSE_') else 'UNKNOWN'
        depth_available = bool(buy or sell)
        payload = {
            'symbol': symbol.upper(),
            'instrument_key': instrument_key,
            'source': self.name,
            'exchange': exchange,
            'timestamp': as_of,
            'as_of': as_of,
            'supported': depth_available,
            'freshness': freshness,
            'metric_availability': {
                'bid_ask_depth': 'available' if depth_available else 'unavailable',
                'buy_sell_volume_imbalance': 'unsupported',
                'volume_delta': 'unsupported',
                'cumulative_delta': 'unsupported',
                'large_volume_activity': 'unsupported',
            },
            'metrics': {
                'bid_ask_depth': {
                    'available': depth_available,
                    'bid_levels': buy,
                    'ask_levels': sell,
                    'total_bid_quantity': bid_quantity,
                    'total_ask_quantity': ask_quantity,
                    'imbalance_percent': imbalance,
                } if depth_available else {'available': False, 'reason': 'Provider returned no valid bid/ask levels.'},
                'buy_sell_volume_imbalance': {'available': False, 'reason': 'Trade-side buy/sell volume is not provided by this quote.'},
                'volume_delta': {'available': False, 'reason': 'Valid trade-side data is not provided by this quote.'},
                'cumulative_delta': {'available': False, 'reason': 'Valid trade-side data is not provided by this quote.'},
                'large_volume_activity': {'available': False, 'reason': 'Authoritative trade-size data is not provided by this quote.'},
            },
            'last_price': float(quote.get('last_price') or 0),
            'volume': int(quote.get('volume') or 0),
            'open_interest': float(current_oi) if current_oi is not None else None,
            'previous_open_interest': float(previous_oi) if previous_oi is not None else None,
            'open_interest_change': oi_change,
            'total_bid_quantity': bid_quantity,
            'total_ask_quantity': ask_quantity,
            'depth_imbalance_percent': imbalance,
            'interpretation': interpretation,
            'buy_levels': buy,
            'sell_levels': sell,
            'disclaimer': (
                'Order-book quantities are visible resting liquidity and can be modified or cancelled. '
                'They do not identify the trader, beneficial owner or institution and are not proof of executed buying or selling.'
            ),
        }
        cache.set(cache_key, payload, timeout=8)
        return payload

    @staticmethod
    def _order_flow_timestamp(raw_timestamp):
        if raw_timestamp in (None, ''):
            return None
        try:
            value = float(raw_timestamp)
            if value > 10 ** 12:
                value /= 1000
            return datetime.fromtimestamp(value, tz=timezone.utc).isoformat()
        except (TypeError, ValueError, OverflowError):
            try:
                parsed = datetime.fromisoformat(str(raw_timestamp).replace('Z', '+00:00'))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                return parsed.astimezone(timezone.utc).isoformat()
            except (TypeError, ValueError, OverflowError):
                return None

    @staticmethod
    def _order_flow_freshness(as_of):
        stale_after = max(1, int(os.getenv('ORDER_FLOW_STALE_SECONDS', '120')))
        if not as_of:
            return {'status': 'unavailable', 'age_seconds': None, 'stale_after_seconds': stale_after,
                    'detail': 'Provider snapshot timestamp is unavailable or invalid.'}
        try:
            captured = datetime.fromisoformat(as_of.replace('Z', '+00:00'))
            age = max(0, int((datetime.now(timezone.utc) - captured).total_seconds()))
        except (TypeError, ValueError, OverflowError):
            return {'status': 'unavailable', 'age_seconds': None, 'stale_after_seconds': stale_after,
                    'detail': 'Provider snapshot timestamp is unavailable or invalid.'}
        status = 'fresh' if age <= stale_after else 'stale'
        return {'status': status, 'age_seconds': age, 'stale_after_seconds': stale_after,
                'detail': 'Within configured freshness window.' if status == 'fresh' else 'Snapshot exceeds configured freshness window.'}

    @staticmethod
    def _quote_for(quotes, instrument_key):
        if not instrument_key:
            return None
        expected_key = instrument_key.replace('|', ':')
        if expected_key in quotes:
            return quotes[expected_key]
        for quote in quotes.values():
            if quote.get('instrument_token') == instrument_key:
                return quote
        return None

    @staticmethod
    def _volume_label(value):
        value = int(value or 0)
        if value >= 1_000_000:
            return f'{value / 1_000_000:.1f}M'
        if value >= 1_000:
            return f'{value / 1_000:.0f}K'
        return str(value)

    def overview(self):
        from django.core.cache import cache

        self._require_token()
        cached = cache.get('tradex_upstox_overview')
        if cached is not None:
            return cached
        instruments = self._instruments()
        stock_keys = {
            stock['symbol']: instruments.get(stock['symbol'])
            for stock in STOCK_UNIVERSE
        }
        index_keys = {
            label: instruments.get(label, default_key)
            for label, default_key in self.index_keys.items()
        }
        global_indexes = cache.get('tradex_upstox_global_index_meta_v1', [])
        for item in global_indexes:
            if item.get('name') and item.get('instrument_key'):
                index_keys[item['name'].upper()] = item['instrument_key']
        requested_keys = list(dict.fromkeys(
            [key for key in stock_keys.values() if key]
            + [key for key in index_keys.values() if key]
        ))
        quotes = self._quotes(requested_keys)

        stocks = []
        for base in STOCK_UNIVERSE:
            quote = self._quote_for(quotes, stock_keys.get(base['symbol']))
            if not quote or not quote.get('last_price'):
                continue
            close = float(quote.get('ohlc', {}).get('close') or 0)
            last_price = float(quote['last_price'])
            net_change = float(quote.get('net_change') or 0)
            change = net_change / close * 100 if close else 0
            item = dict(base)
            item.update({
                'price': last_price,
                'change': round(change, 2),
                'high': float(quote.get('ohlc', {}).get('high') or last_price),
                'low': float(quote.get('ohlc', {}).get('low') or last_price),
                'volume': self._volume_label(quote.get('volume')),
                'strength': max(10, min(99, round(45 + abs(change) * 18))),
                'side': 'bullish' if change > 0.25 else 'bearish' if change < -0.25 else 'neutral',
                'signal': 'Upstox quote · price-movement heuristic',
            })
            stocks.append(item)
        if not stocks:
            raise MarketDataError('Upstox returned no quotes for the configured stock universe.')

        indices = []
        for base in INDEX_UNIVERSE:
            quote = self._quote_for(quotes, index_keys.get(base['symbol']))
            if not quote or not quote.get('last_price'):
                continue
            close = float(quote.get('ohlc', {}).get('close') or 0)
            net_change = float(quote.get('net_change') or 0)
            indices.append({
                'symbol': base['symbol'],
                'label': base['label'],
                'value': float(quote['last_price']),
                'change': round(net_change / close * 100, 2) if close else 0,
            })

        standard_symbols = {base['symbol'].upper() for base in INDEX_UNIVERSE}
        for item in global_indexes:
            name = str(item.get('name') or '').upper()
            if not name or name in standard_symbols:
                continue
            quote = self._quote_for(quotes, item.get('instrument_key'))
            if not quote or not quote.get('last_price'):
                continue
            close = float(quote.get('ohlc', {}).get('close') or 0)
            net_change = float(quote.get('net_change') or 0)
            indices.append({
                'symbol': item.get('name') or item.get('trading_symbol'),
                'label': f"GLOBAL · {item.get('latency') or 'provider cadence'}",
                'value': float(quote['last_price']),
                'change': round(net_change / close * 100, 2) if close else 0,
                'country': item.get('country'),
                'source_latency': item.get('latency'),
                'instrument_key': item.get('instrument_key'),
            })

        groups = {}
        for stock in stocks:
            groups.setdefault(stock['sector'], []).append(stock)
        sectors = [
            {
                'name': name,
                'change': round(sum(s['change'] for s in members) / len(members), 2),
                'strength': max(0, min(100, round(50 + sum(s['change'] for s in members) / len(members) * 10))),
                'leaders': ' · '.join(s['symbol'] for s in sorted(members, key=lambda x: x['change'], reverse=True)[:2]),
            }
            for name, members in groups.items()
        ]
        payload = {
            'source': self.name,
            'updated_at': datetime.now(timezone.utc).isoformat(),
            'indices': indices,
            'stocks': stocks,
            'sectors': sorted(sectors, key=lambda sector: sector['change'], reverse=True),
            'disclaimer': 'Quotes are provided by Upstox. Global indices are fetched from Upstox Global Instruments and include the provider-published update cadence; they are not guaranteed tick-by-tick feeds. Sector changes are averages of tracked stocks; strength and market-side labels are price-movement heuristics, not institutional activity or trading advice.',
        }
        cache.set('tradex_upstox_overview', payload, timeout=30)
        return payload

    def option_contracts_for_keys(self, instrument_keys):
        """Return current NSE/BSE equity/index F&O contract metadata for requested keys.

        The official complete instrument master is cached locally for 12 hours.
        No broker order or account mutation is performed.
        """
        from django.core.cache import cache

        requested = {str(key).strip() for key in (instrument_keys or []) if str(key).strip()}
        if not requested:
            return {}
        cached = cache.get('tradex_upstox_supported_fo_master_v1')
        if cached is None:
            try:
                response = self.session.get(self.instruments_url, timeout=max(self.timeout, 30))
                response.raise_for_status()
                rows = json.loads(gzip.decompress(response.content))
            except (requests.RequestException, OSError, ValueError) as exc:
                raise MarketDataError('Unable to load the Upstox F&O instrument master.') from exc
            if not isinstance(rows, list):
                raise MarketDataError('Upstox F&O instrument master is not a valid list.')
            cached = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                if row.get('segment') not in ('NSE_FO', 'BSE_FO'):
                    continue
                if row.get('instrument_type') not in ('CE', 'PE', 'FUT'):
                    continue
                if row.get('underlying_type') not in ('EQUITY', 'INDEX'):
                    continue
                key = str(row.get('instrument_key') or '').strip()
                if not key:
                    continue
                expiry = row.get('expiry')
                try:
                    if isinstance(expiry, (int, float)) or str(expiry).isdigit():
                        stamp = float(expiry)
                        if stamp > 100_000_000_000:
                            stamp /= 1000
                        expiry = datetime.fromtimestamp(stamp, tz=ZoneInfo('Asia/Kolkata')).date().isoformat()
                    else:
                        expiry = datetime.fromisoformat(str(expiry).replace('Z', '+00:00')).date().isoformat()
                except (TypeError, ValueError, OverflowError, OSError):
                    continue
                cached.append({
                    'instrument_key': key,
                    'trading_symbol': str(row.get('trading_symbol') or ''),
                    'name': str(row.get('name') or ''),
                    'segment': row.get('segment'),
                    'exchange': row.get('exchange'),
                    'instrument_type': row.get('instrument_type'),
                    'underlying_key': str(row.get('underlying_key') or ''),
                    'underlying_symbol': str(row.get('underlying_symbol') or ''),
                    'underlying_type': row.get('underlying_type'),
                    'expiry': expiry,
                    'strike_price': row.get('strike_price'),
                    'lot_size': row.get('lot_size'),
                    'tick_size': row.get('tick_size'),
                    'freeze_quantity': row.get('freeze_quantity'),
                })
            cache.set('tradex_upstox_supported_fo_master_v1', cached, timeout=60 * 60 * 12)
        return {
            str(row['instrument_key']): row
            for row in cached
            if str(row.get('instrument_key') or '') in requested
        }

    def option_greeks(self, instrument_keys):
        """Fetch Upstox V3 broker Greeks in documented batches of at most 50 keys."""
        self._require_token()
        keys = list(dict.fromkeys(
            str(value).strip()
            for value in (instrument_keys or [])
            if str(value).strip()
        ))
        if len(keys) > 500:
            raise MarketDataError('Portfolio option-Greeks request exceeds the 500-contract safety limit.')
        result = {}
        for offset in range(0, len(keys), 50):
            batch = keys[offset:offset + 50]
            payload = self._request(
                f'{self.base_url}/v3/market-quote/option-greek',
                {'instrument_key': ','.join(batch)},
            )
            if not isinstance(payload, dict):
                raise MarketDataError('Upstox returned an invalid option-Greeks response.')
            for lookup_key, item in payload.items():
                if not isinstance(item, dict):
                    continue
                instrument_key = str(item.get('instrument_token') or str(lookup_key).replace(':', '|', 1))
                result[instrument_key] = item
        return result

    def full_market_quotes(self, instrument_keys):
        """Fetch an exchange-snapshot quote for up to 500 instrument keys (Upstox V3)."""
        self._require_token()
        keys = list(dict.fromkeys(
            str(value).strip()
            for value in (instrument_keys or [])
            if str(value).strip()
        ))
        if not keys:
            return {}
        if len(keys) > 500:
            raise MarketDataError('Upstox Full Market Quotes V3 accepts at most 500 instrument keys per request.')
        return self._request(
            f'{self.base_url}/v3/market-quote/quotes',
            {'instrument_key': ','.join(keys)},
        )

    def candles(self, symbol, interval='15min', outputsize=60, from_date=None, to_date=None):
        self._require_token()
        instruments = self._instruments()
        instrument_key = instruments.get(symbol.upper())
        if not instrument_key:
            raise MarketDataError(f'No Upstox instrument key found for {symbol.upper()}.')
        interval_parts = {
            '1min': ('minutes', 1, 30),
            '5min': ('minutes', 5, 30),
            '15min': ('minutes', 15, 30),
            '30min': ('minutes', 30, 90),
            '1h': ('hours', 1, 90),
            '4h': ('hours', 4, 90),
            '1day': ('days', 1, 365),
        }
        unit, value, lookback_days = interval_parts.get(interval, ('minutes', 15, 30))
        encoded_key = requests.utils.quote(instrument_key, safe='')
        today = datetime.now(ZoneInfo('Asia/Kolkata')).date()
        requested_to = datetime.strptime(to_date, '%Y-%m-%d').date() if to_date else today
        requested_from = datetime.strptime(from_date, '%Y-%m-%d').date() if from_date else requested_to - timedelta(days=lookback_days)
        if requested_from > requested_to:
            raise MarketDataError('Historical candle from_date must not be after to_date.')
        url = f'{self.base_url}/v3/historical-candle/{encoded_key}/{unit}/{value}/{requested_to}/{requested_from}'
        payload = self._request(url)
        candles = payload.get('candles', [])
        result = [
            {
                'time': row[0],
                'open': float(row[1]),
                'high': float(row[2]),
                'low': float(row[3]),
                'close': float(row[4]),
                'volume': int(row[5] or 0),
            }
            for row in reversed(candles)
        ]
        return result[-min(max(int(outputsize), 10), 500):]


class YahooFinanceProvider:
    """Yahoo Finance adapter for personal research; not an exchange-authorised live feed."""

    name = 'yahoo'

    def __init__(self):
        self.timeout = float(os.getenv('MARKET_DATA_TIMEOUT', '10'))
        self.retry_attempts = max(1, int(os.getenv('YAHOO_RETRY_ATTEMPTS', '3')))
        self.retry_backoff = max(0.0, float(os.getenv('YAHOO_RETRY_BACKOFF', '0.5')))
        self.circuit_threshold = max(1, int(os.getenv('YAHOO_CIRCUIT_THRESHOLD', '3')))
        self.circuit_cooldown = max(1.0, float(os.getenv('YAHOO_CIRCUIT_COOLDOWN', '60')))
        self._failure_count = 0
        self._circuit_open_until = 0.0
        self._circuit_probe_in_flight = False

    def order_flow(self, symbol):
        stale_after = max(1, int(os.getenv('ORDER_FLOW_STALE_SECONDS', '120')))
        unavailable = {
            'available': False,
            'reason': 'Yahoo Finance does not provide exchange order-book depth or authoritative trade-side flow for this adapter.',
        }
        return {
            'source': self.name,
            'symbol': symbol.upper(),
            'exchange': 'NSE' if symbol.upper().endswith(('.NS', '.BO')) or symbol.upper() in {item['symbol'] for item in INDEX_UNIVERSE} else 'UNKNOWN',
            'timestamp': None,
            'as_of': None,
            'supported': False,
            'freshness': {
                'status': 'unavailable',
                'age_seconds': None,
                'stale_after_seconds': stale_after,
                'detail': 'Yahoo Finance snapshot timestamps are not applicable to unsupported order-flow metrics.',
            },
            'metric_availability': {
                'bid_ask_depth': 'unsupported',
                'buy_sell_volume_imbalance': 'unsupported',
                'volume_delta': 'unsupported',
                'cumulative_delta': 'unsupported',
                'large_volume_activity': 'unsupported',
            },
            'metrics': {
                'bid_ask_depth': unavailable,
                'buy_sell_volume_imbalance': unavailable,
                'volume_delta': unavailable,
                'cumulative_delta': unavailable,
                'large_volume_activity': unavailable,
            },
            'detail': 'Yahoo Finance does not provide exchange order-book depth or authoritative trade-side flow through this adapter. Select Upstox for available bid/ask depth.',
        }

    @staticmethod
    def _number(value, default=None):
        """Convert provider values while treating NaN/inf as unavailable."""
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            return default
        return number if math.isfinite(number) else default

    @staticmethod
    def _ticker_symbol(symbol):
        index = next((item for item in INDEX_UNIVERSE if item['symbol'] == symbol.upper()), None)
        if index:
            return index['yahoo_symbol']
        return f'{symbol.upper()}.NS'

    @staticmethod
    def _volume_label(value):
        try:
            value = int(value or 0)
        except (TypeError, ValueError, OverflowError):
            value = 0
        if value >= 1_000_000:
            return f'{value / 1_000_000:.1f}M'
        if value >= 1_000:
            return f'{value / 1_000:.0f}K'
        return str(value)

    def _yf(self):
        try:
            import yfinance as yf
        except ImportError as exc:
            raise MarketDataError('Yahoo Finance provider requires yfinance. Install backend requirements.') from exc
        return yf

    def _history(self, ticker_symbol, period='5d', interval='1d', start=None, end=None):
        now = time.time()
        if self._circuit_open_until:
            if now < self._circuit_open_until:
                raise MarketDataError(f'Yahoo Finance circuit is open for {ticker_symbol}.')
            if self._circuit_probe_in_flight:
                raise MarketDataError('Yahoo Finance recovery probe is already running.')
            self._circuit_probe_in_flight = True
        try:
            ticker = None
            for attempt in range(self.retry_attempts):
                try:
                    ticker = self._yf().Ticker(ticker_symbol)
                    history_kwargs = {
                        'interval': interval,
                        'auto_adjust': False,
                        'actions': False,
                        'timeout': self.timeout,
                    }
                    if start or end:
                        if start:
                            history_kwargs['start'] = start
                        if end:
                            history_kwargs['end'] = end
                    else:
                        history_kwargs['period'] = period
                    frame = ticker.history(**history_kwargs)
                    break
                except Exception:
                    if attempt + 1 >= self.retry_attempts:
                        raise
                    if self.retry_backoff:
                        time.sleep(self.retry_backoff * (2 ** attempt))
        except Exception as exc:
            self._failure_count += 1
            if self._failure_count >= self.circuit_threshold:
                self._circuit_open_until = time.time() + self.circuit_cooldown
            raise MarketDataError(
                f'Yahoo Finance request failed for {ticker_symbol} after bounded retries.'
            ) from exc
        finally:
            self._circuit_probe_in_flight = False

        self._failure_count = 0
        self._circuit_open_until = 0
        if frame is None or frame.empty:
            raise MarketDataError(f'Yahoo Finance returned no data for {ticker_symbol}.')
        return ticker, frame

    def _quote(self, symbol):
        ticker_symbol = self._ticker_symbol(symbol)
        ticker, frame = self._history(ticker_symbol, period='5d', interval='1d')
        valid_rows = [
            row for _, row in frame.iterrows()
            if (close := self._number(row.get('Close'))) is not None and close > 0
        ]
        if not valid_rows:
            raise MarketDataError(f'Yahoo Finance returned an invalid price for {symbol}.')
        latest = valid_rows[-1]
        previous = valid_rows[-2] if len(valid_rows) > 1 else latest

        last_price = self._number(latest.get('Close'), 0.0)
        previous_close = self._number(previous.get('Close'), last_price)
        day_high = self._number(latest.get('High'), last_price)
        day_low = self._number(latest.get('Low'), last_price)
        volume = int(self._number(latest.get('Volume'), 0.0))

        # fast_info may expose a fresher intraday price; use it only when valid.
        try:
            fast_info = ticker.fast_info
            last_price = self._number(fast_info.get('last_price'), last_price)
            previous_close = self._number(fast_info.get('previous_close'), previous_close)
            day_high = self._number(fast_info.get('day_high'), day_high)
            day_low = self._number(fast_info.get('day_low'), day_low)
            volume = int(self._number(fast_info.get('last_volume'), volume))
        except Exception:
            pass

        if last_price <= 0:
            raise MarketDataError(f'Yahoo Finance returned an invalid price for {symbol}.')
        change = ((last_price - previous_close) / previous_close * 100) if previous_close else 0
        return {
            'price': last_price,
            'change': round(change, 2),
            'high': day_high,
            'low': day_low,
            'volume': self._volume_label(volume),
        }

    def overview(self):
        from django.core.cache import cache

        cache_key = 'tradex_yahoo_overview'
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

        stocks = []
        failures = []
        for base in STOCK_UNIVERSE:
            try:
                quote = self._quote(base['symbol'])
            except MarketDataError as exc:
                failures.append(f"{base['symbol']}: {exc}")
                continue
            change = quote['change']
            stocks.append({
                **base,
                **quote,
                'strength': max(10, min(99, round(45 + abs(change) * 18))),
                'side': 'bullish' if change > 0.25 else 'bearish' if change < -0.25 else 'neutral',
                'signal': 'Yahoo Finance quote · price-movement heuristic',
            })

        if not stocks:
            detail = failures[0] if failures else 'Yahoo Finance returned no equity quotes.'
            raise MarketDataError(detail)

        indices = []
        for base in INDEX_UNIVERSE:
            try:
                quote = self._quote(base['symbol'])
            except MarketDataError:
                continue
            indices.append({
                'symbol': base['symbol'],
                'label': base['label'],
                'value': quote['price'],
                'change': quote['change'],
            })

        groups = {}
        for stock in stocks:
            groups.setdefault(stock['sector'], []).append(stock)
        sectors = [
            {
                'name': name,
                'change': round(sum(item['change'] for item in members) / len(members), 2),
                'strength': max(
                    0,
                    min(100, round(50 + sum(item['change'] for item in members) / len(members) * 10)),
                ),
                'leaders': ' · '.join(
                    item['symbol']
                    for item in sorted(members, key=lambda item: item['change'], reverse=True)[:2]
                ),
            }
            for name, members in groups.items()
        ]
        payload = {
            'source': self.name,
            'updated_at': datetime.now(timezone.utc).isoformat(),
            'indices': indices,
            'stocks': stocks,
            'sectors': sorted(sectors, key=lambda item: item['change'], reverse=True),
            'disclaimer': (
                'Yahoo Finance data may be delayed, rate-limited or unavailable. '
                'Strength, market-side and sector labels are derived from provider prices and are heuristics, '
                'not institutional activity or trading advice.'
            ),
        }
        cache.set(cache_key, payload, timeout=30)
        return payload

    def candles(self, symbol, interval='15min', outputsize=60, from_date=None, to_date=None):
        from django.core.cache import cache

        interval_map = {
            '1min': ('1m', '7d'),
            '5min': ('5m', '60d'),
            '15min': ('15m', '60d'),
            '30min': ('30m', '60d'),
            '1h': ('60m', '60d'),
            '4h': ('60m', '60d'),
            '1day': ('1d', '1y'),
        }
        yahoo_interval, period = interval_map.get(interval, ('15m', '60d'))
        cache_key = f'tradex_yahoo_candles_{symbol.upper()}_{interval}_{outputsize}_{from_date or ""}_{to_date or ""}'
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

        history_kwargs = {'interval': yahoo_interval}
        if from_date or to_date:
            history_kwargs['start'] = from_date
            history_kwargs['end'] = to_date
        else:
            history_kwargs['period'] = period
        _, frame = self._history(self._ticker_symbol(symbol), **history_kwargs)

        valid_ohlc = frame.apply(
            lambda row: all(
                self._number(row.get(column)) is not None
                for column in ('Open', 'High', 'Low', 'Close')
            ),
            axis=1,
        )
        frame = frame.loc[valid_ohlc]

        if interval == '4h':
            frame = frame.resample('4h').agg({
                'Open': 'first',
                'High': 'max',
                'Low': 'min',
                'Close': 'last',
                'Volume': 'sum',
            }).dropna(subset=['Open', 'High', 'Low', 'Close'])

        result = []
        for timestamp, row in frame.tail(min(max(int(outputsize), 10), 500)).iterrows():
            result.append({
                'time': timestamp.isoformat(),
                'open': self._number(row['Open']),
                'high': self._number(row['High']),
                'low': self._number(row['Low']),
                'close': self._number(row['Close']),
                'volume': int(self._number(row.get('Volume'), 0.0)),
            })
        if not result:
            raise MarketDataError(f'Yahoo Finance returned no candles for {symbol.upper()}.')
        cache.set(cache_key, result, timeout=60)
        return result


@lru_cache(maxsize=2)
def get_provider(provider_name=None):
    provider = (provider_name or os.getenv('MARKET_DATA_PROVIDER', 'upstox') or 'upstox').strip().lower()
    if provider == 'upstox':
        return UpstoxMarketDataProvider()
    if provider == 'yahoo':
        return YahooFinanceProvider()
    raise MarketDataError(
        f'Unsupported market-data provider: {provider}. Choose upstox or yahoo.'
    )
