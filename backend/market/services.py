import gzip
import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

import requests

from .data import DEMO_STOCKS, demo_overview


class MarketDataError(RuntimeError):
    pass


class DemoMarketDataProvider:
    name = 'demo'

    def overview(self):
        return demo_overview()

    def candles(self, symbol, interval='15min', outputsize=60):
        stock = next((s for s in DEMO_STOCKS if s['symbol'] == symbol.upper()), None)
        if not stock:
            return []
        seed = int(hashlib.sha256(symbol.encode()).hexdigest()[:8], 16)
        rand_state = seed
        def rand():
            nonlocal rand_state
            rand_state = (rand_state * 1664525 + 1013904223) % (2 ** 32)
            return rand_state / (2 ** 32)
        last = stock['price'] * 0.982
        bars = []
        for i in range(min(max(int(outputsize), 10), 200)):
            drift = 0.001 if i > outputsize * .7 else -0.0001
            open_price = last
            close = open_price * (1 + (rand() - 0.48 + drift) * 0.012)
            high = max(open_price, close) * (1 + rand() * 0.004)
            low = min(open_price, close) * (1 - rand() * 0.004)
            bars.append({'time': i, 'open': round(open_price, 2), 'high': round(high, 2), 'low': round(low, 2), 'close': round(close, 2), 'volume': int(10000 + rand() * 90000)})
            last = close
        return bars

class TwelveDataProvider(DemoMarketDataProvider):
    """Optional Twelve Data adapter. Keep the API key on the server, never in Vite env."""
    name = 'twelvedata'
    base_url = 'https://api.twelvedata.com'

    def __init__(self):
        self.api_key = os.getenv('TWELVEDATA_API_KEY', '')
        self.exchange = os.getenv('TWELVEDATA_EXCHANGE', 'NSE')
        self.symbols = [s.strip().upper() for s in os.getenv('TWELVEDATA_SYMBOLS', ','.join(s['symbol'] for s in DEMO_STOCKS)).split(',') if s.strip()]
        self.timeout = float(os.getenv('MARKET_DATA_TIMEOUT', '8'))

    def _get(self, endpoint, params):
        try:
            response = requests.get(f'{self.base_url}/{endpoint}', params={**params, 'apikey': self.api_key}, timeout=self.timeout)
            response.raise_for_status()
            data = response.json()
        except requests.RequestException as exc:
            raise MarketDataError('Twelve Data request failed.') from exc
        except ValueError as exc:
            raise MarketDataError('Twelve Data returned an invalid response.') from exc
        if data.get('status') == 'error' or data.get('code'):
            raise MarketDataError(data.get('message', 'Twelve Data API error'))
        return data

    def overview(self):
        from django.core.cache import cache
        cached = cache.get('tradex_twelvedata_overview')
        if cached is not None:
            return cached
        if not self.api_key:
            raise MarketDataError('TWELVEDATA_API_KEY is missing.')
        payload = demo_overview()
        quotes = []
        for symbol in self.symbols:
            try:
                q = self._get('quote', {'symbol': symbol, 'exchange': self.exchange})
                if not q.get('close'):
                    continue
                base = next((s for s in DEMO_STOCKS if s['symbol'] == symbol), None)
                if not base:
                    continue
                item = dict(base)
                item['price'] = float(q['close'])
                item['change'] = float(q.get('percent_change') or 0)
                item['high'] = float(q.get('high') or q['close'])
                item['low'] = float(q.get('low') or q['close'])
                item['volume'] = str(q.get('volume') or base['volume'])
                quotes.append(item)
            except MarketDataError:
                continue
        if not quotes:
            raise MarketDataError('The provider returned no usable quotes. Check the API key, plan and symbol list.')
        for item in quotes:
            momentum = abs(item['change'])
            item['strength'] = max(10, min(99, round(45 + momentum * 18)))
            item['side'] = 'bullish' if item['change'] > 0.25 else 'bearish' if item['change'] < -0.25 else 'neutral'
            item['signal'] = 'Provider quote · heuristic side'
        payload['stocks'] = quotes
        payload['source'] = 'twelvedata'
        payload['updated_at'] = datetime.now(timezone.utc).isoformat()
        payload['disclaimer'] = 'Provider quotes are subject to your market-data subscription, exchange permissions and provider delays. Index/sector cards remain sample values in this starter.'
        cache.set('tradex_twelvedata_overview', payload, timeout=45)
        return payload

    def candles(self, symbol, interval='15min', outputsize=60):
        if not self.api_key:
            raise MarketDataError('TWELVEDATA_API_KEY is missing.')
        from django.core.cache import cache
        cache_key = f'tradex_twelvedata_candles_{symbol.upper()}_{interval}_{outputsize}'
        cached = cache.get(cache_key)
        if cached is not None:
            return cached
        data = self._get('time_series', {'symbol': symbol.upper(), 'exchange': self.exchange, 'interval': interval, 'outputsize': min(max(int(outputsize), 10), 500)})
        values = data.get('values', [])
        candles = [
            {'time': row.get('datetime'), 'open': float(row['open']), 'high': float(row['high']), 'low': float(row['low']), 'close': float(row['close']), 'volume': int(float(row.get('volume') or 0))}
            for row in reversed(values)
        ]
        cache.set(cache_key, candles, timeout=60)
        return candles


