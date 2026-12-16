from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from market.services import MarketDataError
from .models import UserRiskProfile
from .views import _broker_daily_pnl_context, _user_risk_context, _validated_risk_preset_settings


class BrokerDailyPnLGuardrailTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(
            username='broker-risk-user',
            password='test-password-123',
        )
        self.profile = UserRiskProfile.objects.create(
            user=self.user,
            max_daily_loss=1000,
            use_broker_daily_pnl=True,
        )

    def tearDown(self):
        cache.clear()

    @patch('ai_options.views.get_provider')
    def test_sums_upstox_realised_and_unrealised_day_pnl(self, get_provider):
        provider = Mock()
        provider.portfolio_snapshot.return_value = {
            'captured_at': '2026-12-16T10:00:00+05:30',
            'positions': [
                {'quantity': 10, 'pnl': -900, 'realised': -100, 'unrealised': -800},
                {'quantity': 0, 'realised': -200, 'unrealised': 0},
                {'quantity': -2, 'realised': 50, 'unrealised': -100},
            ],
        }
        get_provider.return_value = provider
        result = _broker_daily_pnl_context(self.user)
        self.assertEqual(result['status'], 'AVAILABLE')
        self.assertEqual(result['daily_pnl'], -1150.0)
        self.assertEqual(result['open_positions'], 2)
        get_provider.assert_called_once_with('upstox')

    @patch('ai_options.views.get_provider')
    def test_missing_daily_pnl_fields_make_snapshot_incomplete(self, get_provider):
        provider = Mock()
        provider.portfolio_snapshot.return_value = {
            'positions': [{'quantity': 1, 'pnl': -500, 'trading_symbol': 'NIFTY'}],
        }
        get_provider.return_value = provider
        result = _broker_daily_pnl_context(self.user)
        self.assertEqual(result['status'], 'INCOMPLETE')
        self.assertIsNone(result['daily_pnl'])

    @patch('ai_options.views.get_provider')
    def test_daily_guardrail_uses_day_components_not_net_lifetime_pnl(self, get_provider):
        provider = Mock()
        provider.portfolio_snapshot.return_value = {
            'positions': [{'quantity': 1, 'pnl': 9999, 'realised': 5, 'unrealised': -2}],
        }
        get_provider.return_value = provider
        result = _broker_daily_pnl_context(self.user)
        self.assertEqual(result['status'], 'AVAILABLE')
        self.assertEqual(result['daily_pnl'], 3.0)

    @patch('ai_options.views.get_provider')
    def test_broker_daily_loss_blocks_new_risk(self, get_provider):
        provider = Mock()
        provider.portfolio_snapshot.return_value = {
            'positions': [{'quantity': 1, 'pnl': -1250, 'realised': -250, 'unrealised': -1000}],
        }
        get_provider.return_value = provider
        context = _user_risk_context(self.user, self.profile)
        self.assertEqual(context['daily_pnl_source'], 'UPSTOX_BROKER_POSITIONS')
        self.assertEqual(context['daily_realized_pnl'], -1250.0)
        self.assertTrue(context['trading_blocked'])
        self.assertTrue(any('maximum daily loss' in reason for reason in context['block_reasons']))

    @patch('ai_options.views.get_provider')
    def test_unavailable_broker_feed_fails_closed_when_enabled(self, get_provider):
        provider = Mock()
        provider.portfolio_snapshot.side_effect = MarketDataError('Access token expired.')
        get_provider.return_value = provider
        context = _user_risk_context(self.user, self.profile)
        self.assertEqual(context['daily_pnl_source'], 'UPSTOX_UNAVAILABLE')
        self.assertEqual(context['broker_daily_pnl']['status'], 'UNAVAILABLE')
        self.assertTrue(context['trading_blocked'])

    @patch('ai_options.views.get_provider')
    def test_disabled_guardrail_uses_manual_journal_without_broker_call(self, get_provider):
        self.profile.use_broker_daily_pnl = False
        self.profile.save(update_fields=['use_broker_daily_pnl'])
        context = _user_risk_context(self.user, self.profile)
        self.assertEqual(context['daily_pnl_source'], 'MANUAL_OPTIONS_JOURNAL')
        self.assertEqual(context['broker_daily_pnl']['status'], 'DISABLED')
        get_provider.assert_not_called()

    def test_risk_presets_accept_broker_guardrail_boolean(self):
        result = _validated_risk_preset_settings({
            'risk_percent': '1',
            'use_broker_daily_pnl': True,
        })
        self.assertTrue(result['use_broker_daily_pnl'])

    def test_risk_settings_api_persists_broker_guardrail(self):
        client = APIClient()
        client.force_authenticate(user=self.user)
        response = client.patch(
            '/api/options/risk/settings/',
            {'use_broker_daily_pnl': False},
            format='json',
        )
        self.assertEqual(response.status_code, 200)
        self.profile.refresh_from_db()
        self.assertFalse(self.profile.use_broker_daily_pnl)
