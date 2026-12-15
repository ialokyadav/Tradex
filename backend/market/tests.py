import unittest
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
from .streaming import authorize_upstox_market_feed, connection_was_stable, market_tick_group_name, reconnect_delay, subscription_message, upstox_websocket_headers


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
        self.assertRegex(first, r'^tradex_market_tick_[a-f0-9]{32}


    def test_upstox_websocket_headers_include_bearer_and_accept(self):
        headers = upstox_websocket_headers('read-only-test-token')
        self.assertIn('Authorization: Bearer read-only-test-token', headers)
        self.assertIn('Accept: */*', headers)

    def test_websocket_headers_reject_empty_credentials(self):
        with self.assertRaises(ValueError):
            upstox_websocket_headers('')

    @patch('market.streaming.requests.get')
    def test_v3_feed_authorization_returns_trusted_one_time_socket_uri(self, get_mock):
        response = get_mock.return_value
        response.json.return_value = {
            'status': 'success',
            'data': {'authorized_redirect_uri': 'wss://feed.upstox.com/market-data-feeder/v3/feeds?code=one-time'},
        }

        result = authorize_upstox_market_feed('local-test-token', timeout=4)

        self.assertEqual(result, 'wss://feed.upstox.com/market-data-feeder/v3/feeds?code=one-time')
        get_mock.assert_called_once_with(
            'https://api.upstox.com/v3/feed/market-data-feed/authorize',
            headers={'Authorization': 'Bearer local-test-token', 'Accept': 'application/json'},
            timeout=4,
        )

    @patch('market.streaming.requests.get')
    def test_v3_feed_authorization_rejects_untrusted_socket_hosts(self, get_mock):
        get_mock.return_value.json.return_value = {
            'data': {'authorized_redirect_uri': 'wss://attacker.example/steal?code=secret'},
        }
        with self.assertRaisesMessage(RuntimeError, 'trusted secure WebSocket URI'):
            authorize_upstox_market_feed('local-test-token')

    def test_v3_feed_authorization_rejects_empty_token(self):
        with self.assertRaises(ValueError):
            authorize_upstox_market_feed('')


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

    def test_exchange_wide_breadth_batches_all_nse_equities_and_calculates_volume(self):
        cache.clear()
        provider = UpstoxMarketDataProvider()
        provider.access_token = 'test-token'
        universe = {f'STOCK{index:04d}': f'NSE_EQ|STOCK{index:04d}' for index in range(501)}
        provider._instruments = lambda: universe
        batches = []

        def quotes(keys):
            batches.append(keys)
            return {
                key.replace('|', ':'): {
                    'instrument_token': key,
                    'last_price': 101,
                    'volume': 10,
                    'ohlc': {'close': 100, 'high': 101, 'low': 99},
                }
                for key in keys
            }

        provider.full_market_quotes = quotes
        result = provider.exchange_wide_breadth()

        self.assertEqual([len(batch) for batch in batches], [500, 1])
        self.assertEqual(result['scope'], 'FULL_NSE_CASH_EQUITY')
        self.assertEqual(result['universe_size'], 501)
        self.assertEqual(result['received_instruments'], 501)
        self.assertEqual(result['advancers'], 501)
        self.assertEqual(result['decliners'], 0)
        self.assertEqual(result['at_day_high'], 501)
        self.assertEqual(result['advancing_volume'], 5010)
        self.assertEqual(result['coverage_percent'], 100)
        self.assertIsNone(result['new_52_week_highs'])

    def test_exchange_wide_breadth_reports_failed_batches_as_missing_coverage(self):
        cache.clear()
        provider = UpstoxMarketDataProvider()
        provider.access_token = 'test-token'
        universe = {f'STOCK{index:04d}': f'NSE_EQ|STOCK{index:04d}' for index in range(501)}
        provider._instruments = lambda: universe
        calls = []

        def quotes(keys):
            calls.append(keys)
            if len(calls) == 1:
                raise MarketDataError('temporary quote batch failure')
            return {
                keys[0].replace('|', ':'): {
                    'instrument_token': keys[0],
                    'last_price': 99,
                    'volume': 5,
                    'ohlc': {'close': 100, 'high': 100, 'low': 98},
                },
            }

        provider.full_market_quotes = quotes
        result = provider.exchange_wide_breadth()

        self.assertEqual(result['status'], 'PARTIAL')
        self.assertEqual(result['failed_quote_batches'], 1)
        self.assertEqual(result['received_instruments'], 1)
        self.assertEqual(result['missing_instruments'], 500)
        self.assertLess(result['coverage_percent'], 1)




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

class ExchangeWideBreadthAPITests(SimpleTestCase):
    @patch('market.views.get_provider')
    def test_exchange_scope_returns_upstox_full_universe_payload(self, get_provider_mock):
        provider = get_provider_mock.return_value
        provider.name = 'upstox'
        provider.exchange_wide_breadth.return_value = {
            'status': 'AVAILABLE',
            'scope': 'FULL_NSE_CASH_EQUITY',
            'universe_size': 1800,
            'received_instruments': 1790,
            'missing_instruments': 10,
            'coverage_percent': 99.44,
            'advancers': 1000,
            'decliners': 700,
            'unchanged': 90,
            'scope_note': 'Full NSE cash-equity snapshot.',
        }

        response = APIClient().get('/api/market/breadth/?provider=upstox&scope=exchange')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['scope'], 'FULL_NSE_CASH_EQUITY')
        self.assertEqual(response.data['coverage_percent'], 99.44)
        provider.exchange_wide_breadth.assert_called_once_with()
        provider.overview.assert_not_called()

    @patch('market.views.get_provider')
    def test_yahoo_cannot_claim_full_exchange_breadth(self, get_provider_mock):
        provider = get_provider_mock.return_value
        provider.name = 'yahoo'

        response = APIClient().get('/api/market/breadth/?provider=yahoo&scope=exchange')

        self.assertEqual(response.status_code, 501)
        self.assertIn('Upstox', response.data['detail'])
        provider.overview.assert_not_called()

