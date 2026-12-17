import unittest
import os
import gzip
import json
from io import StringIO
from unittest.mock import Mock, patch
from requests import RequestException

from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings
from rest_framework.test import APIClient
import pandas as pd

from .analytics import analyze_market_structure
from .institutional import _participant_positions
from .services import MarketDataError, UpstoxMarketDataProvider, YahooFinanceProvider, _parse_candle_cursor, get_provider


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

    def test_nifty50_candles_use_canonical_upstox_index_key_when_master_alias_is_missing(self):
        provider = UpstoxMarketDataProvider()
        provider.access_token = 'test-token'
        provider._instruments = lambda: {'BANK NIFTY': 'NSE_INDEX|Nifty Bank'}
        requested = {}
        provider._request = lambda url, *args, **kwargs: requested.update({'url': url}) or {
            'candles': [['2026-12-18T09:15:00+05:30', 25000, 25010, 24990, 25005, 1000]]
        }

        candles = provider.candles('NIFTY 50', interval='15min', outputsize=10)

        self.assertIn('NSE_INDEX%7CNifty%2050', requested['url'])
        self.assertEqual(candles[0]['close'], 25005.0)

    def test_nifty50_candles_still_prefer_provider_master_key_when_present(self):
        provider = UpstoxMarketDataProvider()
        provider.access_token = 'test-token'
        provider._instruments = lambda: {'NIFTY 50': 'NSE_INDEX|Nifty 50 custom'}
        requested = {}
        provider._request = lambda url, *args, **kwargs: requested.update({'url': url}) or {'candles': []}

        provider.candles('NIFTY 50', interval='15min', outputsize=10)

        self.assertIn('NSE_INDEX%7CNifty%2050%20custom', requested['url'])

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


class UpstoxDerivativeHistoryInstrumentTests(SimpleTestCase):
    def test_margin_master_normalizes_commodity_and_currency_underlying_types(self):
        cache.delete('tradex_upstox_margin_instrument_master_v1')
        provider = UpstoxMarketDataProvider()
        response = Mock()
        response.content = gzip.compress(json.dumps([
            {
                'segment': 'MCX_FO', 'instrument_type': 'FUT',
                'instrument_key': 'MCX_FO|GOLDM', 'trading_symbol': 'GOLDM FUT',
                'underlying_type': 'COM', 'underlying_symbol': 'GOLD',
                'lot_size': 100, 'expiry': '2027-01-05',
            },
            {
                'segment': 'NCD_FO', 'instrument_type': 'FUT',
                'instrument_key': 'NCD_FO|USDINR', 'trading_symbol': 'USDINR FUT',
                'underlying_type': 'CUR', 'underlying_symbol': 'USDINR',
                'lot_size': 1000, 'expiry': '2027-01-27',
            },
        ]).encode('utf-8'))
        response.raise_for_status = Mock()
        provider.session.get = Mock(return_value=response)
        rows = provider._margin_instrument_master()
        by_key = {item['instrument_key']: item for item in rows}
        self.assertEqual(by_key['MCX_FO|GOLDM']['underlying_type'], 'COMMODITY')
        self.assertEqual(by_key['NCD_FO|USDINR']['underlying_type'], 'CURRENCY')
        self.assertEqual(by_key['MCX_FO|GOLDM']['expiry'], '2027-01-05')
        cache.delete('tradex_upstox_margin_instrument_master_v1')

    def test_instrument_lookup_includes_contract_specific_mcx_and_currency_futures(self):
        cache.delete('tradex_upstox_instrument_keys_v3')
        provider = UpstoxMarketDataProvider()
        response = Mock()
        response.content = gzip.compress(json.dumps([
            {
                'segment': 'MCX_FO',
                'instrument_type': 'FUT',
                'trading_symbol': 'GOLDM 05 JAN 27 FUT',
                'instrument_key': 'MCX_FO|GOLDM',
            },
            {
                'segment': 'MCX_FO',
                'instrument_type': 'CE',
                'trading_symbol': 'GOLDM 05 JAN 27 CE',
                'instrument_key': 'MCX_FO|GOLDM_CE',
            },
            {
                'segment': 'NCD_FO',
                'instrument_type': 'FUT',
                'trading_symbol': 'USDINR 27 JAN 27 FUT',
                'instrument_key': 'NCD_FO|USDINR',
            },
        ]).encode('utf-8'))
        provider.session.get = Mock(side_effect=[response, RequestException('optional global list unavailable')])
        mapping = provider._instruments()
        self.assertEqual(mapping['GOLDM 05 JAN 27 FUT'], 'MCX_FO|GOLDM')
        self.assertEqual(mapping['USDINR 27 JAN 27 FUT'], 'NCD_FO|USDINR')
        self.assertNotIn('GOLDM 05 JAN 27 CE', mapping)
        cache.delete('tradex_upstox_instrument_keys_v3')


class UpstoxFundsMarginTests(unittest.TestCase):

    def test_funds_and_margin_uses_v3_api_version_header(self):
        provider = UpstoxMarketDataProvider()
        provider.access_token = 'test-token'
        response = Mock()
        response.json.return_value = {'status': 'success', 'data': {'available_to_trade': {'total': 1234.5}}}
        provider.session.get = Mock(return_value=response)

        result = provider.funds_and_margin()

        self.assertEqual(result['available_to_trade']['total'], 1234.5)
        kwargs = provider.session.get.call_args.kwargs
        self.assertEqual(kwargs['headers']['Api-Version'], '3.0')
        self.assertEqual(kwargs['headers']['Authorization'], 'Bearer test-token')
        self.assertTrue(kwargs['url'] if 'url' in kwargs else provider.session.get.call_args.args[0].endswith('/v3/user/get-funds-and-margin'))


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


from unittest.mock import Mock


class MarketBreadthAndDiagnosticsTests(SimpleTestCase):
    def setUp(self):
        self.provider = Mock()
        self.provider.name = 'upstox'
        self.provider.candles.return_value = [
            {'time': '2026-12-14T10:15:00+05:30', 'close': 25010},
        ]
        self.provider.overview.return_value = {
            'source': 'upstox',
            'updated_at': '2026-12-14T10:15:00+05:30',
            'stocks': [
                {'symbol': 'A', 'sector': 'IT', 'change': 2.0},
                {'symbol': 'B', 'sector': 'IT', 'change': -1.0},
                {'symbol': 'C', 'sector': 'Banks', 'change': 0.0},
            ],
        }

    @patch('market.views.get_provider')
    def test_provider_health_reports_provider_timestamp_and_capabilities(self, get_provider_mock):
        get_provider_mock.return_value = self.provider
        response = APIClient().get('/api/market/provider-health/?provider=upstox')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'CONNECTED')
        self.assertEqual(response.data['last_candle_at'], '2026-12-14T10:15:00+05:30')
        self.assertGreaterEqual(response.data['request_latency_ms'], 0)
        self.assertFalse(response.data['capabilities']['order_execution'])

    @patch('market.views.get_provider')
    def test_market_breadth_is_limited_to_returned_universe(self, get_provider_mock):
        get_provider_mock.return_value = self.provider
        response = APIClient().get('/api/market/breadth/?provider=upstox')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['universe_size'], 3)
        self.assertEqual(response.data['advancers'], 1)
        self.assertEqual(response.data['decliners'], 1)
        self.assertEqual(response.data['unchanged'], 1)

    @patch('market.views.get_provider')
    def test_sector_heatmap_computes_constituent_breadth(self, get_provider_mock):
        get_provider_mock.return_value = self.provider
        response = APIClient().get('/api/market/sector-heatmap/?provider=upstox')
        self.assertEqual(response.status_code, 200)
        it = next(item for item in response.data['sectors'] if item['sector'] == 'IT')
        self.assertEqual(it['constituent_count'], 2)
        self.assertEqual(it['advancers'], 1)
        self.assertEqual(it['decliners'], 1)


class UpstoxGlobalInstrumentsTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    def test_global_index_quote_is_added_with_provider_latency_metadata(self):
        provider = UpstoxMarketDataProvider()
        provider.access_token = 'test-token'
        provider._instruments = lambda: {
            'SBIN': 'NSE_EQ|SBIN',
            'NIFTY 50': 'NSE_INDEX|Nifty 50',
            'GIFT NIFTY': 'GLOBAL_INDEX|SGX NIFTY',
        }
        cache.set('tradex_upstox_global_index_meta_v1', [{
            'name': 'GIFT NIFTY',
            'trading_symbol': 'SGX NIFTY',
            'instrument_key': 'GLOBAL_INDEX|SGX NIFTY',
            'country': 'India',
            'latency': '120 Seconds',
        }], timeout=60)
        provider._quotes = lambda keys: {
            'NSE_EQ:SBIN': {
                'instrument_token': 'NSE_EQ|SBIN',
                'last_price': 100,
                'net_change': 1,
                'ohlc': {'close': 99},
            },
            'GLOBAL_INDEX:SGX NIFTY': {
                'instrument_token': 'GLOBAL_INDEX|SGX NIFTY',
                'last_price': 25010,
                'net_change': 10,
                'ohlc': {'close': 25000},
            },
        }
        with patch.dict(os.environ, {'UPSTOX_ACCESS_TOKEN': 'test-token'}):
            payload = provider.overview()
        gift = next(item for item in payload['indices'] if item['symbol'] == 'GIFT NIFTY')
        self.assertEqual(gift['value'], 25010)
        self.assertEqual(gift['source_latency'], '120 Seconds')
        self.assertEqual(gift['country'], 'India')


class MarketInternalsCalculationTests(SimpleTestCase):
    @staticmethod
    def candles(prices, volumes=None):
        rows = []
        volumes = volumes or [1000] * len(prices)
        for index, close in enumerate(prices):
            rows.append({
                'time': f'2026-01-{index + 1:02d}',
                'open': close - 0.5,
                'high': close + 1,
                'low': close - 1,
                'close': close,
                'volume': volumes[index],
            })
        return rows

    def test_twenty_session_high_low_volume_and_relative_strength(self):
        from .internals import summarize_market_internals

        leader_prices = [100 + index for index in range(24)] + [140]
        leader_volumes = [1000] * 24 + [3000]
        laggard_prices = [200 - index for index in range(24)] + [160]
        benchmark_prices = [1000 + index for index in range(25)]

        result = summarize_market_internals(
            {
                'LEADER': self.candles(leader_prices, leader_volumes),
                'LAGGARD': self.candles(laggard_prices),
            },
            self.candles(benchmark_prices),
        )

        leader = next(row for row in result['results'] if row['symbol'] == 'LEADER')
        laggard = next(row for row in result['results'] if row['symbol'] == 'LAGGARD')
        self.assertTrue(leader['new_20_session_high'])
        self.assertTrue(leader['volume_surge_1_5x'])
        self.assertEqual(leader['volume_vs_previous_20_session_average'], 3.0)
        self.assertGreater(leader['relative_strength_vs_nifty_percent'], 0)
        self.assertTrue(laggard['new_20_session_low'])
        self.assertEqual(result['new_20_session_highs'], 1)
        self.assertEqual(result['new_20_session_lows'], 1)
        self.assertEqual(result['volume_surge_1_5x_count'], 1)

    def test_short_history_is_reported_as_ineligible_not_filled(self):
        from .internals import summarize_market_internals

        candles = self.candles([100 + index for index in range(10)])
        result = summarize_market_internals({'SHORT': candles}, candles)
        self.assertEqual(result['eligible_symbols'], 0)
        self.assertEqual(result['results'], [])
        self.assertIn('Need at least 21', result['errors'][0]['detail'])


class MarketInternalsAPITests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    def test_endpoint_reports_only_provider_returned_symbol_history(self):
        candles = MarketInternalsCalculationTests.candles([100 + index for index in range(24)] + [130])

        class Provider:
            name = 'yahoo'

            def overview(self):
                return {'stocks': [{'symbol': 'SBIN'}, {'symbol': 'INFY'}]}

            def candles(self, symbol, interval, outputsize):
                self.asserted = (interval, outputsize)
                return candles

        provider = Provider()
        with patch('market.views.get_provider', return_value=provider):
            response = APIClient().get('/api/market/market-internals/?provider=yahoo')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['source'], 'yahoo')
        self.assertEqual(response.data['coverage']['requested'], 2)
        self.assertEqual(response.data['coverage']['eligible'], 2)
        self.assertEqual({row['symbol'] for row in response.data['results']}, {'SBIN', 'INFY'})
        self.assertIn('latest daily candle may be incomplete', response.data['caveat'])

    def test_unknown_custom_symbols_are_rejected(self):
        class Provider:
            name = 'yahoo'

            def overview(self):
                return {'stocks': [{'symbol': 'SBIN'}]}

        with patch('market.views.get_provider', return_value=Provider()):
            response = APIClient().get('/api/market/market-internals/?provider=yahoo&symbols=UNKNOWN')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data['unsupported_symbols'], ['UNKNOWN'])


class UpstoxRetryPolicyTests(SimpleTestCase):
    def test_session_retries_only_gets_and_has_a_bounded_attempt_budget(self):
        provider = UpstoxMarketDataProvider()
        retry = provider.session.get_adapter('https://').max_retries
        self.assertEqual(retry.total, 2)
        self.assertEqual(retry.backoff_factor, 0.35)
        self.assertIn(429, retry.status_forcelist)
        self.assertEqual(retry.allowed_methods, frozenset({'GET'}))

    def test_unauthorized_response_has_a_safe_actionable_error(self):
        import requests

        provider = UpstoxMarketDataProvider()
        provider.access_token = 'not-logged'
        response = requests.Response()
        response.status_code = 401
        response.url = 'https://api.upstox.com/test'
        with patch.object(provider.session, 'get', return_value=response):
            with self.assertRaisesMessage(MarketDataError, 'rejected the access token'):
                provider._request('https://api.upstox.com/test')

    def test_rate_limit_response_explains_retry_exhaustion(self):
        import requests

        provider = UpstoxMarketDataProvider()
        provider.access_token = 'not-logged'
        response = requests.Response()
        response.status_code = 429
        response.url = 'https://api.upstox.com/test'
        with patch.object(provider.session, 'get', return_value=response):
            with self.assertRaisesMessage(MarketDataError, 'rate limit reached after bounded retries'):
                provider._request('https://api.upstox.com/test')


from datetime import date, datetime
from zoneinfo import ZoneInfo
from .calendar import market_calendar, nse_session_status


class NSECalendarTests(SimpleTestCase):
    def test_calendar_contains_official_2026_holidays_only(self):
        payload = market_calendar(2026, today=date(2026, 12, 15))
        self.assertEqual(payload['status'], 'AVAILABLE')
        self.assertEqual(len(payload['holidays']), 16)
        christmas = next(item for item in payload['holidays'] if item['date'] == '2026-12-25')
        self.assertEqual(christmas['status'], 'UPCOMING')
        self.assertIn('EQUITY', christmas['segments'])
        self.assertIn('F&O', christmas['segments'])

    def test_calendar_does_not_invent_2027_holidays(self):
        payload = market_calendar(2027, today=date(2026, 12, 15))
        self.assertEqual(payload['status'], 'NOT_PUBLISHED_IN_THIS_DATASET')
        self.assertEqual(payload['holidays'], [])
        self.assertIn(2026, payload['available_years'])




    def test_cash_equity_only_addendum_does_not_close_fo_segment(self):
        moment = datetime(2026, 1, 15, 10, 0, tzinfo=ZoneInfo('Asia/Kolkata'))
        result = nse_session_status(moment)
        self.assertEqual(result['segment_status']['EQUITY']['status'], 'CLOSED')
        self.assertEqual(result['segment_status']['F&O']['status'], 'OPEN')
        self.assertEqual(result['segment_status']['EQUITY']['holiday']['circular'], 'NSE/CMTR/72260 dated 2026-01-12')
        self.assertIsNone(result['segment_status']['F&O']['holiday'])

    def test_nse_session_status_respects_weekends_and_holidays(self):
        weekend = datetime(2026, 12, 19, 11, 0, tzinfo=ZoneInfo('Asia/Kolkata'))
        self.assertEqual(nse_session_status(weekend)['status'], 'CLOSED')
        holiday = datetime(2026, 12, 25, 11, 0, tzinfo=ZoneInfo('Asia/Kolkata'))
        self.assertEqual(nse_session_status(holiday)['status'], 'CLOSED')

    def test_nse_session_status_handles_regular_session_and_special_session(self):
        regular = datetime(2026, 12, 15, 10, 0, tzinfo=ZoneInfo('Asia/Kolkata'))
        self.assertEqual(nse_session_status(regular)['status'], 'OPEN')
        muhurat = datetime(2026, 11, 8, 10, 0, tzinfo=ZoneInfo('Asia/Kolkata'))
        self.assertEqual(nse_session_status(muhurat)['status'], 'SPECIAL_SESSION')

    def test_calendar_api_returns_available_year_and_unknown_year_explicitly(self):
        client = APIClient()
        available = client.get('/api/market/calendar/?year=2026')
        self.assertEqual(available.status_code, 200)
        self.assertEqual(available.data['year'], 2026)
        unknown = client.get('/api/market/calendar/?year=2027')
        self.assertEqual(unknown.status_code, 404)
        self.assertEqual(unknown.data['status'], 'NOT_PUBLISHED_IN_THIS_DATASET')
        invalid = client.get('/api/market/calendar/?year=not-a-year')
        self.assertEqual(invalid.status_code, 400)


