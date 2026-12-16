import os
from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase
from rest_framework.test import APIClient
import pandas as pd

from .analytics import analyze_market_structure
from .institutional import _participant_positions
from .services import MarketDataError, UpstoxMarketDataProvider, YahooFinanceProvider, get_provider


class UpstoxMarketDataTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        get_provider.cache_clear()

    def tearDown(self):
        cache.clear()
        get_provider.cache_clear()

    def test_missing_access_token_is_an_explicit_provider_error(self):
        with patch.dict(os.environ, {'UPSTOX_ACCESS_TOKEN': ''}):
            provider = UpstoxMarketDataProvider()
            with self.assertRaisesMessage(MarketDataError, 'UPSTOX_ACCESS_TOKEN is not configured.'):
                provider._request('https://api.upstox.com/v2/market-quote/quotes')

    def test_overview_uses_provider_quotes_instead_of_sample_prices(self):
        provider = UpstoxMarketDataProvider()
        instrument_keys = {
            'SBIN': 'NSE_EQ|SBIN',
            'NIFTY 50': 'NSE_INDEX|Nifty 50',
            'BANK NIFTY': 'NSE_INDEX|Nifty Bank',
            'SENSEX': 'BSE_INDEX|SENSEX',
            'INDIA VIX': 'NSE_INDEX|India VIX',
        }
        provider._instruments = lambda: instrument_keys
        provider._quotes = lambda keys: {
            'NSE_EQ:SBIN': {
                'instrument_token': 'NSE_EQ|SBIN',
                'last_price': 100.0,
                'net_change': 2.0,
                'volume': 1500,
                'ohlc': {'close': 98.0, 'high': 101.0, 'low': 97.0},
            },
            'NSE_INDEX:Nifty 50': {
                'instrument_token': 'NSE_INDEX|Nifty 50',
                'last_price': 25000,
                'net_change': 250,
                'ohlc': {'close': 24750},
            },
        }

        with patch.dict(os.environ, {'UPSTOX_ACCESS_TOKEN': 'test-token'}):
            provider.access_token = 'test-token'
            payload = provider.overview()

        self.assertEqual(payload['source'], 'upstox')
        self.assertEqual(payload['stocks'][0]['symbol'], 'SBIN')
        self.assertEqual(payload['stocks'][0]['price'], 100.0)
        self.assertEqual(payload['stocks'][0]['change'], 2.04)
        self.assertEqual(payload['indices'][0]['value'], 25000)
        self.assertTrue(payload['sectors'])
        self.assertIn('averages of tracked stocks', payload['disclaimer'])

    def test_order_flow_calculates_bid_ask_depth_imbalance(self):
        provider = UpstoxMarketDataProvider()
        provider.access_token = 'test-token'
        provider._instruments = lambda: {'SBIN': 'NSE_EQ|SBIN'}
        provider._quotes = lambda keys: {
            'NSE_EQ:SBIN': {
                'instrument_token': 'NSE_EQ|SBIN',
                'last_price': 100.0,
                'volume': 25000,
                'depth': {
                    'buy': [
                        {'price': 99.9, 'quantity': 400, 'orders': 4},
                        {'price': 99.8, 'quantity': 300, 'orders': 3},
                    ],
                    'sell': [
                        {'price': 100.1, 'quantity': 100, 'orders': 1},
                        {'price': 100.2, 'quantity': 200, 'orders': 2},
                    ],
                },
            },
        }

        result = provider.order_flow('SBIN')

        self.assertEqual(result['total_bid_quantity'], 700)
        self.assertEqual(result['total_ask_quantity'], 300)
        self.assertEqual(result['depth_imbalance_percent'], 40.0)
        self.assertEqual(result['interpretation'], 'bid-side depth stronger')
        self.assertIn('do not identify the trader', result['disclaimer'])

    def test_overview_endpoint_does_not_fall_back_to_demo_on_provider_error(self):
        with patch.dict(os.environ, {'MARKET_DATA_PROVIDER': 'upstox', 'UPSTOX_ACCESS_TOKEN': ''}):
            response = APIClient().get('/api/market/overview/')

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.data['source'], 'upstox')
        self.assertIn('not configured', response.data['detail'])

    def test_candles_use_historical_provider_data_in_chronological_order(self):
        provider = UpstoxMarketDataProvider()
        provider.access_token = 'test-token'
        provider._instruments = lambda: {'SBIN': 'NSE_EQ|SBIN'}
        provider._request = lambda url: {
            'candles': [
                ['2026-12-14T10:00:00+05:30', 102, 103, 101, 102, 10, 0],
                ['2026-12-14T09:45:00+05:30', 100, 103, 99, 102, 20, 0],
            ],
        }

        candles = provider.candles('SBIN', '15min', 10)

        self.assertEqual([candle['time'] for candle in candles], [
            '2026-12-14T09:45:00+05:30',
            '2026-12-14T10:00:00+05:30',
        ])
        self.assertEqual(candles[0]['volume'], 20)


