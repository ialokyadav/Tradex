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