from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.test import TransactionTestCase, override_settings
from rest_framework.authtoken.models import Token

from config.asgi import application
from .streaming import market_tick_group_name, subscription_message, upstox_websocket_headers


class MarketStreamingProtocolTests(SimpleTestCase):
    def test_subscription_payload_is_binary_json_with_requested_mode(self):
        import json
        payload = json.loads(subscription_message(['NSE_INDEX|Nifty 50'], 'ltpc').decode('utf-8'))
        self.assertEqual(payload['method'], 'sub')
        self.assertEqual(payload['data']['mode'], 'ltpc')
        self.assertEqual(payload['data']['instrumentKeys'], ['NSE_INDEX|Nifty 50'])
        self.assertTrue(payload['guid'])

    def test_subscription_payload_rejects_unknown_mode(self):
        with self.assertRaises(ValueError):
            subscription_message(['NSE_INDEX|Nifty 50'], 'unknown')

    def test_group_names_are_stable_and_safe_for_channels(self):
        first = market_tick_group_name('NSE_INDEX|Nifty 50')
        second = market_tick_group_name('NSE_INDEX|Nifty 50')
        self.assertEqual(first, second)
        self.assertRegex(first, r'^tradex_market_tick_[a-f0-9]{32}$')


    def test_upstox_websocket_headers_include_bearer_and_accept(self):
        headers = upstox_websocket_headers('read-only-test-token')
        self.assertIn('Authorization: Bearer read-only-test-token', headers)
        self.assertIn('Accept: */*', headers)

    def test_websocket_headers_reject_empty_credentials(self):
        with self.assertRaises(ValueError):
            upstox_websocket_headers('')


@override_settings(TRADEX_STREAM_INSTRUMENT_KEYS=['NSE_INDEX|Nifty 50'])
class MarketTickConsumerTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        user = get_user_model().objects.create_user(username='stream-user', password='safe-password-123')
        self.token = Token.objects.create(user=user)

    def test_stream_requires_valid_token_before_subscribe(self):
        async def scenario():
            communicator = WebsocketCommunicator(application, '/ws/market/', headers=[(b'host', b'localhost'), (b'origin', b'http://localhost')])
            connected, _ = await communicator.connect()
            self.assertTrue(connected)
            greeting = await communicator.receive_json_from()
            self.assertEqual(greeting['status'], 'AUTH_REQUIRED')
            await communicator.send_json_to({'action': 'subscribe', 'instruments': ['NSE_INDEX|Nifty 50']})
            error = await communicator.receive_json_from()
            self.assertEqual(error['type'], 'error')
            close_event = await communicator.receive_output()
            self.assertEqual(close_event['type'], 'websocket.close')
            self.assertEqual(close_event['code'], 4401)

        async_to_sync(scenario)()

    def test_authenticated_client_can_subscribe_receive_tick_and_unsubscribe(self):
        async def scenario():
            communicator = WebsocketCommunicator(application, '/ws/market/', headers=[(b'host', b'localhost'), (b'origin', b'http://localhost')])
            connected, _ = await communicator.connect()
            self.assertTrue(connected)
            await communicator.receive_json_from()
            await communicator.send_json_to({'action': 'authenticate', 'token': self.token.key})
            auth = await communicator.receive_json_from()
            self.assertEqual(auth['status'], 'AUTHENTICATED')

            instrument = 'NSE_INDEX|Nifty 50'
            await communicator.send_json_to({'action': 'subscribe', 'instruments': [instrument]})
            subscribed = await communicator.receive_json_from()
            self.assertEqual(subscribed['status'], 'OK')

            await get_channel_layer().group_send(
                market_tick_group_name(instrument),
                {'type': 'market.tick', 'payload': {'type': 'tick', 'instrument_key': instrument, 'ltp': 25000}},
            )
            tick = await communicator.receive_json_from()
            self.assertEqual(tick['instrument_key'], instrument)
            self.assertEqual(tick['ltp'], 25000)

            await communicator.send_json_to({'action': 'unsubscribe', 'instruments': [instrument]})
            unsubscribed = await communicator.receive_json_from()
            self.assertEqual(unsubscribed['action'], 'unsubscribe')
            await communicator.disconnect()

        async_to_sync(scenario)()

    def test_client_cannot_subscribe_outside_server_allowlist(self):
        async def scenario():
            communicator = WebsocketCommunicator(application, '/ws/market/', headers=[(b'host', b'localhost'), (b'origin', b'http://localhost')])
            await communicator.connect()
            await communicator.receive_json_from()
            await communicator.send_json_to({'action': 'authenticate', 'token': self.token.key})
            await communicator.receive_json_from()
            await communicator.send_json_to({'action': 'subscribe', 'instruments': ['NSE_EQ|NOT-ALLOWED']})
            result = await communicator.receive_json_from()
            self.assertEqual(result['type'], 'error')
            self.assertIn('not enabled', result['detail'])
            await communicator.disconnect()

        async_to_sync(scenario)()


class UpstoxV3ProtobufDecoderTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        try:
            from upstox_client.feeder.proto import MarketDataFeedV3_pb2
        except ImportError as exc:
            raise unittest.SkipTest('Install backend/requirements-streaming.txt to run Upstox V3 Protobuf tests.') from exc
        cls.proto = MarketDataFeedV3_pb2

    def test_decoder_normalizes_index_ltpc_tick(self):
        response = self.proto.FeedResponse()
        feed = response.feeds['NSE_INDEX|Nifty 50']
        feed.ltpc.ltp = 25123.5
        feed.ltpc.cp = 25000.0
        feed.ltpc.ltt = 1797313500000
        feed.ltpc.ltq = 1
        response.currentTs = 1797313501000

        from .streaming import decode_upstox_feed
        ticks = decode_upstox_feed(response.SerializeToString())

        self.assertEqual(len(ticks), 1)
        tick = ticks[0]
        self.assertEqual(tick['instrument_key'], 'NSE_INDEX|Nifty 50')
        self.assertEqual(tick['ltp'], 25123.5)
        self.assertEqual(tick['close_price'], 25000.0)
        self.assertEqual(tick['last_trade_quantity'], 1)
        self.assertEqual(tick['mode'], 'ltpc')
        self.assertTrue(tick['exchange_timestamp'])

    def test_decoder_normalizes_full_feed_depth_greeks_and_ohlc(self):
        response = self.proto.FeedResponse()
        feed = response.feeds['NSE_FO|NIFTY_TEST']
        full = feed.fullFeed.marketFF
        full.ltpc.ltp = 112.5
        full.ltpc.cp = 108.0
        full.ltpc.ltt = 1797313500000
        full.vtt = 120000
        full.oi = 450000
        full.iv = 0.18
        full.optionGreeks.delta = 0.52
        full.optionGreeks.gamma = 0.001
        full.optionGreeks.theta = -4.2
        full.optionGreeks.vega = 8.5
        quote = full.marketLevel.bidAskQuote.add()
        quote.bidQ = 100
        quote.bidP = 112.0
        quote.askQ = 80
        quote.askP = 113.0
        candle = full.marketOHLC.ohlc.add()
        candle.interval = '1d'
        candle.open = 110
        candle.high = 115
        candle.low = 109
        candle.close = 112.5
        candle.vol = 120000
        candle.ts = 1797313500000
        response.currentTs = 1797313501000

        from .streaming import decode_upstox_feed
        ticks = decode_upstox_feed(response.SerializeToString())

        self.assertEqual(len(ticks), 1)
        tick = ticks[0]
        self.assertEqual(tick['mode'], 'full')
        self.assertEqual(tick['total_traded_volume'], 120000)
        self.assertEqual(tick['open_interest'], 450000)
        self.assertAlmostEqual(tick['implied_volatility'], 0.18)
        self.assertEqual(tick['greeks']['delta'], 0.52)
        self.assertEqual(tick['market_depth'][0]['bid_quantity'], 100)
        self.assertEqual(tick['market_depth'][0]['ask_price'], 113.0)
        self.assertEqual(tick['ohlc'][0]['interval'], '1d')
        self.assertEqual(tick['ohlc'][0]['volume'], 120000)

    def test_decoder_ignores_market_info_packet_without_instrument_feeds(self):
        response = self.proto.FeedResponse()
        response.marketInfo.segmentStatus['NSE_INDEX'] = self.proto.NORMAL_OPEN
        from .streaming import decode_upstox_feed
        self.assertEqual(decode_upstox_feed(response.SerializeToString()), [])


