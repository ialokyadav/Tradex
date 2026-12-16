from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient

from .views import _broker_funds_margin_payload


def sample_funds_margin():
    return {
        'available_to_trade': {
            'total': 1500.0,
            'cash_available_to_trade': {
                'total': 1000.0,
                'cash': {
                    'opening_balance': 1200.0,
                    'added_today': 100.0,
                    'withdrawn_today': -50.0,
                    'amount_from_stock_sale': 0.0,
                    'unpaid_charges': 5.0,
                },
                'margin_used': {
                    'total': 300.0,
                    'span_exposure': 100.0,
                    'cash_margin_var_elm': 50.0,
                    'premium_present': 25.0,
                    'mtf': 0.0,
                    'delivery_margin': {'total': 10.0, 'equity': 5.0, 'fo_settlement': 5.0},
                    'loss': {'total': 125.0, 'realised': 50.0, 'unrealised': 75.0},
                },
            },
            'pledge_available_to_trade': {
                'total': 500.0,
                'margin_from_pledge': {'total': 600.0, 'equity': 550.0, 'mutual_funds': 50.0},
                'margin_used': {
                    'total': 100.0,
                    'span_exposure': 20.0,
                    'cash_margin_var_elm': 10.0,
                    'premium_present': 0.0,
                    'mtf': 0.0,
                    'delivery_margin': {'total': 0.0, 'equity': 0.0, 'fo_settlement': 0.0},
                },
            },
        },
        'unavailable_to_trade': {
            'cash_unavailable_to_trade': {
                'unsettled_profit': {'todays_profit': 10.0, 'previous_days': 20.0},
            },
            'pledge_unavailable_to_trade': {'equity': 0.0, 'mutual_funds': 0.0},
        },
    }


class BrokerFundsMarginPayloadTests(SimpleTestCase):
    def test_normalizes_v3_cash_pledge_and_unavailable_balances(self):
        result = _broker_funds_margin_payload(sample_funds_margin())
        self.assertEqual(result['status'], 'AVAILABLE')
        self.assertEqual(result['available_to_trade']['available_to_trade_total'], 1500.0)
        self.assertEqual(result['available_to_trade']['cash_available_to_trade'], 1000.0)
        self.assertEqual(result['available_to_trade']['pledge_available_to_trade'], 500.0)
        self.assertEqual(result['available_to_trade']['total_margin_used'], 400.0)
        self.assertEqual(result['available_to_trade']['cash_margin']['span_exposure'], 100.0)
        self.assertEqual(result['available_to_trade']['cash_margin']['realised_loss'], 50.0)
        self.assertEqual(result['unavailable_to_trade']['unsettled_profit_today'], 10.0)

    def test_missing_required_totals_returns_incomplete_not_zero(self):
        result = _broker_funds_margin_payload({'available_to_trade': {}})
        self.assertEqual(result['status'], 'INCOMPLETE')
        self.assertEqual(result['available_to_trade'] if 'available_to_trade' in result else None, None)
        self.assertIn('available_to_trade_total', result['missing_fields'])

    def test_non_finite_required_totals_are_rejected(self):
        raw = sample_funds_margin()
        raw['available_to_trade']['total'] = float('nan')
        result = _broker_funds_margin_payload(raw)
        self.assertEqual(result['status'], 'INCOMPLETE')
        self.assertIn('available_to_trade_total', result['missing_fields'])


class BrokerFundsMarginApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(
            username='funds-margin-user',
            password='test-password-123',
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def tearDown(self):
        cache.clear()

    @patch('ai_options.views.IsBrokerAccountUser.has_permission', return_value=True)
    @patch('ai_options.views.get_provider')
    def test_endpoint_returns_read_only_v3_snapshot(self, get_provider, _permission):
        provider = Mock()
        provider.funds_and_margin.return_value = sample_funds_margin()
        get_provider.return_value = provider
        response = self.client.get('/api/options/portfolio/broker/funds-margin/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'AVAILABLE')
        self.assertEqual(response.data['source'], 'upstox_v3')
        self.assertEqual(response.data['available_to_trade']['total_margin_used'], 400.0)
        provider.funds_and_margin.assert_called_once_with()
        get_provider.assert_called_once_with('upstox')
