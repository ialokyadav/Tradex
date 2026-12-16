from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from market.services import MarketDataError, UpstoxMarketDataProvider


class UpstoxMarginInstrumentSearchTests(TestCase):
    def test_search_matches_symbol_name_and_underlying(self):
        provider = UpstoxMarketDataProvider()
        provider._margin_instrument_master = lambda: [
            {
                'instrument_key': 'MCX_FO|GOLD',
                'trading_symbol': 'GOLDM',
                'name': 'Gold Mini Futures',
                'underlying_symbol': 'GOLD',
                'segment': 'MCX_FO',
                'instrument_type': 'FUT',
                'lot_size': 100,
            },
            {
                'instrument_key': 'NSE_EQ|RELIANCE',
                'trading_symbol': 'RELIANCE',
                'name': 'Reliance Industries',
                'underlying_symbol': '',
                'segment': 'NSE_EQ',
                'instrument_type': 'EQ',
                'lot_size': 1,
            },
        ]
        results = provider.margin_instrument_search('gold')
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['instrument_key'], 'MCX_FO|GOLD')

    def test_margin_instruments_for_keys_returns_only_requested_contracts(self):
        provider = UpstoxMarketDataProvider()
        provider._margin_instrument_master = lambda: [
            {'instrument_key': 'NSE_EQ|RELIANCE', 'lot_size': 1},
            {'instrument_key': 'MCX_FO|GOLD', 'lot_size': 100},
        ]
        result = provider.margin_instruments_for_keys(['MCX_FO|GOLD', 'UNKNOWN'])
        self.assertEqual(list(result), ['MCX_FO|GOLD'])
        self.assertEqual(result['MCX_FO|GOLD']['lot_size'], 100)


class MultiAssetBrokerMarginApiTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='multi-margin-user',
            password='test-password-123',
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.contract = {
            'instrument_key': 'MCX_FO|GOLDM',
            'trading_symbol': 'GOLDM',
            'segment': 'MCX_FO',
            'instrument_type': 'FUT',
            'lot_size': 100,
            'freeze_quantity': 1000,
        }

    @patch('ai_options.views.IsBrokerAccountUser.has_permission', return_value=True)
    @patch('ai_options.views.get_provider')
    def test_search_endpoint_uses_live_provider_master(self, get_provider, _permission):
        provider = Mock()
        provider.margin_instrument_search.return_value = [self.contract]
        get_provider.return_value = provider
        response = self.client.get('/api/options/margin/instruments/?q=GOLD')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['results'][0]['segment'], 'MCX_FO')
        provider.margin_instrument_search.assert_called_once_with('GOLD', limit=30)

    @patch('ai_options.views.IsBrokerAccountUser.has_permission', return_value=True)
    @patch('ai_options.views.get_provider')
    def test_basket_estimate_calls_official_margin_api(self, get_provider, _permission):
        provider = Mock()
        provider.margin_instruments_for_keys.return_value = {'MCX_FO|GOLDM': self.contract}
        provider.margin_estimate.return_value = {
            'required_margin': 25000,
            'final_margin': 22000,
            'margins': [{'span_margin': 20000, 'exposure_margin': 5000, 'net_buy_premium': 0, 'total_margin': 25000}],
        }
        get_provider.return_value = provider
        response = self.client.post('/api/options/margin/basket/', {
            'product': 'D',
            'instruments': [{
                'instrument_key': 'MCX_FO|GOLDM',
                'quantity': 200,
                'transaction_type': 'BUY',
            }],
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'BROKER_ESTIMATE')
        self.assertEqual(response.data['margin']['required_margin'], 25000)
        provider.margin_estimate.assert_called_once_with([{
            'instrument_key': 'MCX_FO|GOLDM',
            'quantity': 200,
            'transaction_type': 'BUY',
            'product': 'D',
        }])

    @patch('ai_options.views.IsBrokerAccountUser.has_permission', return_value=True)
    @patch('ai_options.views.get_provider')
    def test_basket_rejects_quantity_that_is_not_a_lot_multiple(self, get_provider, _permission):
        provider = Mock()
        provider.margin_instruments_for_keys.return_value = {'MCX_FO|GOLDM': self.contract}
        get_provider.return_value = provider
        response = self.client.post('/api/options/margin/basket/', {
            'product': 'D',
            'instruments': [{
                'instrument_key': 'MCX_FO|GOLDM',
                'quantity': 150,
                'transaction_type': 'BUY',
            }],
        }, format='json')
        self.assertEqual(response.status_code, 400)
        provider.margin_estimate.assert_not_called()

    @patch('ai_options.views.IsBrokerAccountUser.has_permission', return_value=True)
    @patch('ai_options.views.get_provider')
    def test_basket_rejects_unknown_instrument_key(self, get_provider, _permission):
        provider = Mock()
        provider.margin_instruments_for_keys.return_value = {}
        get_provider.return_value = provider
        response = self.client.post('/api/options/margin/basket/', {
            'product': 'D',
            'instruments': [{
                'instrument_key': 'MCX_FO|UNKNOWN',
                'quantity': 100,
                'transaction_type': 'BUY',
            }],
        }, format='json')
        self.assertEqual(response.status_code, 400)
        provider.margin_estimate.assert_not_called()

    @patch('ai_options.views.IsBrokerAccountUser.has_permission', return_value=True)
    @patch('ai_options.views.get_provider')
    def test_basket_enforces_twenty_instrument_limit(self, get_provider, _permission):
        provider = Mock()
        get_provider.return_value = provider
        instruments = [
            {'instrument_key': f'MCX_FO|GOLD{index}', 'quantity': 100, 'transaction_type': 'BUY'}
            for index in range(21)
        ]
        response = self.client.post('/api/options/margin/basket/', {
            'product': 'D',
            'instruments': instruments,
        }, format='json')
        self.assertEqual(response.status_code, 400)
        provider.margin_instruments_for_keys.assert_not_called()