class UpstoxFullMarketQuotesV3Tests(SimpleTestCase):
    def test_full_market_quotes_uses_v3_snapshot_endpoint_and_deduplicates_keys(self):
        provider = UpstoxMarketDataProvider()
        provider.access_token = 'test-token'
        keys = ['NSE_FO|CALL1', 'NSE_FO|PUT1', 'NSE_FO|CALL1']
        response_payload = {'NSE_FO:CALL1': {'instrument_token': 'NSE_FO|CALL1'}}

        with patch.object(provider, '_request', return_value=response_payload) as request:
            result = provider.full_market_quotes(keys)

        self.assertEqual(result, response_payload)
        request.assert_called_once_with(
            'https://api.upstox.com/v3/market-quote/quotes',
            {'instrument_key': 'NSE_FO|CALL1,NSE_FO|PUT1'},
        )

    def test_full_market_quotes_rejects_more_than_500_contracts(self):
        provider = UpstoxMarketDataProvider()
        provider.access_token = 'test-token'
        with self.assertRaisesMessage(MarketDataError, 'at most 500 instrument keys'):
            provider.full_market_quotes([f'NSE_FO|{index}' for index in range(501)])

    def test_full_market_quotes_empty_list_does_not_call_upstox(self):
        provider = UpstoxMarketDataProvider()
        provider.access_token = 'test-token'
        with patch.object(provider, '_request') as request:
            self.assertEqual(provider.full_market_quotes([]), {})
        request.assert_not_called()




class YahooRetryAndCircuitBreakerTests(SimpleTestCase):
    def test_transient_history_failure_retries_then_recovers(self):
        provider = YahooFinanceProvider()
        provider.retry_attempts = 3
        provider.retry_backoff = 0
        frame = pd.DataFrame({'Close': [100.0]})
        ticker = Mock()
        ticker.history.side_effect = [TimeoutError('temporary timeout'), frame]
        yf = Mock()
        yf.Ticker.return_value = ticker
        provider._yf = lambda: yf

        with patch('market.services.time.sleep'):
            returned_ticker, returned_frame = provider._history('SBIN.NS')

        self.assertIs(returned_ticker, ticker)
        self.assertIs(returned_frame, frame)
        self.assertEqual(ticker.history.call_count, 2)
        self.assertEqual(provider._failure_count, 0)

    def test_repeated_failures_open_circuit_and_prevent_extra_requests(self):
        provider = YahooFinanceProvider()
        provider.retry_attempts = 1
        provider.circuit_threshold = 2
        provider.circuit_cooldown = 30
        ticker = Mock()
        ticker.history.side_effect = TimeoutError('network timeout')
        yf = Mock()
        yf.Ticker.return_value = ticker
        provider._yf = lambda: yf

        with self.assertRaisesMessage(MarketDataError, 'bounded retries'):
            provider._history('SBIN.NS')
        with self.assertRaisesMessage(MarketDataError, 'bounded retries'):
            provider._history('SBIN.NS')
        calls_after_open = ticker.history.call_count
        with self.assertRaisesMessage(MarketDataError, 'circuit is open'):
            provider._history('SBIN.NS')

        self.assertEqual(calls_after_open, 2)
        self.assertEqual(ticker.history.call_count, calls_after_open)

    def test_successful_request_resets_failure_counter(self):
        provider = YahooFinanceProvider()
        provider._failure_count = 3
        provider._circuit_open_until = 0
        ticker = Mock()
        frame = pd.DataFrame({'Close': [101.0]})
        ticker.history.return_value = frame
        yf = Mock()
        yf.Ticker.return_value = ticker
        provider._yf = lambda: yf

        provider._history('SBIN.NS')

        self.assertEqual(provider._failure_count, 0)
        self.assertEqual(provider._circuit_open_until, 0)


    def test_half_open_circuit_allows_only_one_recovery_probe(self):
        provider = YahooFinanceProvider()
        provider._circuit_open_until = 1.0
        provider._circuit_probe_in_flight = True
        with self.assertRaisesMessage(MarketDataError, 'recovery probe is already running'):
            provider._history('SBIN.NS')


import json
import logging
from django.test import RequestFactory


class StructuredRequestLoggingTests(SimpleTestCase):
    def test_request_logs_json_metadata_and_never_query_string(self):
        middleware = __import__('market.observability', fromlist=['StructuredRequestLogMiddleware']).StructuredRequestLogMiddleware(
            lambda request: __import__('django.http', fromlist=['HttpResponse']).HttpResponse('ok')
        )
        request = RequestFactory().get('/api/market/overview/?access_token=do-not-log')
        with self.assertLogs('tradex.request', level='INFO') as captured:
            response = middleware(request)
        self.assertIn('request_completed', captured.output[0])
        self.assertEqual(response['X-Request-ID'], request.tradex_request_id)
        self.assertNotIn('access_token', captured.output[0])
        self.assertNotIn('do-not-log', captured.output[0])

    def test_json_formatter_includes_safe_exception_type_only(self):
        from .observability import JsonLogFormatter
        record = logging.LogRecord('tradex.request', logging.ERROR, __file__, 1, 'request_failed', (), None)
        record.exception_type = 'TimeoutError'
        record.request_id = 'safe-id'
        rendered = JsonLogFormatter().format(record)
        event = json.loads(rendered)
        self.assertEqual(event['exception_type'], 'TimeoutError')
        self.assertEqual(event['request_id'], 'safe-id')


from django.test import TestCase


class ReadinessProbeTests(TestCase):
    def test_readiness_checks_database_and_cache_without_calling_market_provider(self):
        with patch('market.views.get_provider') as provider:
            response = APIClient().get('/api/health/ready/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'READY')
        self.assertTrue(response.data['components']['database'])
        self.assertTrue(response.data['components']['cache'])
        provider.assert_not_called()

    def test_readiness_returns_503_when_cache_is_unavailable(self):
        with patch('market.views.cache.add', side_effect=RuntimeError('cache unavailable')):
            response = APIClient().get('/api/health/ready/')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.data['status'], 'NOT_READY')
        self.assertFalse(response.data['components']['cache'])
        self.assertTrue(response.data['components']['database'])