class LiveUpstoxSmokeCommandTests(SimpleTestCase):
    @patch.dict(os.environ, {'TRADEX_LIVE_SMOKE': '0'})
    @patch('market.management.commands.smoke_upstox_live.get_provider')
    def test_live_smoke_command_requires_explicit_opt_in(self, get_provider_mock):
        from django.core.management import call_command
        from django.core.management.base import CommandError

        with self.assertRaisesMessage(CommandError, 'Set TRADEX_LIVE_SMOKE=1'):
            call_command('smoke_upstox_live')
        get_provider_mock.assert_not_called())

    def test_reconnect_backoff_grows_exponentially_and_is_bounded(self):
        self.assertEqual([reconnect_delay(i) for i in range(1, 8)], [1, 2, 4, 8, 16, 30, 30])

    def test_reconnect_backoff_handles_invalid_attempt_values(self):
        self.assertEqual(reconnect_delay(0), 1)
        self.assertEqual(reconnect_delay('invalid'), 1)

    def test_short_connection_does_not_clear_retry_history(self):
        self.assertFalse(connection_was_stable(10.0, 39.9))
        self.assertTrue(connection_was_stable(10.0, 40.0))
        self.assertFalse(connection_was_stable(None, 40.0))
        self.assertFalse(connection_was_stable('invalid', 40.0))


    def test_upstox_websocket_headers_include_bearer_and_accept(self):
        headers = upstox_websocket_headers('read-only-test-token')
        self.assertIn('Authorization: Bearer read-only-test-token', headers)
        self.assertIn('Accept: */*', headers)

    def test_websocket_headers_reject_empty_credentials(self):
        with self.assertRaises(ValueError):
            upstox_websocket_headers('')

    @patch('market.streaming.requests.get')
    def test_v3_feed_authorization_returns_trusted_one_time_socket_uri(self, get_mock):
        response = get_mock.return_value
        response.json.return_value = {
            'status': 'success',
            'data': {'authorized_redirect_uri': 'wss://feed.upstox.com/market-data-feeder/v3/feeds?code=one-time'},
        }

        result = authorize_upstox_market_feed('local-test-token', timeout=4)

        self.assertEqual(result, 'wss://feed.upstox.com/market-data-feeder/v3/feeds?code=one-time')
        get_mock.assert_called_once_with(
            'https://api.upstox.com/v3/feed/market-data-feed/authorize',
            headers={'Authorization': 'Bearer local-test-token', 'Accept': 'application/json'},
            timeout=4,
        )

    @patch('market.streaming.requests.get')
    def test_v3_feed_authorization_rejects_untrusted_socket_hosts(self, get_mock):
        get_mock.return_value.json.return_value = {
            'data': {'authorized_redirect_uri': 'wss://attacker.example/steal?code=secret'},
        }
        with self.assertRaisesMessage(RuntimeError, 'trusted secure WebSocket URI'):
            authorize_upstox_market_feed('local-test-token')

    def test_v3_feed_authorization_rejects_empty_token(self):
        with self.assertRaises(ValueError):
            authorize_upstox_market_feed('')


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

    def test_exchange_wide_breadth_batches_all_nse_equities_and_calculates_volume(self):
        cache.clear()
        provider = UpstoxMarketDataProvider()
        provider.access_token = 'test-token'
        universe = {f'STOCK{index:04d}': f'NSE_EQ|STOCK{index:04d}' for index in range(501)}
        provider._instruments = lambda: universe
        batches = []

        def quotes(keys):
            batches.append(keys)
            return {
                key.replace('|', ':'): {
                    'instrument_token': key,
                    'last_price': 101,
                    'volume': 10,
                    'ohlc': {'close': 100, 'high': 101, 'low': 99},
                }
                for key in keys
            }

        provider.full_market_quotes = quotes
        result = provider.exchange_wide_breadth()

        self.assertEqual([len(batch) for batch in batches], [500, 1])
        self.assertEqual(result['scope'], 'FULL_NSE_CASH_EQUITY')
        self.assertEqual(result['universe_size'], 501)
        self.assertEqual(result['received_instruments'], 501)
        self.assertEqual(result['advancers'], 501)
        self.assertEqual(result['decliners'], 0)
        self.assertEqual(result['at_day_high'], 501)
        self.assertEqual(result['advancing_volume'], 5010)
        self.assertEqual(result['coverage_percent'], 100)
        self.assertIsNone(result['new_52_week_highs'])

    def test_exchange_wide_breadth_reports_failed_batches_as_missing_coverage(self):
        cache.clear()
        provider = UpstoxMarketDataProvider()
        provider.access_token = 'test-token'
        universe = {f'STOCK{index:04d}': f'NSE_EQ|STOCK{index:04d}' for index in range(501)}
        provider._instruments = lambda: universe
        calls = []

        def quotes(keys):
            calls.append(keys)
            if len(calls) == 1:
                raise MarketDataError('temporary quote batch failure')
            return {
                keys[0].replace('|', ':'): {
                    'instrument_token': keys[0],
                    'last_price': 99,
                    'volume': 5,
                    'ohlc': {'close': 100, 'high': 100, 'low': 98},
                },
            }

        provider.full_market_quotes = quotes
        result = provider.exchange_wide_breadth()

        self.assertEqual(result['status'], 'PARTIAL')
        self.assertEqual(result['failed_quote_batches'], 1)
        self.assertEqual(result['received_instruments'], 1)
        self.assertEqual(result['missing_instruments'], 500)
        self.assertLess(result['coverage_percent'], 1)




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