class UpstoxMarketDataProvider:
    name = 'upstox'
    base_url = 'https://api.upstox.com'
    instruments_url = 'https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz'
    index_keys = {
        'NIFTY 50': 'NSE_INDEX|Nifty 50',
        'BANK NIFTY': 'NSE_INDEX|Nifty Bank',
        'SENSEX': 'BSE_INDEX|SENSEX',
        'INDIA VIX': 'NSE_INDEX|India VIX',
    }

    def __init__(self):
        self.access_token = os.getenv('UPSTOX_ACCESS_TOKEN', '').strip()
        self.timeout = float(os.getenv('MARKET_DATA_TIMEOUT', '8'))

    def _require_token(self):
        if not self.access_token:
            raise MarketDataError('UPSTOX_ACCESS_TOKEN is not configured.')

    def _request(self, url, params=None):
        self._require_token()
        try:
            response = requests.get(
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
        except requests.RequestException as exc:
            raise MarketDataError(f'Upstox request failed ({exc}).') from exc
        except ValueError as exc:
            raise MarketDataError('Upstox returned an invalid response.') from exc
        if payload.get('status') != 'success':
            raise MarketDataError('Upstox did not return market data. Check your access token and API permissions.')
        return payload.get('data', {})

    def _instruments(self):
        from django.core.cache import cache

        cached = cache.get('tradex_upstox_instrument_keys')
        if cached is not None:
            return cached
        try:
            response = requests.get(self.instruments_url, timeout=max(self.timeout, 30))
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
        cache.set('tradex_upstox_instrument_keys', by_symbol, timeout=60 * 60 * 12)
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
            return [
                {
                    'price': float(level.get('price') or 0),
                    'quantity': int(level.get('quantity') or 0),
                    'orders': int(level.get('orders') or 0),
                }
                for level in levels[:5]
            ]

        buy = normalize(buy_levels)
        sell = normalize(sell_levels)
        bid_quantity = sum(level['quantity'] for level in buy)
        ask_quantity = sum(level['quantity'] for level in sell)
        if not bid_quantity:
            bid_quantity = int(quote.get('total_buy_quantity') or 0)
        if not ask_quantity:
            ask_quantity = int(quote.get('total_sell_quantity') or 0)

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
        payload = {
            'symbol': symbol.upper(),
            'instrument_key': instrument_key,
            'source': self.name,
            'as_of': quote.get('timestamp') or quote.get('last_trade_time'),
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
            for stock in DEMO_STOCKS
        }
        index_keys = {
            label: instruments.get(label, default_key)
            for label, default_key in self.index_keys.items()
        }
        requested_keys = list(dict.fromkeys(
            [key for key in stock_keys.values() if key]
            + [key for key in index_keys.values() if key]
        ))
        quotes = self._quotes(requested_keys)

        stocks = []
        for base in DEMO_STOCKS:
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
        for base in demo_overview()['indices']:
            quote = self._quote_for(quotes, index_keys.get(base['symbol']))
            if not quote or not quote.get('last_price'):
                continue
            close = float(quote.get('ohlc', {}).get('close') or 0)
            net_change = float(quote.get('net_change') or 0)
            indices.append({
                **base,
                'value': float(quote['last_price']),
                'change': round(net_change / close * 100, 2) if close else 0,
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
            'disclaimer': 'Quotes are provided by Upstox. Sector changes are averages of tracked stocks; strength and market-side labels are price-movement heuristics, not institutional activity or trading advice.',
        }
        cache.set('tradex_upstox_overview', payload, timeout=30)
        return payload

    def candles(self, symbol, interval='15min', outputsize=60):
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
        from_date = today - timedelta(days=lookback_days)
        url = f'{self.base_url}/v3/historical-candle/{encoded_key}/{unit}/{value}/{today}/{from_date}'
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


@lru_cache(maxsize=1)
def get_provider():
    provider = os.getenv('MARKET_DATA_PROVIDER', 'upstox').lower()
    if provider == 'demo':
        return DemoMarketDataProvider()
    if provider == 'upstox':
        return UpstoxMarketDataProvider()
    if provider == 'twelvedata':
        return TwelveDataProvider()
    raise MarketDataError(f'Unsupported MARKET_DATA_PROVIDER: {provider}')