class UpstoxMarginEstimateAdapterTests(SimpleTestCase):
    def test_margin_estimate_calls_official_read_only_margin_endpoint(self):
        provider = UpstoxMarketDataProvider()
        provider.access_token = 'test-token'
        response = Mock()
        response.json.return_value = {
            'status': 'success',
            'data': {'required_margin': 12345.0, 'final_margin': 12000.0, 'margins': []},
        }
        provider.session.post = Mock(return_value=response)
        instruments = [{
            'instrument_key': 'NSE_FO|NIFTYCE',
            'quantity': 50,
            'transaction_type': 'SELL',
            'product': 'I',
        }]

        result = provider.margin_estimate(instruments)

        self.assertEqual(result['required_margin'], 12345.0)
        provider.session.post.assert_called_once()
        args, kwargs = provider.session.post.call_args
        self.assertEqual(args[0], 'https://api.upstox.com/v2/charges/margin')
        self.assertEqual(kwargs['json'], {'instruments': instruments})
        self.assertEqual(kwargs['headers']['Authorization'], 'Bearer test-token')

    def test_margin_estimate_requires_token(self):
        provider = UpstoxMarketDataProvider()
        provider.access_token = ''
        with self.assertRaisesMessage(MarketDataError, 'UPSTOX_ACCESS_TOKEN is not configured'):
            provider.margin_estimate([])


class UpstoxMalformedMarginResponseTests(SimpleTestCase):
    def test_non_object_margin_response_becomes_provider_error(self):
        provider = UpstoxMarketDataProvider()
        provider.access_token = 'test-token'
        response = Mock()
        response.json.return_value = ['unexpected']
        provider.session.post = Mock(return_value=response)
        with self.assertRaisesMessage(MarketDataError, 'valid margin estimate'):
            provider.margin_estimate([])


class UpstoxPortfolioSnapshotAdapterTests(SimpleTestCase):
    def test_portfolio_snapshot_reads_positions_and_holdings_without_writes(self):
        provider = UpstoxMarketDataProvider()
        provider.access_token = 'test-token'
        provider._request = Mock(side_effect=[
            [{'instrument_token': 'NSE_FO|NIFTYCE', 'quantity': 50, 'pnl': 100}],
            [{'instrument_token': 'NSE_EQ|SBIN', 'quantity': 10, 'pnl': 20}],
        ])
        result = provider.portfolio_snapshot()
        self.assertEqual(len(result['positions']), 1)
        self.assertEqual(len(result['holdings']), 1)
        self.assertEqual(result['source'], 'upstox')
        self.assertEqual(provider._request.call_count, 2)
        self.assertEqual(provider._request.call_args_list[0].args[0], 'https://api.upstox.com/v2/portfolio/short-term-positions')
        self.assertEqual(provider._request.call_args_list[1].args[0], 'https://api.upstox.com/v2/portfolio/long-term-holdings')



class UpstoxFODerivativesAdapterTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    def test_option_contract_master_filters_supported_equity_and_index_derivatives(self):
        import gzip
        import json
        provider = UpstoxMarketDataProvider()
        provider.access_token = 'test-token'
        rows = [
            {
                'segment': 'NSE_FO', 'instrument_type': 'CE', 'instrument_key': 'NSE_FO|OPT1',
                'underlying_type': 'EQUITY', 'underlying_key': 'NSE_EQ|RELIANCE',
                'underlying_symbol': 'RELIANCE', 'trading_symbol': 'RELIANCE 3000 CE',
                'expiry': '2027-01-28', 'strike_price': 3000, 'lot_size': 250,
            },
            {
                'segment': 'NSE_FO', 'instrument_type': 'FUT', 'instrument_key': 'NSE_FO|FUT1',
                'underlying_type': 'INDEX', 'underlying_key': 'NSE_INDEX|Nifty Bank',
                'underlying_symbol': 'BANKNIFTY', 'trading_symbol': 'BANKNIFTY FUT',
                'expiry': '2027-01-28',
            },
            {
                'segment': 'MCX_FO', 'instrument_type': 'FUT', 'instrument_key': 'MCX_FO|GOLD',
                'underlying_type': 'COM', 'underlying_key': 'MCX_COM|GOLD',
                'underlying_symbol': 'GOLD', 'expiry': '2027-01-28',
            },
        ]
        response = Mock()
        response.content = gzip.compress(json.dumps(rows).encode())
        response.raise_for_status = Mock()
        provider.session.get = Mock(return_value=response)

        result = provider.option_contracts_for_keys(['NSE_FO|OPT1', 'NSE_FO|FUT1', 'MCX_FO|GOLD'])

        self.assertEqual(set(result), {'NSE_FO|OPT1', 'NSE_FO|FUT1'})
        self.assertEqual(result['NSE_FO|OPT1']['expiry'], '2027-01-28')
        provider.session.get.assert_called_once()

    def test_option_greeks_are_requested_in_batches_of_fifty(self):
        provider = UpstoxMarketDataProvider()
        provider.access_token = 'test-token'
        keys = [f'NSE_FO|{index}' for index in range(51)]
        provider._request = Mock(side_effect=[
            {f'NSE_FO:{index}': {'instrument_token': f'NSE_FO|{index}', 'delta': 0.5} for index in range(50)},
            {'NSE_FO:50': {'instrument_token': 'NSE_FO|50', 'delta': 0.25}},
        ])

        result = provider.option_greeks(keys)

        self.assertEqual(len(result), 51)
        self.assertEqual(provider._request.call_count, 2)
        self.assertEqual(provider._request.call_args_list[0].args[0], 'https://api.upstox.com/v3/market-quote/option-greek')
        self.assertEqual(len(provider._request.call_args_list[0].args[1]['instrument_key'].split(',')), 50)
        self.assertEqual(len(provider._request.call_args_list[1].args[1]['instrument_key'].split(',')), 1)

    def test_option_greeks_enforces_safety_limit(self):
        provider = UpstoxMarketDataProvider()
        provider.access_token = 'test-token'
        with self.assertRaisesMessage(MarketDataError, '500-contract safety limit'):
            provider.option_greeks([f'NSE_FO|{index}' for index in range(501)])


class YahooFinanceHardeningRegressionTests(SimpleTestCase):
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


class CandlePaginationTests(SimpleTestCase):
    def test_upstox_cursor_returns_only_strictly_older_candles(self):
        provider = UpstoxMarketDataProvider()
        provider.access_token = 'test-token'
        provider._instruments = lambda: {'SBIN': 'NSE_EQ|SBIN'}
        requested = []
        provider._request = lambda url: requested.append(url) or {
            'candles': [
                ['2026-12-14T10:00:00+05:30', 102, 103, 101, 102, 10, 0],
                ['2026-12-14T09:45:00+05:30', 100, 103, 99, 102, 20, 0],
            ],
        }
        candles = provider.candles('SBIN', '15min', 10, before='2026-12-14T10:00:00+05:30')
        self.assertEqual([item['time'] for item in candles], ['2026-12-14T09:45:00+05:30'])
        self.assertIn('/2026-12-14/2026-11-26', requested[0])

    def test_invalid_candle_cursor_is_rejected(self):
        with self.assertRaisesMessage(MarketDataError, 'ISO-8601 timestamp'):
            _parse_candle_cursor('not-a-date')

    def test_yahoo_cursor_uses_bounded_date_window_and_filters_newer_bars(self):
        provider = YahooFinanceProvider()
        index = pd.date_range('2026-12-14 09:15', periods=3, freq='15min', tz='Asia/Kolkata')
        frame = pd.DataFrame({
            'Open': [100.0, 101.0, 102.0], 'High': [102.0, 103.0, 104.0],
            'Low': [99.0, 100.0, 101.0], 'Close': [101.0, 102.0, 103.0],
            'Volume': [1000, 1200, 1400],
        }, index=index)
        captured = {}
        provider._history = lambda *args, **kwargs: (captured.update(kwargs) or None, frame)
        candles = provider.candles('SBIN', '15min', 10, before='2026-12-14T10:00:00+05:30')
        self.assertEqual([item['time'] for item in candles], [
            '2026-12-14T09:15:00+05:30', '2026-12-14T09:30:00+05:30', '2026-12-14T09:45:00+05:30',
        ])
        self.assertEqual(captured['start'], '2026-11-27')
        self.assertEqual(captured['end'], '2026-12-15')
        self.assertNotIn('period', captured)


