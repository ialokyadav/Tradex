from django.test import SimpleTestCase
from .scanner import scan_option_chain


class OptionsScannerTests(SimpleTestCase):
    def payload(self):
        return {
            'source': 'upstox', 'underlying': 'NIFTY', 'expiry': '2026-12-31', 'spot': 25000,
            'chain': [{
                'strike': 25000,
                'call': {'instrument_key': 'NSE_FO|CALL', 'bid': 99, 'ask': 100,
                         'quote_status': 'FRESH', 'quote_age_seconds': 2,
                         'quote_timestamp': '2026-12-15T10:00:00+00:00',
                         'oi': 10000, 'volume': 3000, 'change_oi': 1000, 'iv': 15, 'delta': .5},
                'put': {'instrument_key': 'NSE_FO|PUT', 'bid': 98, 'ask': 100,
                        'quote_status': 'STALE_OR_UNVERIFIABLE', 'quote_age_seconds': 100,
                        'oi': 9000, 'volume': 2500, 'change_oi': 200, 'iv': 16},
            }],
        }

    def test_returns_only_fresh_real_contract_quotes(self):
        result = scan_option_chain(self.payload())
        self.assertEqual(result['count'], 1)
        self.assertEqual(result['results'][0]['instrument_key'], 'NSE_FO|CALL')
        self.assertEqual(result['rejected_contracts']['stale_quote'], 1)

    def test_call_filter_excludes_puts(self):
        result = scan_option_chain(self.payload(), scan_type='call_momentum')
        self.assertEqual([row['option_type'] for row in result['results']], ['CE'])

    def test_rejects_unknown_scan_and_invalid_threshold(self):
        with self.assertRaises(ValueError):
            scan_option_chain(self.payload(), scan_type='magic')
        with self.assertRaises(ValueError):
            scan_option_chain(self.payload(), max_spread_percent=0)

    def test_oi_build_up_requires_positive_reported_change(self):
        result = scan_option_chain(self.payload(), scan_type='oi_build_up')
        self.assertEqual(result['count'], 1)
        self.assertGreater(result['results'][0]['oi_change_percent'], 0)


from unittest.mock import patch
from rest_framework.test import APIClient
from market.services import MarketDataError


class OptionsScannerAPITests(SimpleTestCase):
    def test_scanner_endpoint_returns_ranked_contracts(self):
        payload = OptionsScannerTests().payload()
        with patch('ai_options.scanner_views.get_option_chain', return_value=payload), \\
             patch('ai_options.scanner_views.enrich_option_chain_quotes', return_value=payload), \\
             patch('ai_options.scanner_views.archive_option_chain'):
            response = APIClient().get('/api/options/scanner/?provider=upstox&scan_type=call_momentum')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['scan_type'], 'call_momentum')
        self.assertEqual(response.data['results'][0]['option_type'], 'CE')

    def test_scanner_surfaces_provider_unavailable_without_fallback(self):
        with patch('ai_options.scanner_views.get_option_chain', side_effect=MarketDataError('Yahoo option chain unsupported')):
            response = APIClient().get('/api/options/scanner/?provider=yahoo')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.data['status'], 'UNAVAILABLE')
        self.assertEqual(response.data['source'], 'yahoo')

    def test_scanner_rejects_invalid_filter_before_provider_call(self):
        with patch('ai_options.scanner_views.get_option_chain') as fetch_chain:
            response = APIClient().get('/api/options/scanner/?scan_type=unknown')
        self.assertEqual(response.status_code, 400)
        fetch_chain.assert_not_called()
