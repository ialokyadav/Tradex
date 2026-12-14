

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
        event = json.loads(captured.output[0].split(': ', 1)[1])
        self.assertEqual(event['message'], 'request_completed')
        self.assertEqual(event['path'], '/api/market/overview/')
        self.assertEqual(response['X-Request-ID'], event['request_id'])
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