class CandlePaginationAPITests(SimpleTestCase):
    @patch('market.views.get_provider')
    def test_candle_endpoint_returns_cursor_and_adjustment_policy(self, get_provider_mock):
        provider = get_provider_mock.return_value
        provider.name = 'upstox'
        provider.candles.return_value = [
            {'time': f'2026-12-14T09:{15 + index:02d}:00+05:30', 'open': 100, 'high': 101, 'low': 99, 'close': 100, 'volume': 10}
            for index in range(10)
        ]
        response = APIClient().get('/api/market/candles/SBIN/?provider=upstox&interval=15min&outputsize=10&before=2026-12-14T12:00:00%2B05:30')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data['has_more'])
        self.assertEqual(response.data['next_before'], response.data['candles'][0]['time'])
        self.assertEqual(response.data['adjustment_policy']['mode'], 'RAW_PROVIDER_OHLC')
        provider.candles.assert_called_once_with('SBIN', '15min', 10, before='2026-12-14T12:00:00+05:30')


    def test_yahoo_empty_older_page_is_not_counted_as_provider_failure(self):
        cache.clear()
        provider = YahooFinanceProvider()
        provider._yf = Mock()
        provider._yf.return_value.Ticker.return_value.history.return_value = pd.DataFrame()
        candles = provider.candles('INFY', '15min', 10, before='2026-12-14T10:00:00+05:30')
        self.assertEqual(candles, [])
        self.assertEqual(provider._failure_count, 0)
        provider._yf.return_value.Ticker.return_value.history.assert_called_once()

    @patch('market.views.get_provider')
    def test_candle_endpoint_rejects_invalid_page_size(self, get_provider_mock):
        response = APIClient().get('/api/market/candles/SBIN/?provider=upstox&outputsize=not-a-number')
        self.assertEqual(response.status_code, 400)
        get_provider_mock.assert_not_called()