class ExchangeWideBreadthAPITests(SimpleTestCase):
    @patch('market.views.get_provider')
    def test_exchange_scope_returns_upstox_full_universe_payload(self, get_provider_mock):
        provider = get_provider_mock.return_value
        provider.name = 'upstox'
        provider.exchange_wide_breadth.return_value = {
            'status': 'AVAILABLE',
            'scope': 'FULL_NSE_CASH_EQUITY',
            'universe_size': 1800,
            'received_instruments': 1790,
            'missing_instruments': 10,
            'coverage_percent': 99.44,
            'advancers': 1000,
            'decliners': 700,
            'unchanged': 90,
            'scope_note': 'Full NSE cash-equity snapshot.',
        }

        response = APIClient().get('/api/market/breadth/?provider=upstox&scope=exchange')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['scope'], 'FULL_NSE_CASH_EQUITY')
        self.assertEqual(response.data['coverage_percent'], 99.44)
        provider.exchange_wide_breadth.assert_called_once_with()
        provider.overview.assert_not_called()

    @patch('market.views.get_provider')
    def test_yahoo_cannot_claim_full_exchange_breadth(self, get_provider_mock):
        provider = get_provider_mock.return_value
        provider.name = 'yahoo'

        response = APIClient().get('/api/market/breadth/?provider=yahoo&scope=exchange')

        self.assertEqual(response.status_code, 501)
        self.assertIn('Upstox', response.data['detail'])
        provider.overview.assert_not_called()

class LiveUpstoxSmokeCommandTests(SimpleTestCase):
    @patch.dict(os.environ, {'TRADEX_LIVE_SMOKE': '0'})
    @patch('market.management.commands.smoke_upstox_live.get_provider')
    def test_live_smoke_command_requires_explicit_opt_in(self, get_provider_mock):
        from django.core.management import call_command
        from django.core.management.base import CommandError

        with self.assertRaisesMessage(CommandError, 'Set TRADEX_LIVE_SMOKE=1'):
            call_command('smoke_upstox_live')
        get_provider_mock.assert_not_called()