class NSEParticipantPositionTests(SimpleTestCase):
    def test_participant_csv_parses_total_long_and_short_contracts(self):
        report_response = type('Response', (), {
            'json': lambda self: {
                'PreviousDay': [{
                    'fileKey': 'FO-PARTICIPANTWISE-OI',
                    'fileActlName': 'fao_participant_oi_11122026.csv',
                    'tradingDate': '11-Dec-2026',
                }],
            },
        })()
        csv_response = type('Response', (), {
            'content': (
                b'"Participant wise Open Interest as on Dec 11, 2026"\n'
                b'Client Type,Total Long Contracts,Total Short Contracts,Future Index Long,Future Index Short,Future Stock Long,Future Stock Short\n'
                b'FII,600,400,80,120,200,100\n'
            ),
        })()
        with patch('market.institutional._get', side_effect=[report_response, csv_response]):
            data = _participant_positions()

        self.assertEqual(data['as_of'], '11-Dec-2026')
        self.assertEqual(data['rows'][0]['participant'], 'FII')
        self.assertEqual(data['rows'][0]['net_position'], 200)
        self.assertEqual(data['rows'][0]['futures_index_short'], 120)



class MarketStructureAnalyticsTests(SimpleTestCase):
    def test_structure_analysis_returns_price_action_categories(self):
        candles = [
            {'time': i, 'open': o, 'high': h, 'low': l, 'close': close, 'volume': 1000}
            for i, (o, h, l, close) in enumerate([
                (100, 102, 98, 100),
                (100, 103, 99, 102),
                (102, 105, 101, 104),
                (104, 108, 103, 106),
                (106, 110, 105, 108),
                (108, 109, 104, 105),
                (105, 106, 100, 102),
                (102, 103, 96, 98),
                (98, 100, 90, 94),
                (94, 97, 93, 96),
                (96, 99, 95, 98),
                (98, 112, 97, 111),
                (109, 116, 108, 109),
                (109, 111, 105, 106),
                (106, 108, 103, 104),
                (104, 106, 101, 102),
            ])
        ]

        result = analyze_market_structure(candles)

        self.assertIn('order_blocks', result)
        self.assertIn('structure_breaks', result)
        self.assertIn('fair_value_gaps', result)
        self.assertIn('liquidity_sweeps', result)
        self.assertTrue(any(item['type'] == 'BOS' for item in result['structure_breaks']))
        self.assertTrue(any(item['side'] == 'bullish' for item in result['order_blocks']))
        self.assertTrue(any('buy-side' in item['side'] for item in result['liquidity_sweeps']))
        self.assertIn('cannot identify', result['disclaimer'])



class ProviderSelectionTests(SimpleTestCase):
    def setUp(self):
        get_provider.cache_clear()

    def tearDown(self):
        get_provider.cache_clear()

    def test_only_upstox_and_yahoo_are_available(self):
        self.assertEqual(get_provider('upstox').name, 'upstox')
        self.assertEqual(get_provider('yahoo').name, 'yahoo')
        with self.assertRaisesMessage(MarketDataError, 'Choose upstox or yahoo'):
            get_provider('demo')

    def test_demo_provider_is_rejected_by_market_overview_endpoint(self):
        response = APIClient().get('/api/market/overview/?provider=demo')

        self.assertEqual(response.status_code, 503)
        self.assertIn('Choose upstox or yahoo', response.data['detail'])

    def test_yahoo_provider_has_no_order_book_endpoint(self):
        provider = get_provider('yahoo')
        self.assertFalse(hasattr(provider, 'order_flow'))


class YahooFinanceProviderTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        get_provider.cache_clear()

    def tearDown(self):
        cache.clear()
        get_provider.cache_clear()

    def test_indian_equity_and_index_symbols_are_mapped_to_yahoo_tickers(self):
        provider = YahooFinanceProvider()
        self.assertEqual(provider._ticker_symbol('SBIN'), 'SBIN.NS')
        self.assertEqual(provider._ticker_symbol('NIFTY 50'), '^NSEI')
        self.assertEqual(provider._ticker_symbol('BANK NIFTY'), '^NSEBANK')

    def test_number_rejects_missing_malformed_and_non_finite_values(self):
        provider = YahooFinanceProvider()

        self.assertEqual(provider._number('123.45'), 123.45)
        self.assertEqual(provider._number(100), 100.0)
        self.assertIsNone(provider._number(None))
        self.assertIsNone(provider._number('invalid'))
        self.assertIsNone(provider._number(float('nan')))
        self.assertIsNone(provider._number(float('inf')))
        self.assertIsNone(provider._number(float('-inf')))
        self.assertEqual(provider._number(float('nan'), 0.0), 0.0)

    def test_volume_label_handles_malformed_and_non_finite_values(self):
        provider = YahooFinanceProvider()

        self.assertEqual(provider._volume_label(1500), '2K')
        self.assertEqual(provider._volume_label(None), '0')
        self.assertEqual(provider._volume_label('invalid'), '0')
        self.assertEqual(provider._volume_label(float('nan')), '0')
        self.assertEqual(provider._volume_label(float('inf')), '0')

    def test_quote_ignores_invalid_close_rows_and_fast_info_values(self):
        provider = YahooFinanceProvider()
        frame = pd.DataFrame({
            'Close': [100.0, float('nan'), float('inf'), 105.0],
            'High': [102.0, 0.0, 0.0, 107.0],
            'Low': [99.0, 0.0, 0.0, 103.0],
            'Volume': [1000, 0, 0, 2000],
        })

        ticker = type('Ticker', (), {
            'fast_info': {
                'last_price': float('nan'),
                'previous_close': float('inf'),
                'day_high': 'invalid',
                'day_low': float('-inf'),
                'last_volume': float('nan'),
            }
        })()
        provider._history = lambda *args, **kwargs: (ticker, frame)

        quote = provider._quote('SBIN')

        self.assertEqual(quote['price'], 105.0)
        self.assertEqual(quote['change'], 5.0)
        self.assertEqual(quote['high'], 107.0)
        self.assertEqual(quote['low'], 103.0)
        self.assertEqual(quote['volume'], '2K')

    def test_quote_rejects_history_without_any_valid_close(self):
        provider = YahooFinanceProvider()
        frame = pd.DataFrame({
            'Close': [float('nan'), float('inf'), -10.0],
            'High': [0.0, 0.0, 0.0],
            'Low': [0.0, 0.0, 0.0],
            'Volume': [0, 0, 0],
        })
        provider._history = lambda *args, **kwargs: (None, frame)

        with self.assertRaisesMessage(MarketDataError, 'invalid price'):
            provider._quote('SBIN')

    def test_candles_filter_invalid_ohlc_and_normalize_invalid_volume(self):
        provider = YahooFinanceProvider()
        index = pd.date_range(
            '2026-12-14 09:15',
            periods=3,
            freq='15min',
            tz='Asia/Kolkata',
        )
        frame = pd.DataFrame(
            {
                'Open': [100.0, float('nan'), 102.0],
                'High': [102.0, 103.0, 104.0],
                'Low': [99.0, 100.0, 101.0],
                'Close': [101.0, 102.0, 103.0],
                'Volume': [1000, 1200, float('nan')],
            },
            index=index,
        )
        provider._history = lambda *args, **kwargs: (None, frame)

        candles = provider.candles('SBIN', '15min', 10)

        self.assertEqual(len(candles), 2)
        self.assertEqual(candles[-1]['close'], 103.0)
        self.assertEqual(candles[-1]['volume'], 0)

    def test_candles_are_normalized_from_yahoo_history(self):
        provider = YahooFinanceProvider()
        index = pd.date_range(
            '2026-12-14 09:15',
            periods=3,
            freq='15min',
            tz='Asia/Kolkata',
        )
        frame = pd.DataFrame(
            {
                'Open': [100.0, 101.0, 102.0],
                'High': [102.0, 103.0, 104.0],
                'Low': [99.0, 100.0, 101.0],
                'Close': [101.0, 102.0, 103.0],
                'Volume': [1000, 1200, 1400],
            },
            index=index,
        )
        provider._history = lambda *args, **kwargs: (None, frame)

        candles = provider.candles('SBIN', '15min', 10)

        self.assertEqual(len(candles), 3)
        self.assertEqual(candles[-1]['close'], 103.0)
        self.assertEqual(candles[-1]['volume'], 1400)
        self.assertIn('+05:30', candles[-1]['time'])

    def test_yahoo_order_flow_endpoint_says_depth_is_not_supported(self):
        response = APIClient().get('/api/market/order-flow/SBIN/?provider=yahoo')

        self.assertEqual(response.status_code, 501)
        self.assertFalse(response.data['supported'])
        self.assertIn('does not provide', response.data['detail'])