class MarketStreamReliabilityTests(SimpleTestCase):
    def test_reconnect_backoff_grows_and_is_capped_with_jitter(self):
        from unittest.mock import patch
        from .streaming import reconnect_delay

        with patch('market.streaming.random.uniform', return_value=1.0) as jitter:
            self.assertEqual(reconnect_delay(1), 1.0)
            jitter.assert_called_with(0.8, 1.2)
        with patch('market.streaming.random.uniform', return_value=27.0) as jitter:
            self.assertEqual(reconnect_delay(8), 27.0)
            jitter.assert_called_with(24.0, 30.0)

    def test_short_connection_does_not_reset_backoff(self):
        from .streaming import connection_was_stable

        self.assertFalse(connection_was_stable(100.0, 125.0, 60))
        self.assertTrue(connection_was_stable(100.0, 160.0, 60))
        self.assertFalse(connection_was_stable(None, 160.0, 60))

    @override_settings(TRADEX_STREAM_INSTRUMENT_KEYS=['NSE_INDEX|Nifty 50'])
    def test_stream_status_reports_stale_worker_heartbeat(self):
        from datetime import datetime, timedelta, timezone
        from django.core.cache import cache
        from .streaming import STREAM_STATUS_CACHE_KEY

        cache.set(STREAM_STATUS_CACHE_KEY, {
            'status': 'CONNECTED',
            'connected_at': (datetime.now(timezone.utc) - timedelta(seconds=90)).isoformat(),
            'last_tick_at': None,
            'last_heartbeat_at': None,
            'tick_count': 12,
            'message_count': 15,
            'reconnect_attempt': 3,
        }, timeout=60)

        response = APIClient().get('/api/market/stream/status/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'STALE')
        self.assertGreater(response.data['worker_age_seconds'], 60)
        self.assertEqual(response.data['tick_count'], 12)
        cache.delete(STREAM_STATUS_CACHE_KEY)

    @override_settings(TRADEX_STREAM_INSTRUMENT_KEYS=['NSE_INDEX|Nifty 50'])
    def test_recent_heartbeat_keeps_worker_connected_when_market_is_quiet(self):
        from datetime import datetime, timedelta, timezone
        from django.core.cache import cache
        from .streaming import STREAM_STATUS_CACHE_KEY

        cache.set(STREAM_STATUS_CACHE_KEY, {
            'status': 'CONNECTED',
            'connected_at': (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(),
            'last_tick_at': (datetime.now(timezone.utc) - timedelta(minutes=3)).isoformat(),
            'last_heartbeat_at': datetime.now(timezone.utc).isoformat(),
            'tick_count': 12,
        }, timeout=60)

        response = APIClient().get('/api/market/stream/status/')

        self.assertEqual(response.data['status'], 'CONNECTED')
        self.assertGreater(response.data['last_tick_age_seconds'], 60)
        self.assertLess(response.data['last_heartbeat_age_seconds'], 60)
        cache.delete(STREAM_STATUS_CACHE_KEY)


class EncryptedTradeXBackupTests(SimpleTestCase):
    def test_aes_gcm_backup_round_trip(self):
        import os
        import tempfile
        from pathlib import Path
        from config.backup import _decrypt_file, _encrypt_file

        key = os.urandom(32)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'fixture.tar.gz'
            encrypted = root / 'backup.trdx'
            restored = root / 'restored.tar.gz'
            source.write_bytes(os.urandom(4096))
            _encrypt_file(source, encrypted, key)
            _decrypt_file(encrypted, restored, key)
            self.assertEqual(source.read_bytes(), restored.read_bytes())
            self.assertEqual(encrypted.stat().st_mode & 0o777, 0o600)

    def test_tampered_backup_fails_authentication(self):
        import os
        import tempfile
        from pathlib import Path
        from config.backup import _decrypt_file, _encrypt_file

        key = os.urandom(32)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'fixture.tar.gz'
            encrypted = root / 'backup.trdx'
            restored = root / 'restored.tar.gz'
            source.write_bytes(b'private TradeX backup contents')
            _encrypt_file(source, encrypted, key)
            payload = bytearray(encrypted.read_bytes())
            payload[24] ^= 0x01
            encrypted.write_bytes(payload)
            from cryptography.exceptions import InvalidTag
            with self.assertRaises(InvalidTag):
                _decrypt_file(encrypted, restored, key)
            self.assertFalse(restored.exists())

    def test_archive_path_traversal_is_rejected(self):
        import io
        import tarfile
        import tempfile
        from pathlib import Path
        from config.backup import _extract_and_verify

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive_path = root / 'unsafe.tar.gz'
            with tarfile.open(archive_path, 'w:gz') as archive:
                member = tarfile.TarInfo('../outside.txt')
                member.size = 4
                archive.addfile(member, io.BytesIO(b'evil'))
            with self.assertRaisesMessage(ValueError, 'path traversal'):
                _extract_and_verify(archive_path, root / 'extract')

    def test_backup_verification_checks_manifest_and_encryption(self):
        import hashlib
        import json
        import os
        import tarfile
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from cryptography.fernet import Fernet
        from config.backup import _encrypt_file, verify_backup_file

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            stage = root / 'stage'
            stage.mkdir()
            database = stage / 'database.json'
            database.write_text('[]', encoding='utf-8')
            manifest = {
                'format_version': 1,
                'created_at': '2026-12-17T00:00:00+00:00',
                'database_engine': 'sqlite3',
                'media_file_count': 0,
                'model_artifact_file_count': 0,
                'files': {
                    'database.json': {
                        'sha256': hashlib.sha256(database.read_bytes()).hexdigest(),
                        'size_bytes': database.stat().st_size,
                    },
                },
            }
            manifest_path = stage / 'manifest.json'
            manifest_path.write_text(json.dumps(manifest), encoding='utf-8')
            archive_path = root / 'backup.tar.gz'
            with tarfile.open(archive_path, 'w:gz') as archive:
                archive.add(manifest_path, arcname='manifest.json', recursive=False)
                archive.add(database, arcname='database.json', recursive=False)
            key = Fernet.generate_key()
            encrypted_path = root / 'backup.trdx'
            _encrypt_file(archive_path, encrypted_path, __import__('base64').urlsafe_b64decode(key))
            with patch.dict(os.environ, {'TRADEX_BACKUP_KEY': key.decode()}):
                result = verify_backup_file(encrypted_path)
            self.assertEqual(result['status'], 'VERIFIED')
            self.assertEqual(result['file_count'], 1)

    def test_sensitive_files_are_excluded_from_backup_walk(self):
        from config.backup import _is_sensitive_file

        self.assertTrue(_is_sensitive_file('/media/.env'))
        self.assertTrue(_is_sensitive_file('/media/client.pem'))
        self.assertTrue(_is_sensitive_file('/media/private.key'))
        self.assertTrue(_is_sensitive_file('/media/upstox_access_token.txt'))
        self.assertTrue(_is_sensitive_file('/media/.env.backup'))
        self.assertFalse(_is_sensitive_file('/media/chart.png'))

    def test_restore_command_requires_explicit_confirmation(self):
        from django.core.management import call_command
        from django.core.management.base import CommandError

        with self.assertRaisesMessage(CommandError, 'Re-run with --yes'):
            call_command('restore_tradex', 'not-a-real-backup.trdx')

    def test_backup_key_must_be_a_32_byte_urlsafe_key(self):
        from unittest.mock import patch
        from config.backup import _backup_key
        from cryptography.fernet import Fernet

        with patch.dict(os.environ, {'TRADEX_BACKUP_KEY': Fernet.generate_key().decode()}):
            self.assertEqual(len(_backup_key()), 32)
        with patch.dict(os.environ, {'TRADEX_BACKUP_KEY': 'not-a-valid-key'}):
            with self.assertRaisesMessage(RuntimeError, '32 bytes'):
                _backup_key()


class CorporateActionsProviderTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    def test_upstox_resolves_equity_isin_and_normalizes_dividend_event(self):
        provider = UpstoxMarketDataProvider()
        provider.access_token = 'test-token'
        provider._margin_instrument_master = lambda: [{
            'trading_symbol': 'SBIN',
            'segment': 'NSE_EQ',
            'instrument_type': 'EQ',
            'isin': 'INE062A01020',
        }]
        provider._request = lambda url: {
            'data': [{
                'name': 'Dividend',
                'expiry_date': '14 Aug 2025',
                'amount': 5.5,
                'ratio': None,
                'event_details': [
                    {'name': 'Ex dividend date', 'value': '14 Aug 2025'},
                    {'name': 'Dividend type', 'value': 'Final'},
                ],
            }],
        }

        result = provider.corporate_actions('SBIN')

        self.assertEqual(result['isin'], 'INE062A01020')
        self.assertEqual(result['events'][0]['event_type'], 'DIVIDEND')
        self.assertEqual(result['events'][0]['date'], '2025-08-14')
        self.assertEqual(result['events'][0]['amount'], 5.5)
        self.assertEqual(result['events'][0]['details'][1]['value'], 'Final')

    def test_upstox_requires_a_real_equity_isin(self):
        provider = UpstoxMarketDataProvider()
        provider.access_token = 'test-token'
        provider._margin_instrument_master = lambda: [{
            'trading_symbol': 'NIFTY 50',
            'segment': 'NSE_INDEX',
            'instrument_type': 'INDEX',
            'isin': '',
        }]
        with self.assertRaisesMessage(MarketDataError, 'No equity ISIN'):
            provider.corporate_actions('NIFTY 50')

    def test_yahoo_normalizes_dividends_and_splits(self):
        provider = YahooFinanceProvider()
        actions = pd.DataFrame({
            'Dividends': [2.5, 0.0],
            'Stock Splits': [0.0, 2.0],
        }, index=pd.to_datetime(['2025-06-10', '2024-10-01']))
        ticker = Mock()
        ticker.actions = actions
        provider._history = lambda *args, **kwargs: (ticker, pd.DataFrame())

        result = provider.corporate_actions('SBIN')

        self.assertEqual(
            [(event['event_type'], event['date']) for event in result['events']],
            [('DIVIDEND', '2025-06-10'), ('SPLIT', '2024-10-01')],
        )
        self.assertEqual(result['events'][0]['amount'], 2.5)
        self.assertEqual(result['events'][1]['ratio'], '2.0')

    def test_yahoo_corporate_actions_are_cached_per_ticker(self):
        provider = YahooFinanceProvider()
        ticker = Mock()
        ticker.actions = pd.DataFrame({
            'Dividends': [1.25],
            'Stock Splits': [0.0],
        }, index=pd.to_datetime(['2025-03-12']))
        history = Mock(return_value=(ticker, pd.DataFrame()))
        provider._history = history

        first = provider.corporate_actions('SBIN')
        second = provider.corporate_actions('SBIN')

        self.assertEqual(first, second)
        self.assertEqual(history.call_count, 1)
        self.assertEqual(first['events'][0]['amount'], 1.25)


class CorporateActionsAPITests(SimpleTestCase):
    @patch('market.views.get_provider')
    def test_endpoint_filters_provider_events_by_date_range(self, get_provider_mock):
        provider = get_provider_mock.return_value
        provider.name = 'upstox'
        provider.corporate_actions.return_value = {
            'isin': 'INE062A01020',
            'events': [
                {'event_type': 'DIVIDEND', 'name': 'Dividend', 'date': '2025-06-10', 'amount': 2.5, 'ratio': None, 'details': []},
                {'event_type': 'SPLIT', 'name': 'Stock split', 'date': '2024-10-01', 'amount': None, 'ratio': '2:1', 'details': []},
            ],
        }

        response = APIClient().get(
            '/api/market/corporate-actions/SBIN/?provider=upstox&from_date=2025-01-01&to_date=2025-12-31'
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['isin'], 'INE062A01020')
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['events'][0]['date'], '2025-06-10')

    @patch('market.views.get_provider')
    def test_endpoint_rejects_reversed_date_range(self, get_provider_mock):
        response = APIClient().get(
            '/api/market/corporate-actions/SBIN/?from_date=2025-12-31&to_date=2025-01-01'
        )
        self.assertEqual(response.status_code, 400)
        get_provider_mock.assert_not_called()


class AdjustedCandleTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    def test_upstox_adjusts_pre_ex_date_split_bonus_and_dividend_candles(self):
        provider = UpstoxMarketDataProvider()
        provider.access_token = 'test-token'
        raw = [
            {'time': '2025-01-01T09:15:00+05:30', 'open': 100.0, 'high': 101.0, 'low': 99.0, 'close': 100.0, 'volume': 10},
            {'time': '2025-02-01T09:15:00+05:30', 'open': 50.0, 'high': 51.0, 'low': 49.0, 'close': 50.0, 'volume': 20},
            {'time': '2025-03-01T09:15:00+05:30', 'open': 25.0, 'high': 26.0, 'low': 24.0, 'close': 25.0, 'volume': 40},
            {'time': '2025-04-01T09:15:00+05:30', 'open': 24.5, 'high': 25.0, 'low': 24.0, 'close': 24.5, 'volume': 80},
        ]
        provider.candles = lambda *args, **kwargs: raw
        provider.corporate_actions = lambda symbol: {'events': [
            {'event_type': 'SPLIT', 'name': 'Split', 'date': '2025-02-01', 'ratio': '2:1', 'amount': None},
            {'event_type': 'BONUS', 'name': 'Bonus', 'date': '2025-03-01', 'ratio': '1:1', 'amount': None},
            {'event_type': 'DIVIDEND', 'name': 'Dividend', 'date': '2025-04-01', 'ratio': None, 'amount': 1.0},
            {'event_type': 'RIGHTS', 'name': 'Rights issue', 'date': '2025-03-15', 'ratio': '1:5', 'amount': None},
        ]}
        provider._daily_close_before = lambda symbol, ex_date: 50.0

        result = provider.adjusted_candles('SBIN', '1day', 10)

        self.assertAlmostEqual(result['candles'][0]['close'], 24.5)
        self.assertEqual(result['candles'][0]['volume'], 40)
        self.assertAlmostEqual(result['candles'][1]['close'], 24.5)
        self.assertEqual(result['candles'][1]['volume'], 40)
        self.assertAlmostEqual(result['candles'][2]['close'], 24.5)
        self.assertEqual(result['candles'][2]['volume'], 40)
        self.assertAlmostEqual(result['candles'][3]['close'], 24.5)
        self.assertEqual(result['candles'][3]['volume'], 80)
        self.assertEqual(len(result['adjustment']['applied_events']), 3)
        self.assertEqual(len(result['adjustment']['skipped_events']), 1)


    def test_upstox_consolidation_uses_provider_a_over_b_ratio_direction(self):
        provider = UpstoxMarketDataProvider()
        provider.access_token = 'test-token'
        raw = [
            {'time': '2025-01-01T09:15:00+05:30', 'open': 100.0, 'high': 101.0, 'low': 99.0, 'close': 100.0, 'volume': 10},
            {'time': '2025-02-01T09:15:00+05:30', 'open': 500.0, 'high': 501.0, 'low': 499.0, 'close': 500.0, 'volume': 2},
        ]
        provider.candles = lambda *args, **kwargs: raw
        provider.corporate_actions = lambda symbol: {'events': [
            {'event_type': 'CONSOLIDATION', 'name': 'Share consolidation', 'date': '2025-02-01', 'ratio': '1:5', 'amount': None},
        ]}

        result = provider.adjusted_candles('SBIN', '1day', 10)

        self.assertAlmostEqual(result['candles'][0]['close'], 500.0)
        self.assertEqual(result['candles'][0]['volume'], 2)
        self.assertAlmostEqual(result['candles'][1]['close'], 500.0)
        self.assertEqual(result['candles'][1]['volume'], 2)
        self.assertEqual(result['adjustment']['applied_events'][0]['type'], 'CONSOLIDATION')

    def test_yahoo_adjusted_candles_request_provider_auto_adjustment(self):
        provider = YahooFinanceProvider()
        frame = pd.DataFrame({
            'Open': [98.0], 'High': [101.0], 'Low': [97.0], 'Close': [100.0], 'Volume': [1000],
        }, index=pd.to_datetime(['2025-01-01']))
        history = Mock(return_value=(Mock(), frame))
        provider._history = history

        candles = provider.candles('ADJUSTTEST', '1day', 10, adjustment='adjusted')

        self.assertEqual(len(candles), 1)
        self.assertTrue(history.call_args.kwargs['auto_adjust'])

    @patch('market.views.get_provider')
    def test_candle_endpoint_returns_adjustment_policy(self, get_provider_mock):
        provider = get_provider_mock.return_value
        provider.name = 'upstox'
        provider.adjusted_candles.return_value = {
            'candles': [{
                'time': '2025-01-01T09:15:00+05:30',
                'open': 10.0, 'high': 11.0, 'low': 9.0, 'close': 10.0, 'volume': 100,
            }],
            'adjustment': {
                'mode': 'UPSTOX_SPLIT_BONUS_DIVIDEND_ADJUSTED',
                'applied_events': [{'date': '2025-02-01', 'type': 'SPLIT'}],
                'skipped_events': [],
                'note': 'test adjustment',
            },
        }

        response = APIClient().get('/api/market/candles/SBIN/?provider=upstox&adjustment=adjusted')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['adjustment_policy']['mode'], 'UPSTOX_SPLIT_BONUS_DIVIDEND_ADJUSTED')
        provider.adjusted_candles.assert_called_once_with('SBIN', '15min', 180, before=None)

    @patch('market.views.get_provider')
    def test_candle_endpoint_rejects_unknown_adjustment_mode(self, get_provider_mock):
        response = APIClient().get('/api/market/candles/SBIN/?adjustment=total_return')
        self.assertEqual(response.status_code, 400)
        get_provider_mock.assert_not_called()


