from unittest import TestCase
from unittest.mock import Mock

from market.pulse_derivatives import get_index_derivatives


class IndexDerivativesPulseTests(TestCase):
    def test_yahoo_provider_reports_derivatives_as_unsupported(self):
        provider = Mock()
        provider.name = 'yahoo'

        result = get_index_derivatives(provider, 'NIFTY')

        self.assertFalse(result['supported'])
        self.assertEqual(result['source'], 'yahoo')

    def test_upstox_chain_derives_pcr_atm_straddle_and_max_pain(self):
        provider = Mock()
        provider.name = 'upstox'
        provider.base_url = 'https://api.upstox.com'
        provider._request.side_effect = [
            [
                {'expiry': '2099-01-01'},
                {'expiry': '2099-01-08'},
            ],
            [
                {
                    'expiry': '2099-01-01',
                    'strike_price': 100,
                    'underlying_spot_price': 100,
                    'call_options': {'market_data': {'ltp': 8, 'oi': 100, 'prev_oi': 80}},
                    'put_options': {'market_data': {'ltp': 7, 'oi': 150, 'prev_oi': 100}},
                },
                {
                    'expiry': '2099-01-01',
                    'strike_price': 110,
                    'underlying_spot_price': 100,
                    'call_options': {'market_data': {'ltp': 3, 'oi': 200, 'prev_oi': 150}},
                    'put_options': {'market_data': {'ltp': 12, 'oi': 250, 'prev_oi': 200}},
                },
            ],
        ]
        provider._margin_instrument_master.return_value = []

        result = get_index_derivatives(provider, 'NIFTY', '2099-01-01')

        self.assertEqual(result['spot'], 100)
        self.assertEqual(result['atm_strike'], 100)
        self.assertEqual(result['atm_straddle_premium'], 15)
        self.assertEqual(result['implied_move_percent_proxy'], 15)
        self.assertAlmostEqual(result['put_call_ratio_oi'], 400 / 300, places=4)
        self.assertEqual(result['available_expiries'], ['2099-01-01', '2099-01-08'])
        self.assertEqual(result['front_month_future'], None)
        self.assertEqual(provider._request.call_count, 2)

    def test_invalid_expiry_is_rejected_before_chain_request(self):
        provider = Mock()
        provider.name = 'upstox'
        provider.base_url = 'https://api.upstox.com'
        provider._request.return_value = [{'expiry': '2099-01-01'}]

        with self.assertRaises(ValueError):
            get_index_derivatives(provider, 'NIFTY', '2099-02-01')

        self.assertEqual(provider._request.call_count, 1)

    def test_unsupported_underlying_is_rejected(self):
        provider = Mock()
        provider.name = 'upstox'

        with self.assertRaises(ValueError):
            get_index_derivatives(provider, 'SENSEX')
