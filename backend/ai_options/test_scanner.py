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
        with (patch('ai_options.scanner_views.get_option_chain', return_value=payload),
              patch('ai_options.scanner_views.enrich_option_chain_quotes', return_value=payload),
              patch('ai_options.scanner_views.archive_option_chain')):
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


class AdvancedOptionsScannerTests(SimpleTestCase):
    def setUp(self):
        self.payload = OptionsScannerTests().payload()

    def test_near_atm_scan_requires_provider_spot_and_limits_distance(self):
        result = scan_option_chain(self.payload, scan_type='near_atm', max_atm_distance_percent=0.5)
        self.assertEqual(result['count'], 1)
        without_spot = dict(self.payload)
        without_spot['spot'] = None
        with self.assertRaisesMessage(ValueError, 'requires a valid provider-returned NIFTY spot'):
            scan_option_chain(without_spot, scan_type='near_atm')

    def test_high_and_low_iv_scans_apply_explicit_thresholds(self):
        high = scan_option_chain(self.payload, scan_type='high_iv', min_iv=15)
        low = scan_option_chain(self.payload, scan_type='low_iv', max_iv=16)
        self.assertEqual(high['count'], 1)
        self.assertEqual(low['count'], 1)

    def test_oi_unwinding_and_volume_surge_scans(self):
        payload = OptionsScannerTests().payload()
        payload['chain'][0]['call']['change_oi'] = -500
        payload['chain'][0]['put']['change_oi'] = 200
        unwinding = scan_option_chain(payload, scan_type='oi_unwinding')
        surge = scan_option_chain(payload, scan_type='volume_surge', min_volume_oi_ratio=0.2)
        self.assertEqual(unwinding['count'], 1)
        self.assertEqual(unwinding['results'][0]['option_type'], 'CE')
        self.assertEqual(surge['count'], 1)

    def test_ranking_weights_change_heuristic_score(self):
        default = scan_option_chain(self.payload)
        reduced_activity = scan_option_chain(self.payload, activity_weight=0)
        self.assertLess(reduced_activity['results'][0]['score'], default['results'][0]['score'])

    def test_negative_ranking_weight_is_rejected(self):
        with self.assertRaises(ValueError):
            scan_option_chain(self.payload, iv_bonus=-1)


class AdvancedOptionsScannerAPITests(SimpleTestCase):
    def test_advanced_scan_filters_are_exposed_by_api(self):
        payload = OptionsScannerTests().payload()
        with patch('ai_options.scanner_views.get_option_chain', return_value=payload), \
             patch('ai_options.scanner_views.enrich_option_chain_quotes', return_value=payload), \
             patch('ai_options.scanner_views.archive_option_chain'):
            response = APIClient().get(
                '/api/options/scanner/?provider=upstox&scan_type=near_atm&max_atm_distance_percent=0.5&activity_weight=0'
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['scan_type'], 'near_atm')
        self.assertEqual(response.data['count'], 1)