class TradeXSmokeCommandTests(SimpleTestCase):
    def test_default_preflight_does_not_make_live_requests(self):
        output = StringIO()
        with override_settings(
            REDIS_URL='',
            CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'smoke-test'}},
            CHANNEL_LAYERS={'default': {'BACKEND': 'channels.layers.InMemoryChannelLayer'}},
            TRADEX_STREAM_INSTRUMENT_KEYS=[],
        ), patch.dict(os.environ, {'UPSTOX_ACCESS_TOKEN': ''}):
            call_command('smoke_test_tradex', stdout=output)

        self.assertIn('SKIP: Redis configuration', output.getvalue())
        self.assertIn('SKIP: Upstox REST smoke test', output.getvalue())
        self.assertIn('does not start the WebSocket worker', output.getvalue())

    def test_require_redis_fails_when_redis_is_not_configured(self):
        with override_settings(
            REDIS_URL='',
            CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}},
            CHANNEL_LAYERS={'default': {'BACKEND': 'channels.layers.InMemoryChannelLayer'}},
            TRADEX_STREAM_INSTRUMENT_KEYS=[],
        ):
            with self.assertRaises(CommandError):
                call_command('smoke_test_tradex', '--require-redis', stdout=StringIO())

    def test_live_mode_requires_token_without_printing_a_secret(self):
        output = StringIO()
        with override_settings(
            REDIS_URL='',
            CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}},
            CHANNEL_LAYERS={'default': {'BACKEND': 'channels.layers.InMemoryChannelLayer'}},
            TRADEX_STREAM_INSTRUMENT_KEYS=[],
        ), patch.dict(os.environ, {'UPSTOX_ACCESS_TOKEN': ''}):
            with self.assertRaises(CommandError):
                call_command('smoke_test_tradex', '--live', stdout=output)

        self.assertIn('UPSTOX_ACCESS_TOKEN is not configured', output.getvalue())

    def test_require_stream_fails_when_stream_prerequisites_are_missing(self):
        with override_settings(
            REDIS_URL='',
            CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}},
            CHANNEL_LAYERS={'default': {'BACKEND': 'channels.layers.InMemoryChannelLayer'}},
            TRADEX_STREAM_INSTRUMENT_KEYS=[],
        ), patch.dict(os.environ, {'UPSTOX_ACCESS_TOKEN': ''}):
            with self.assertRaises(CommandError):
                call_command('smoke_test_tradex', '--require-stream', stdout=StringIO())

    @patch('market.management.commands.smoke_test_tradex.get_provider')
    def test_live_mode_checks_provider_quote_and_real_candles(self, get_provider_mock):
        provider = get_provider_mock.return_value
        provider._instruments.return_value = {'SBIN': 'NSE_EQ|SBIN'}
        provider._quotes.return_value = {'NSE_EQ:SBIN': {'last_price': 100.0}}
        provider.candles.return_value = [{
            'time': '2025-01-01T09:15:00+05:30',
            'open': 99.0, 'high': 101.0, 'low': 98.0, 'close': 100.0, 'volume': 1000,
        }]
        output = StringIO()

        with override_settings(
            REDIS_URL='',
            CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}},
            CHANNEL_LAYERS={'default': {'BACKEND': 'channels.layers.InMemoryChannelLayer'}},
            TRADEX_STREAM_INSTRUMENT_KEYS=[],
        ), patch.dict(os.environ, {'UPSTOX_ACCESS_TOKEN': 'test-token'}):
            call_command('smoke_test_tradex', '--live', '--symbol', 'SBIN', stdout=output)

        get_provider_mock.assert_called_once_with('upstox')
        self.assertIn('PASS: Upstox quote', output.getvalue())
        self.assertIn('PASS: Upstox historical candles', output.getvalue())
        self.assertNotIn('test-token', output.getvalue())

    def test_redis_cache_and_channel_round_trip_with_configured_backends(self):
        class FakeChannelLayer:
            async def new_channel(self, prefix):
                return prefix + 'test'

            async def send(self, channel, message):
                self.message = message

            async def receive(self, channel):
                return self.message

        store = {}
        fake_cache = Mock()
        fake_cache.set.side_effect = lambda key, value, timeout: store.__setitem__(key, value)
        fake_cache.get.side_effect = lambda key: store.get(key)
        fake_cache.delete.side_effect = lambda key: store.pop(key, None)
        output = StringIO()

        with override_settings(
            REDIS_URL='redis://localhost:6379/0',
            CACHES={'default': {'BACKEND': 'django_redis.cache.RedisCache'}},
            CHANNEL_LAYERS={'default': {'BACKEND': 'channels_redis.core.RedisChannelLayer'}},
            TRADEX_STREAM_INSTRUMENT_KEYS=['NSE_INDEX|Nifty 50'],
        ), patch.dict(os.environ, {'UPSTOX_ACCESS_TOKEN': 'test-token'}), patch(
            'market.management.commands.smoke_test_tradex.cache', fake_cache
        ), patch(
            'market.management.commands.smoke_test_tradex.get_channel_layer', return_value=FakeChannelLayer()
        ):
            call_command('smoke_test_tradex', '--require-redis', stdout=output)

        self.assertIn('PASS: Redis cache', output.getvalue())
        self.assertIn('PASS: Redis Channels', output.getvalue())
        self.assertIn('PASS: Streaming prerequisites', output.getvalue())
