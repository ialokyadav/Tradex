from django.db import IntegrityError, transaction
from django.test import SimpleTestCase
from .analytics import calendar_diagonal_strategy_payoff, option_analytics, strategy_payoff, strategy_risk_profile
from .greeks import black_scholes_greeks
from .risk import calculate_position_risk

class OptionsAnalyticsTests(SimpleTestCase):
    def test_pcr_and_max_pain(self):
        chain = {'chain': [{'strike':100,'call':{'oi':10},'put':{'oi':20}}, {'strike':110,'call':{'oi':20},'put':{'oi':10}}]}
        result = option_analytics(chain)
        self.assertEqual(result['pcr'], 1.0)
        self.assertIn(result['max_pain'], (100, 110))
    def test_long_call_payoff(self):
        self.assertEqual(strategy_payoff([{'type':'CE','side':'BUY','strike':100,'premium':5,'quantity':1}], 110), 5)
    def test_greeks_are_finite(self):
        result = black_scholes_greeks(100, 100, 30, 0.07, 0.2, 'CE')
        self.assertGreater(result['theoretical_price'], 0)
        self.assertGreater(result['gamma'], 0)
        self.assertGreater(result['vega_per_1pct_iv'], 0)
    def test_position_size_respects_risk_and_lot(self):
        result = calculate_position_risk(100000, 1, 100, 75, 25)
        self.assertEqual(result['quantity_units'] % 25, 0)
        self.assertLessEqual(result['max_loss_at_stop'], 1000)
    def test_daily_loss_limit_blocks_new_risk(self):
        result = calculate_position_risk(100000, 1, 100, 75, 25, daily_pnl=-5000, max_daily_loss=5000)
        self.assertEqual(result['quantity_units'], 0)


from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient
from .models import SmartAlert

class SmartAlertTests(TestCase):
    def setUp(self):
        self.user=get_user_model().objects.create_user(username='trader',password='test-password-123')
        self.client=APIClient()
        self.client.force_authenticate(user=self.user)
    def test_create_price_alert(self):
        response=self.client.post('/api/options/alerts/',{'alert_type':'PRICE','operator':'ABOVE','threshold':'25000','provider':'upstox','symbol':'NIFTY'},format='json')
        self.assertEqual(response.status_code,201)
        self.assertEqual(SmartAlert.objects.filter(user=self.user).count(),1)
    def test_option_alert_requires_contract(self):
        response=self.client.post('/api/options/alerts/',{'alert_type':'IV','operator':'ABOVE','threshold':'20','provider':'upstox'},format='json')
        self.assertEqual(response.status_code,400)
    def test_alerts_are_user_scoped(self):
        SmartAlert.objects.create(user=self.user,alert_type='PRICE',operator='ABOVE',threshold='25000')
        other=get_user_model().objects.create_user(username='other',password='test-password-123')
        client=APIClient(); client.force_authenticate(user=other)
        self.assertEqual(client.get('/api/options/alerts/').data,[])


from datetime import date, datetime, timedelta, timezone
from .analytics import STRATEGY_PRESETS, calculate_option_charges
from .data import _annualized_atm_iv, archive_option_chain
from .expiry import expiry_analytics
from .models import OptionChainSnapshot


class OptionsHistoryAndAdvancedToolsTests(TestCase):
    def _chain(self, iv=15):
        expiry = (date.today() + timedelta(days=14)).isoformat()
        return {
            'underlying': 'NIFTY',
            'spot': 25000,
            'expiry': expiry,
            'source': 'upstox',
            'chain': [{
                'strike': 25000,
                'call': {'iv': iv, 'ltp': 120, 'oi': 100},
                'put': {'iv': iv, 'ltp': 110, 'oi': 120},
            }],
        }

    def test_atm_iv_is_normalized_to_annual_decimal(self):
        self.assertAlmostEqual(_annualized_atm_iv(self._chain(15)), 0.15)
        self.assertAlmostEqual(_annualized_atm_iv(self._chain(0.2)), 0.2)

    def test_chain_history_endpoint_returns_archived_contract_marks(self):
        for premium in (100, 105):
            OptionChainSnapshot.objects.create(
                provider='upstox',
                underlying='NIFTY',
                expiry=(date.today() + timedelta(days=14)).isoformat(),
                spot='25000',
                atm_iv='0.15',
                chain=[{
                    'strike': 25000,
                    'call': {'ltp': premium, 'iv': 15, 'oi': 100},
                    'put': {'ltp': 110, 'iv': 15, 'oi': 120},
                }],
            )
        response = APIClient().get(
            '/api/options/history/?provider=upstox&strike=25000&option_type=CE'
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['kind'], 'CONTRACT_HISTORY')
        self.assertEqual([point['premium'] for point in response.data['points']], [100, 105])

    def test_iv_rank_and_percentile_use_archived_history(self):
        chain = self._chain(15)
        history = [
            (0.10 if index % 2 == 0 else 0.20, datetime(2026, 12, 1 + index // 4, 10, 0, tzinfo=timezone.utc))
            for index in range(20)
        ]
        result = expiry_analytics(chain, [], history)
        self.assertEqual(result['iv_rank'], 50)
        self.assertEqual(result['iv_percentile'], 50)
        self.assertEqual(result['iv_history_observations'], 20)
        self.assertEqual(result['iv_history_dates'], 5)
        self.assertEqual(result['iv_rank_status'], 'CALCULATED_FROM_ARCHIVED_EXPIRY_OBSERVATIONS')

    def test_iv_rank_is_not_claimed_without_history(self):
        insufficient = [(0.10, datetime(2026, 12, 1 + index, 10, 0, tzinfo=timezone.utc)) for index in range(2)]
        result = expiry_analytics(self._chain(15), [], insufficient)
        self.assertIsNone(result['iv_rank'])
        self.assertEqual(result['iv_rank_status'], 'INSUFFICIENT_HISTORY')

    def test_strategy_presets_cover_common_defined_and_long_volatility_structures(self):
        ids = {item['id'] for item in STRATEGY_PRESETS}
        self.assertIn('iron_condor', ids)
        self.assertIn('long_straddle', ids)
        self.assertIn('bull_call_spread', ids)

    def test_charges_use_only_the_user_supplied_schedule(self):
        result = calculate_option_charges(
            [
                {'side': 'BUY', 'premium': 100, 'quantity': 25},
                {'side': 'SELL', 'premium': 80, 'quantity': 25},
            ],
            {
                'brokerage_per_order': 20,
                'exchange_transaction_percent': 0.05,
                'stt_percent': 0.1,
                'gst_percent': 18,
                'sebi_per_crore': 10,
                'stamp_duty_percent': 0.003,
            },
        )
        self.assertEqual(result['buy_premium_turnover'], 2500)
        self.assertEqual(result['sell_premium_turnover'], 2000)
        self.assertEqual(result['brokerage'], 40)
        self.assertGreater(result['total_estimated_charges'], 40)

    def test_charge_calculator_rejects_negative_rates(self):
        with self.assertRaises(ValueError):
            calculate_option_charges(
                [{'side': 'BUY', 'premium': 100, 'quantity': 1}],
                {'stt_percent': -0.1},
            )

    def test_greeks_surface_endpoint_is_bounded_and_returns_scenario_matrix(self):
        response = APIClient().get(
            '/api/options/greeks/surface/?spot=25000&strike=25000&days=7&iv=0.2&type=CE&points=3'
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data['spot_scenarios']), 3)
        self.assertEqual(len(response.data['surface']), 3)
        self.assertEqual(len(response.data['surface'][0]['values']), 3)

    def test_strategy_presets_endpoint_is_public_and_read_only(self):
        response = APIClient().get('/api/options/strategy/presets/')
        self.assertEqual(response.status_code, 200)
        self.assertGreaterEqual(len(response.data['presets']), 8)


from unittest.mock import ANY, Mock, patch, call
from django.core.management import call_command
from rest_framework.response import Response
from .models import SmartAlertEvent


class AlertOperationsTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='alert-owner', password='test-password-123')
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_triggered_alert_is_retained_in_user_event_history(self):
        self.user.email = 'alerts@example.com'
        self.user.save(update_fields=['email'])
        SmartAlert.objects.create(
            user=self.user,
            symbol='NIFTY',
            alert_type='PRICE',
            operator='ABOVE',
            threshold='25000',
            provider='upstox',
            email_on_trigger=True,
        )
        provider = Mock()
        provider.name = 'upstox'
        provider.overview.return_value = {
            'indices': [{'symbol': 'NIFTY 50', 'value': 25100}],
            'stocks': [],
        }
        with patch('ai_options.views.get_provider', return_value=provider):
            response = self.client.post('/api/options/alerts/check/', {}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data['results'][0]['triggered'])
        self.assertEqual(SmartAlertEvent.objects.filter(user=self.user).count(), 1)
        queued_event = SmartAlertEvent.objects.get(user=self.user)
        self.assertEqual(queued_event.email_status, 'PENDING')
        events = self.client.get('/api/options/alerts/events/')
        self.assertEqual(events.status_code, 200)
        self.assertEqual(events.data[0]['symbol'], 'NIFTY')

    def test_email_opt_in_requires_an_account_email(self):
        response = self.client.post('/api/options/alerts/', {
            'alert_type': 'PRICE',
            'operator': 'ABOVE',
            'threshold': '25000',
            'provider': 'upstox',
            'email_on_trigger': True,
        }, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('email address', response.data['detail'])

    def test_email_opt_in_is_saved_on_alert(self):
        self.user.email = 'trader@example.com'
        self.user.save(update_fields=['email'])
        response = self.client.post('/api/options/alerts/', {
            'alert_type': 'PRICE',
            'operator': 'ABOVE',
            'threshold': '25000',
            'provider': 'upstox',
            'email_on_trigger': True,
        }, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertTrue(SmartAlert.objects.get(user=self.user).email_on_trigger)

    def test_each_one_shot_alert_can_create_only_one_event(self):
        alert = SmartAlert.objects.create(
            user=self.user,
            symbol='NIFTY',
            alert_type='PRICE',
            operator='ABOVE',
            threshold='25000',
            provider='upstox',
        )
        SmartAlertEvent.objects.create(
            user=self.user,
            alert=alert,
            symbol='NIFTY',
            alert_type='PRICE',
            provider='upstox',
            value='25100',
            threshold='25000',
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                SmartAlertEvent.objects.create(
                    user=self.user,
                    alert=alert,
                    symbol='NIFTY',
                    alert_type='PRICE',
                    provider='upstox',
                    value='25200',
                    threshold='25000',
                )

    def test_alert_event_history_is_user_scoped(self):
        SmartAlertEvent.objects.create(
            user=self.user,
            symbol='NIFTY',
            alert_type='PRICE',
            provider='upstox',
            value='25100',
            threshold='25000',
        )
        other = get_user_model().objects.create_user(username='different-owner', password='test-password-123')
        client = APIClient()
        client.force_authenticate(user=other)
        self.assertEqual(client.get('/api/options/alerts/events/').data, [])

    def test_scheduled_alert_command_is_safe_when_no_alerts_are_active(self):
        output = call_command('check_option_alerts', verbosity=0)
        self.assertIsNone(output)

    def test_scheduler_command_calls_shared_alert_evaluator(self):
        SmartAlert.objects.create(
            user=self.user,
            symbol='NIFTY',
            alert_type='PRICE',
            operator='ABOVE',
            threshold='25000',
            provider='upstox',
        )
        with patch(
            'ai_options.management.commands.check_option_alerts.SmartAlertCheckView.post',
            return_value=Response({'results': [{'triggered': True}]}),
        ) as mocked:
            call_command('check_option_alerts', verbosity=0)
        mocked.assert_called_once()


    @override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
    def test_pending_email_event_is_delivered_and_status_is_recorded(self):
        from django.core import mail

        self.user.email = 'alerts@example.com'
        self.user.save(update_fields=['email'])
        event = SmartAlertEvent.objects.create(
            user=self.user,
            symbol='NIFTY',
            alert_type='PRICE',
            provider='upstox',
            value='25100',
            threshold='25000',
            payload={'operator': 'ABOVE'},
            email_status='PENDING',
        )
        call_command('send_pending_option_alert_emails', verbosity=0)
        event.refresh_from_db()
        self.assertEqual(event.email_status, 'SENT')
        self.assertEqual(event.email_attempts, 1)
        self.assertEqual(event.email_last_error, '')
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('NIFTY', mail.outbox[0].subject)

    @override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
    def test_failed_email_delivery_is_recorded_for_bounded_retry(self):
        self.user.email = 'alerts@example.com'
        self.user.save(update_fields=['email'])
        event = SmartAlertEvent.objects.create(
            user=self.user,
            symbol='NIFTY',
            alert_type='PRICE',
            provider='upstox',
            value='25100',
            threshold='25000',
            email_status='PENDING',
        )
        with patch(
            'ai_options.management.commands.send_pending_option_alert_emails.send_mail',
            side_effect=RuntimeError('SMTP unavailable'),
        ):
            call_command('send_pending_option_alert_emails', verbosity=0)
        event.refresh_from_db()
        self.assertEqual(event.email_status, 'FAILED')
        self.assertEqual(event.email_attempts, 1)
        self.assertIn('SMTP unavailable', event.email_last_error)


from .models import OptionTrade


class OptionJournalAndPortfolioRiskTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='journal-owner', password='test-password-123')
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_create_close_and_summarize_option_trade(self):
        expiry = (date.today() + timedelta(days=14)).isoformat()
        created = self.client.post('/api/options/journal/', {
            'expiry': expiry,
            'strike': '25000',
            'option_type': 'CE',
            'side': 'BUY',
            'quantity': 25,
            'entry_premium': '100',
            'charges': '10',
            'setup': 'Breakout',
            'entry_notes': 'Planned entry',
        }, format='json')
        self.assertEqual(created.status_code, 201)
        trade_id = created.data['id']
        self.assertEqual(created.data['status'], 'OPEN')
        self.assertEqual(created.data['strategy_id'], '')

        closed = self.client.post(f'/api/options/journal/{trade_id}/close/', {
            'exit_premium': '120',
            'charges': '20',
            'exit_notes': 'Target reached',
        }, format='json')
        self.assertEqual(closed.status_code, 200)
        self.assertEqual(closed.data['gross_pnl'], 500)
        self.assertEqual(closed.data['net_pnl'], 480)

        journal = self.client.get('/api/options/journal/')
        self.assertEqual(journal.status_code, 200)
        self.assertEqual(journal.data['performance']['closed_trades'], 1)
        self.assertEqual(journal.data['performance']['net_realized_pnl'], 480)
        self.assertEqual(journal.data['performance']['win_rate_percent'], 100)

    def test_journal_persists_validated_strategy_id_separately_from_setup_notes(self):
        payload = {
            'expiry': (date.today() + timedelta(days=14)).isoformat(),
            'strike': '25000',
            'option_type': 'CE',
            'side': 'BUY',
            'quantity': 25,
            'entry_premium': '100',
            'strategy_id': 'bull_call_spread',
            'setup': '15m BOS after opening-range sweep',
        }
        response = self.client.post('/api/options/journal/', payload, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['strategy_id'], 'bull_call_spread')
        self.assertEqual(response.data['setup'], '15m BOS after opening-range sweep')
        trade = OptionTrade.objects.get(id=response.data['id'])
        self.assertEqual(trade.strategy_id, 'bull_call_spread')

    def test_journal_rejects_unknown_strategy_id(self):
        response = self.client.post('/api/options/journal/', {
            'expiry': (date.today() + timedelta(days=14)).isoformat(),
            'strike': '25000',
            'option_type': 'CE',
            'side': 'BUY',
            'quantity': 25,
            'entry_premium': '100',
            'strategy_id': 'invented_strategy',
        }, format='json')
        self.assertEqual(response.status_code, 400)

    def test_journal_records_are_user_scoped(self):
        trade = OptionTrade.objects.create(
            user=self.user,
            expiry=(date.today() + timedelta(days=7)).isoformat(),
            strike='25000',
            option_type='PE',
            side='BUY',
            quantity=25,
            entry_premium='80',
        )
        other = get_user_model().objects.create_user(username='journal-other', password='test-password-123')
        client = APIClient()
        client.force_authenticate(user=other)
        response = client.post(f'/api/options/journal/{trade.id}/close/', {'exit_premium': '90'}, format='json')
        self.assertEqual(response.status_code, 404)

    def test_journal_rejects_past_expiry_and_invalid_premium(self):
        response = self.client.post('/api/options/journal/', {
            'expiry': (date.today() - timedelta(days=1)).isoformat(),
            'strike': '25000',
            'option_type': 'CE',
            'side': 'BUY',
            'quantity': 25,
            'entry_premium': '100',
        }, format='json')
        self.assertEqual(response.status_code, 400)

    def test_portfolio_greeks_aggregate_manual_position_exposure(self):
        response = self.client.post('/api/options/portfolio/greeks/', {
            'positions': [
                {'spot': 25000, 'strike': 25000, 'days': 14, 'iv': 0.2, 'type': 'CE', 'side': 'BUY', 'quantity': 2, 'contract_multiplier': 25},
                {'spot': 25000, 'strike': 25000, 'days': 14, 'iv': 0.2, 'type': 'PE', 'side': 'SELL', 'quantity': 1, 'contract_multiplier': 25},
            ],
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data['positions']), 2)
        self.assertIn('delta', response.data['portfolio_greeks'])
        self.assertIn('gamma', response.data['portfolio_greeks'])

    def test_portfolio_greeks_reject_invalid_positions(self):
        response = self.client.post('/api/options/portfolio/greeks/', {
            'positions': [{'spot': 25000, 'strike': 25000, 'days': 7, 'iv': 0.2, 'type': 'CALL'}],
        }, format='json')
        self.assertEqual(response.status_code, 400)


from .data import get_option_contracts


class OptionContractMasterTests(SimpleTestCase):
    class Provider:
        name = 'upstox'
        base_url = 'https://api.upstox.com'

        def _instruments(self):
            return {'NIFTY 50': 'NSE_INDEX|Nifty 50'}

        def _request(self, url, params):
            self.requested = (url, params)
            return [
                {
                    'name': 'NIFTY 25000 CE',
                    'exchange': 'NSE',
                    'segment': 'NSE_FO',
                    'expiry': '2026-12-31',
                    'instrument_key': 'NSE_FO|NIFTYTESTCE',
                    'exchange_token': '999001',
                    'trading_symbol': 'NIFTY 25000 CE 31 DEC 26',
                    'instrument_type': 'CE',
                    'underlying_key': 'NSE_INDEX|Nifty 50',
                    'underlying_symbol': 'NIFTY',
                    'strike_price': 25000,
                    'lot_size': 65,
                    'tick_size': 0.05,
                    'freeze_quantity': 1800,
                    'minimum_lot': 65,
                    'weekly': True,
                },
                {
                    'instrument_type': 'FUT',
                    'strike_price': 25000,
                    'lot_size': 65,
                    'tick_size': 0.05,
                    'expiry': '2026-12-31',
                    'instrument_key': 'NSE_FO|FUT',
                },
            ]

    @patch('ai_options.data.get_provider')
    def test_contract_master_uses_broker_lot_tick_and_freeze_fields(self, get_provider_mock):
        provider = self.Provider()
        get_provider_mock.return_value = provider
        result = get_option_contracts('upstox', '2026-12-31')
        self.assertEqual(result['count'], 1)
        contract = result['contracts'][0]
        self.assertEqual(contract['lot_size'], 65)
        self.assertEqual(contract['tick_size'], 0.05)
        self.assertEqual(contract['freeze_quantity'], 1800)
        self.assertEqual(contract['instrument_type'], 'CE')
        self.assertEqual(provider.requested[1]['expiry_date'], '2026-12-31')

    @patch('ai_options.views.get_option_contracts')
    def test_contract_master_endpoint_returns_live_contract_spec_fields(self, get_contracts):
        get_contracts.return_value = {
            'source': 'upstox',
            'status': 'BROKER_CONTRACT_MASTER',
            'count': 1,
            'contracts': [{'lot_size': 65, 'tick_size': 0.05, 'freeze_quantity': 1800}],
        }
        response = APIClient().get('/api/options/contracts/?provider=upstox&expiry=2026-12-31')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['contracts'][0]['lot_size'], 65)

    def test_yahoo_contract_master_is_explicitly_unavailable(self):
        with self.assertRaises(Exception):
            get_option_contracts('yahoo')


class RiskAndGreeksInputValidationTests(SimpleTestCase):
    def test_risk_rejects_non_finite_values(self):
        for value in (float('nan'), float('inf'), float('-inf')):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    calculate_position_risk(100000, 1, value, 75, 25)

    def test_risk_supports_short_trade_target_direction(self):
        result = calculate_position_risk(100000, 1, 100, 125, 1, side='SELL')
        self.assertEqual(result['quantity_units'], 40)
        self.assertEqual(result['max_profit_targets'], [1000, 2000, 3000])
        self.assertEqual(result['side'], 'SELL')

    def test_risk_requires_stop_on_correct_side(self):
        with self.assertRaisesMessage(ValueError, 'stop_loss must be below'):
            calculate_position_risk(100000, 1, 100, 105, 25)
        with self.assertRaisesMessage(ValueError, 'stop_loss must be above'):
            calculate_position_risk(100000, 1, 100, 95, 25, side='SELL')

    def test_greeks_reject_non_finite_values_and_unknown_option_type(self):
        for value in (float('nan'), float('inf'), float('-inf')):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    black_scholes_greeks(100, 100, 30, .07, value, 'CE')
        with self.assertRaisesMessage(ValueError, 'option_type must be'):
            black_scholes_greeks(100, 100, 30, .07, .2, 'CALL')


class OptionChainArchiveDeduplicationTests(TestCase):
    def test_repeated_reads_within_window_do_not_duplicate_history_samples(self):
        expiry = (date.today() + timedelta(days=14)).isoformat()
        payload = {
            'source': 'upstox',
            'underlying': 'NIFTY',
            'expiry': expiry,
            'spot': 25000,
            'chain': [{
                'strike': 25000,
                'call': {'iv': 15, 'ltp': 100},
                'put': {'iv': 16, 'ltp': 105},
            }],
        }
        first = archive_option_chain(payload)
        second = archive_option_chain(payload)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(OptionChainSnapshot.objects.count(), 1)

    def test_yahoo_chain_payload_is_never_archived(self):
        payload = {
            'source': 'yahoo',
            'underlying': 'NIFTY',
            'expiry': (date.today() + timedelta(days=14)).isoformat(),
            'spot': 25000,
            'chain': [{'strike': 25000}],
        }
        self.assertIsNone(archive_option_chain(payload))
        self.assertEqual(OptionChainSnapshot.objects.count(), 0)


from types import SimpleNamespace
from .premium_ml import FEATURES, build_training_samples, train_premium_forecaster


class OptionsPremiumMLDataTests(TestCase):
    def _snapshot(self, index, premium):
        captured = datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc) + timedelta(minutes=15 * index)
        return SimpleNamespace(
            captured_at=captured,
            expiry='2027-01-28',
            spot=25000 + index * 5,
            chain=[{
                'strike': 25000,
                'call': {
                    'instrument_key': 'NSE_FO|NIFTY_TEST_CE',
                    'ltp': premium,
                    'bid': premium - 0.5,
                    'ask': premium + 0.5,
                    'iv': 15,
                    'oi': 10000 + index * 100,
                    'volume': 2000 + index * 10,
                    'delta': 0.5,
                    'gamma': 0.001,
                    'theta': -4,
                    'vega': 12,
                },
                'put': {
                    'instrument_key': 'NSE_FO|NIFTY_TEST_PE',
                    'ltp': premium + 5,
                    'bid': premium + 4.5,
                    'ask': premium + 5.5,
                    'iv': 16,
                    'oi': 9000 + index * 90,
                    'volume': 1800 + index * 9,
                    'delta': -0.5,
                    'gamma': 0.001,
                    'theta': -4,
                    'vega': 12,
                },
            }],
        )

    def test_real_observation_pairs_generate_next_snapshot_contract_labels(self):
        snapshots = [self._snapshot(0, 100), self._snapshot(1, 110), self._snapshot(2, 121)]
        samples, summary = build_training_samples(snapshots)
        call = next(item for item in samples if item['option_type'] == 'CE')
        self.assertAlmostEqual(call['target'], 0.10)
        self.assertEqual(len(call['features']), len(FEATURES))
        self.assertEqual(summary['sample_count'], 4)
        self.assertEqual(summary['unique_contracts'], 2)
        self.assertEqual(summary['snapshots_considered'], 3)

    def test_missing_instrument_or_premium_is_not_used_as_a_training_sample(self):
        snapshots = [self._snapshot(0, 100)]
        snapshots[0].chain[0]['call']['instrument_key'] = None
        snapshots[0].chain[0]['put']['ltp'] = None
        samples, summary = build_training_samples(snapshots)
        self.assertEqual(samples, [])
        self.assertEqual(summary['sample_count'], 0)

    def test_premium_model_refuses_to_train_on_insufficient_archived_history(self):
        for index in range(4):
            snapshot = self._snapshot(index, 100 + index)
            OptionChainSnapshot.objects.create(
                provider='upstox',
                underlying='NIFTY',
                expiry=snapshot.expiry,
                spot=str(snapshot.spot),
                atm_iv='0.15',
                chain=snapshot.chain,
                captured_at=snapshot.captured_at,
            )
        result = train_premium_forecaster('upstox')
        self.assertEqual(result['status'], 'INSUFFICIENT_HISTORY')
        self.assertEqual(result['data']['sample_count'], 6)


class StrategyRiskProfileTests(SimpleTestCase):
    def test_bull_call_spread_has_defined_risk_and_one_breakeven(self):
        from .analytics import strategy_risk_profile

        result = strategy_risk_profile([
            {'type': 'CE', 'side': 'BUY', 'strike': 100, 'premium': 10, 'quantity': 1},
            {'type': 'CE', 'side': 'SELL', 'strike': 120, 'premium': 4, 'quantity': 1},
        ])
        self.assertEqual(result['maximum_loss'], 6)
        self.assertEqual(result['maximum_profit'], 14)
        self.assertFalse(result['max_profit_unlimited'])
        self.assertFalse(result['max_loss_unlimited'])
        self.assertEqual(result['breakeven_points'], [106.0])

    def test_long_call_reports_unlimited_profit_and_premium_limited_loss(self):
        from .analytics import strategy_risk_profile

        result = strategy_risk_profile([
            {'type': 'CE', 'side': 'BUY', 'strike': 100, 'premium': 5, 'quantity': 1},
        ])
        self.assertIsNone(result['maximum_profit'])
        self.assertTrue(result['max_profit_unlimited'])
        self.assertEqual(result['maximum_loss'], 5)
        self.assertFalse(result['max_loss_unlimited'])
        self.assertEqual(result['breakeven_points'], [105.0])

    def test_naked_short_call_reports_unlimited_loss(self):
        from .analytics import strategy_risk_profile

        result = strategy_risk_profile([
            {'type': 'CE', 'side': 'SELL', 'strike': 100, 'premium': 5, 'quantity': 1},
        ])
        self.assertEqual(result['maximum_profit'], 5)
        self.assertTrue(result['max_loss_unlimited'])
        self.assertIsNone(result['maximum_loss'])
        self.assertEqual(result['breakeven_points'], [105.0])

    def test_long_straddle_reports_two_breakevens(self):
        from .analytics import strategy_risk_profile

        result = strategy_risk_profile([
            {'type': 'CE', 'side': 'BUY', 'strike': 100, 'premium': 5, 'quantity': 1},
            {'type': 'PE', 'side': 'BUY', 'strike': 100, 'premium': 5, 'quantity': 1},
        ])
        self.assertEqual(result['breakeven_points'], [90.0, 110.0])
        self.assertEqual(result['maximum_loss'], 10)
        self.assertTrue(result['max_profit_unlimited'])

    def test_risk_profile_rejects_fractional_quantity(self):
        from .analytics import strategy_risk_profile

        with self.assertRaisesMessage(ValueError, 'positive integer'):
            strategy_risk_profile([
                {'type': 'CE', 'side': 'BUY', 'strike': 100, 'premium': 5, 'quantity': 0.5},
            ])


class StrategyRiskProfileAPITests(SimpleTestCase):
    def test_payoff_api_returns_risk_profile_and_scenarios(self):
        client = APIClient()
        response = client.post('/api/options/strategy/payoff/', {
            'legs': [
                {'type': 'CE', 'side': 'BUY', 'strike': 100, 'premium': 10, 'quantity': 1},
                {'type': 'CE', 'side': 'SELL', 'strike': 120, 'premium': 4, 'quantity': 1},
            ],
            'expiry_spots': [90, 100, 110, 130],
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['risk_profile']['breakeven_points'], [106.0])
        self.assertEqual(response.data['risk_profile']['maximum_profit'], 14)
        self.assertEqual(len(response.data['scenarios']), 4)


class PortfolioStressTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='stress-trader',
            password='test-password-123',
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def _position(self, mark=None):
        model_mark = black_scholes_greeks(25000, 25000, 30, 0.07, 0.2, 'CE')['theoretical_price']
        return {
            'spot': 25000,
            'strike': 25000,
            'days': 30,
            'iv': 0.2,
            'rate': 0.07,
            'type': 'CE',
            'side': 'BUY',
            'quantity': 1,
            'contract_multiplier': 25,
            'mark_premium': model_mark if mark is None else mark,
        }

    def test_base_scenario_revalues_against_user_mark(self):
        response = self.client.post('/api/options/portfolio/stress/', {
            'positions': [self._position()],
            'spot_shocks': [0],
            'iv_shocks': [0],
            'time_decay_days': [0],
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['scenario_count'], 1)
        self.assertAlmostEqual(response.data['scenarios'][0]['portfolio_pnl'], 0, places=2)

    def test_stress_grid_reports_best_and_worst_tested_scenario(self):
        response = self.client.post('/api/options/portfolio/stress/', {
            'positions': [self._position()],
            'spot_shocks': [-0.05, 0.05],
            'iv_shocks': [-0.05, 0.05],
            'time_decay_days': [0, 5],
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['scenario_count'], 8)
        self.assertLessEqual(
            response.data['worst_tested_scenario']['portfolio_pnl'],
            response.data['best_tested_scenario']['portfolio_pnl'],
        )

    def test_stress_requires_current_mark_premium(self):
        position = self._position()
        position.pop('mark_premium')
        response = self.client.post('/api/options/portfolio/stress/', {
            'positions': [position],
        }, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('current mark premium', response.data['detail'])

    def test_stress_endpoint_requires_authentication(self):
        self.client.force_authenticate(user=None)
        response = self.client.post('/api/options/portfolio/stress/', {
            'positions': [self._position()],
        }, format='json')
        self.assertEqual(response.status_code, 401)


from .models import UserRiskProfile, OptionTrade
from rest_framework.test import APIClient
from django.utils import timezone as django_timezone


class UserRiskPolicyTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='risk-policy-owner',
            password='test-password-123',
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def _calculate(self, **overrides):
        payload = {
            'capital': 100000,
            'risk_percent': 5,
            'entry': 100,
            'stop_loss': 75,
            'lot_size': 25,
            'side': 'BUY',
        }
        payload.update(overrides)
        return self.client.post('/api/options/risk/calculate/', payload, format='json')

    def _closed_loss(self, amount=50):
        now = django_timezone.now()
        OptionTrade.objects.create(
            user=self.user,
            expiry=(now.date() + timedelta(days=5)).isoformat(),
            strike=25000,
            option_type='CE',
            side='BUY',
            quantity=1,
            entry_premium=100,
            exit_premium=100 - amount,
            charges=0,
            exit_at=now,
        )

    def test_get_risk_settings_creates_user_scoped_defaults(self):
        response = self.client.get('/api/options/risk/settings/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['settings']['risk_percent'], 1.0)
        self.assertFalse(response.data['settings']['kill_switch_enabled'])
        self.assertEqual(UserRiskProfile.objects.filter(user=self.user).count(), 1)

    def test_patch_risk_policy_saves_loss_trade_and_cooldown_limits(self):
        response = self.client.patch('/api/options/risk/settings/', {
            'risk_percent': 1.5,
            'default_lot_size': 50,
            'max_daily_loss': 1000,
            'max_weekly_loss': 5000,
            'max_trades_per_day': 3,
            'cooldown_minutes': 10,
            'kill_switch_enabled': True,
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['settings']['risk_percent'], 1.5)
        self.assertEqual(response.data['settings']['default_lot_size'], 50)
        self.assertEqual(response.data['settings']['max_trades_per_day'], 3)
        self.assertTrue(response.data['settings']['kill_switch_enabled'])

    def test_kill_switch_blocks_new_sized_risk(self):
        UserRiskProfile.objects.create(user=self.user, kill_switch_enabled=True)
        response = self._calculate()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'BLOCKED')
        self.assertEqual(response.data['quantity_units'], 0)
        self.assertTrue(any('kill switch' in reason.lower() for reason in response.data['warnings']))

    def test_requested_risk_is_capped_at_saved_per_trade_policy(self):
        UserRiskProfile.objects.create(user=self.user, risk_percent=1)
        response = self._calculate(risk_percent=5)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['requested_risk_percent'], 5)
        self.assertEqual(response.data['effective_risk_percent'], 1)
        self.assertEqual(response.data['quantity_units'], 25)

    def test_daily_loss_limit_blocks_after_manual_journal_loss(self):
        self._closed_loss(50)
        UserRiskProfile.objects.create(user=self.user, max_daily_loss=40)
        response = self._calculate()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['guard_context']['daily_realized_pnl'], -50)
        self.assertEqual(response.data['quantity_units'], 0)
        self.assertEqual(response.data['status'], 'BLOCKED')

    def test_trade_count_limit_blocks_after_daily_entry(self):
        now = django_timezone.now()
        OptionTrade.objects.create(
            user=self.user,
            expiry=(now.date() + timedelta(days=5)).isoformat(),
            strike=25000,
            option_type='PE',
            side='BUY',
            quantity=1,
            entry_premium=100,
        )
        UserRiskProfile.objects.create(user=self.user, max_trades_per_day=1)
        response = self._calculate()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['guard_context']['journal_entries_today'], 1)
        self.assertEqual(response.data['quantity_units'], 0)

    def test_cooldown_blocks_new_sized_risk_after_journal_entry(self):
        now = django_timezone.now()
        OptionTrade.objects.create(
            user=self.user,
            expiry=(now.date() + timedelta(days=5)).isoformat(),
            strike=25000,
            option_type='PE',
            side='BUY',
            quantity=1,
            entry_premium=100,
        )
        UserRiskProfile.objects.create(user=self.user, cooldown_minutes=60)
        response = self._calculate()
        self.assertEqual(response.status_code, 200)
        self.assertGreater(response.data['guard_context']['cooldown_remaining_seconds'], 0)
        self.assertEqual(response.data['quantity_units'], 0)

    def test_risk_endpoints_require_authentication(self):
        self.client.force_authenticate(user=None)
        self.assertEqual(self.client.get('/api/options/risk/settings/').status_code, 401)
        self.assertEqual(self.client.post('/api/options/risk/calculate/', {}).status_code, 401)

    def test_invalid_policy_values_are_rejected(self):
        response = self.client.patch('/api/options/risk/settings/', {
            'risk_percent': 101,
            'max_daily_loss': -1,
        }, format='json')
        self.assertEqual(response.status_code, 400)


class SMCEventAlertTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='smc-alert-owner',
            password='test-password-123',
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def _create_alert(self, **overrides):
        payload = {
            'alert_type': 'SMC_EVENT',
            'provider': 'yahoo',
            'symbol': 'SBIN',
            'smc_event': 'BOS',
            'smc_bias': 'BULLISH',
            'interval': '15min',
            'email_on_trigger': False,
        }
        payload.update(overrides)
        return self.client.post('/api/options/alerts/', payload, format='json')

    def test_create_smc_alert_without_numeric_threshold(self):
        response = self._create_alert()
        self.assertEqual(response.status_code, 201)
        alert = SmartAlert.objects.get(user=self.user)
        self.assertEqual(alert.smc_event, 'BOS')
        self.assertEqual(alert.smc_bias, 'BULLISH')
        self.assertEqual(alert.interval, '15min')
        self.assertEqual(alert.threshold, 0)

    def test_smc_alert_triggers_on_new_matching_timestamped_event(self):
        created = self._create_alert()
        self.assertEqual(created.status_code, 201)
        fresh_time = (django_timezone.now() + timedelta(minutes=1)).isoformat()
        analysis = {
            'structure_breaks': [{
                'type': 'BOS',
                'side': 'bullish',
                'time': fresh_time,
                'level': 25010,
                'index': 99,
            }],
            'fair_value_gaps': [],
            'liquidity_sweeps': [],
            'order_blocks': [],
        }
        with patch('ai_options.views.get_provider', return_value=Mock()), patch(
            'smc.services.analyze_symbol',
            return_value=analysis,
        ) as analyze:
            response = self.client.post('/api/options/alerts/check/', {}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data['results'][0]['triggered'])
        self.assertEqual(response.data['results'][0]['smc_event'], 'BOS')
        self.assertEqual(analyze.call_args.args[0], 'SBIN')
        event = SmartAlertEvent.objects.get(user=self.user)
        self.assertEqual(event.payload['smc_event'], 'BOS')
        self.assertEqual(event.payload['event']['level'], 25010)

    def test_smc_alert_does_not_fire_on_historical_event_older_than_alert(self):
        created = self._create_alert()
        self.assertEqual(created.status_code, 201)
        old_time = (django_timezone.now() - timedelta(minutes=5)).isoformat()
        analysis = {
            'structure_breaks': [{
                'type': 'BOS',
                'side': 'bullish',
                'time': old_time,
                'level': 25010,
                'index': 1,
            }],
            'fair_value_gaps': [],
            'liquidity_sweeps': [],
            'order_blocks': [],
        }
        with patch('ai_options.views.get_provider', return_value=Mock()), patch(
            'smc.services.analyze_symbol',
            return_value=analysis,
        ):
            response = self.client.post('/api/options/alerts/check/', {}, format='json')
        self.assertFalse(response.data['results'][0]['triggered'])
        self.assertEqual(response.data['results'][0]['status'], 'NO_NEW_EVENT')
        self.assertEqual(SmartAlertEvent.objects.filter(user=self.user).count(), 0)

    def test_smc_alert_applies_direction_filter(self):
        created = self._create_alert(smc_bias='BEARISH')
        self.assertEqual(created.status_code, 201)
        fresh_time = (django_timezone.now() + timedelta(minutes=1)).isoformat()
        analysis = {
            'structure_breaks': [{
                'type': 'BOS', 'side': 'bullish', 'time': fresh_time, 'level': 25010,
            }],
            'fair_value_gaps': [], 'liquidity_sweeps': [], 'order_blocks': [],
        }
        with patch('ai_options.views.get_provider', return_value=Mock()), patch(
            'smc.services.analyze_symbol',
            return_value=analysis,
        ):
            response = self.client.post('/api/options/alerts/check/', {}, format='json')
        self.assertFalse(response.data['results'][0]['triggered'])
        self.assertEqual(SmartAlertEvent.objects.filter(user=self.user).count(), 0)

    def test_smc_alert_rejects_invalid_event_or_interval(self):
        self.assertEqual(self._create_alert(smc_event='UNKNOWN').status_code, 400)
        self.assertEqual(self._create_alert(interval='2min').status_code, 400)



from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch
from .models import PaperSignal
from .paper import evaluate_paper_signal


class PaperSignalTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='paper-owner', password='test-password-123')
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.expiry = (date.today() + timedelta(days=14)).isoformat()
        self.recommendation = {
            'signal': 'CE',
            'status': 'RECOMMENDATION_ONLY',
            'reason': 'Test recommendation',
            'option': {
                'type': 'CE',
                'strike': 25100,
                'expiry': self.expiry,
                'instrument_key': 'NSE_FO|TEST_CONTRACT',
            },
            'entry': 100,
            'stop_loss': 75,
            'targets': [125, 150, 175],
            'execution': 'DISABLED_RECOMMENDATION_ONLY',
        }
        self.chain = {
            'source': 'upstox',
            'underlying': 'NIFTY',
            'expiry': self.expiry,
            'spot': 25000,
            'chain': [],
        }

    def test_authenticated_user_can_save_real_recommendation_as_paper_signal(self):
        class Provider:
            name = 'upstox'
            def candles(self, symbol, interval, outputsize):
                return [{'time': '2026-12-15T09:15:00+05:30', 'close': 25000}]

        with patch('ai_options.views.get_provider', return_value=Provider()), \
             patch('ai_options.views.get_option_chain', return_value=self.chain), \
             patch('ai_options.views.enrich_option_chain_quotes', side_effect=lambda value: value), \
             patch('ai_options.views.archive_option_chain'), \
             patch('ai_options.views.build_recommendation', return_value=self.recommendation):
            response = self.client.post('/api/options/paper-signals/', {
                'provider': 'upstox', 'interval': '15min', 'horizon_bars': 4,
            }, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.data['recorded'])
        signal = PaperSignal.objects.get(user=self.user)
        self.assertEqual(signal.signal, 'CE')
        self.assertEqual(signal.reference_spot, Decimal('25000'))
        self.assertEqual(signal.outcome, 'PENDING')
        self.assertEqual(signal.horizon_bars, 4)
        self.assertEqual(signal.premium_horizon_observations, 4)
        self.assertEqual(signal.premium_status, 'PENDING')
        self.assertEqual(response.data['result']['outcome_basis'], 'UNDERLYING_DIRECTION_ONLY')

    def test_abstention_is_not_saved_as_a_trade_signal(self):
        with patch('ai_options.views.get_provider') as provider, \
             patch('ai_options.views.get_option_chain', return_value=self.chain), \
             patch('ai_options.views.enrich_option_chain_quotes', side_effect=lambda value: value), \
             patch('ai_options.views.archive_option_chain'), \
             patch('ai_options.views.build_recommendation', return_value={
                 'signal': 'NO TRADE', 'reason': 'Low conviction', 'option': None,
             }):
            provider.return_value.candles.return_value = [
                {'time': '2026-12-15T09:15:00+05:30', 'close': 25000}
            ]
            response = self.client.post('/api/options/paper-signals/', {}, format='json')
        self.assertEqual(response.status_code, 409)
        self.assertEqual(PaperSignal.objects.filter(user=self.user).count(), 0)

    def test_outcome_uses_only_new_underlying_candles_and_correct_direction(self):
        signal = PaperSignal.objects.create(
            user=self.user,
            provider='upstox',
            interval='15min',
            signal='CE',
            reference_spot='25000',
            horizon_bars=2,
            baseline_candle_time='2026-12-15T09:15:00+05:30',
            last_candle_time='2026-12-15T09:15:00+05:30',
        )

        class Provider:
            def candles(self, symbol, interval, outputsize):
                return [
                    {'time': '2026-12-15T09:15:00+05:30', 'close': 24990},
                    {'time': '2026-12-15T09:30:00+05:30', 'close': 25100},
                    {'time': '2026-12-15T09:45:00+05:30', 'close': 25125},
                    {'time': '2026-12-15T10:00:00+05:30', 'close': 25110},
                ]

        with patch('ai_options.paper.get_provider', return_value=Provider()):
            result = evaluate_paper_signal(signal)
        signal.refresh_from_db()
        self.assertEqual(signal.observed_bars, 2)
        self.assertEqual(signal.outcome, 'CORRECT')
        self.assertEqual(signal.latest_spot, Decimal('25125'))
        self.assertEqual(signal.last_candle_time, '2026-12-15T09:45:00+05:30')
        self.assertEqual(result['outcome_basis'], 'UNDERLYING_DIRECTION_ONLY')

    def test_no_new_candles_does_not_advance_paper_signal(self):
        signal = PaperSignal.objects.create(
            user=self.user, provider='upstox', signal='PE',
            reference_spot='25000', horizon_bars=3,
            baseline_candle_time='2026-12-15T09:15:00+05:30',
            last_candle_time='2026-12-15T09:15:00+05:30',
        )
        class Provider:
            def candles(self, symbol, interval, outputsize):
                return [{'time': '2026-12-15T09:15:00+05:30', 'close': 24990}]
        with patch('ai_options.paper.get_provider', return_value=Provider()):
            result = evaluate_paper_signal(signal)
        signal.refresh_from_db()
        self.assertFalse(result['updated'])
        self.assertEqual(signal.observed_bars, 0)
        self.assertEqual(signal.outcome, 'PENDING')

    def test_paper_signal_list_is_user_scoped(self):
        PaperSignal.objects.create(
            user=self.user, provider='upstox', signal='CE', reference_spot='25000',
        )
        other = get_user_model().objects.create_user(username='paper-other', password='test-password-123')
        client = APIClient()
        client.force_authenticate(user=other)
        response = client.get('/api/options/paper-signals/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['count'], 0)


class StrategyComparisonTests(SimpleTestCase):
    def test_comparison_returns_scenarios_and_exact_risk_profiles(self):
        response = APIClient().post('/api/options/strategy/compare/', {
            'expiry_spots': [24000, 24500, 25000, 25500, 26000],
            'strategies': [
                {
                    'name': 'Long Call',
                    'legs': [{'type': 'CE', 'side': 'BUY', 'strike': 25000, 'premium': 100, 'quantity': 1}],
                },
                {
                    'name': 'Short Call',
                    'legs': [{'type': 'CE', 'side': 'SELL', 'strike': 25000, 'premium': 100, 'quantity': 1}],
                },
            ],
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data['strategies']), 2)
        self.assertEqual(len(response.data['strategies'][0]['gross_scenarios']), 5)
        self.assertFalse(response.data['strategies'][0]['risk_profile']['max_loss_unlimited'])
        self.assertTrue(response.data['strategies'][1]['risk_profile']['max_loss_unlimited'])
        self.assertTrue(response.data['strategies'][1]['same_expiry_only'])

    def test_comparison_applies_only_user_supplied_charge_schedule(self):
        response = APIClient().post('/api/options/strategy/compare/', {
            'expiry_spots': [24000, 25000, 26000],
            'schedule': {
                'brokerage_per_order': 20,
                'exchange_transaction_percent': 0,
                'stt_percent': 0,
                'gst_percent': 0,
                'sebi_per_crore': 0,
                'stamp_duty_percent': 0,
            },
            'strategies': [
                {'name': 'A', 'legs': [{'type': 'CE', 'side': 'BUY', 'strike': 25000, 'premium': 100, 'quantity': 1}]},
                {'name': 'B', 'legs': [{'type': 'PE', 'side': 'BUY', 'strike': 25000, 'premium': 100, 'quantity': 1}]},
            ],
        }, format='json')
        self.assertEqual(response.status_code, 200)
        item = response.data['strategies'][0]
        self.assertEqual(item['charges']['total_estimated_charges'], 20)
        self.assertEqual(item['net_scenarios'][0]['pnl'], item['gross_scenarios'][0]['pnl'] - 20)

    def test_comparison_rejects_single_strategy_and_invalid_option_type(self):
        client = APIClient()
        one = client.post('/api/options/strategy/compare/', {
            'expiry_spots': [24000, 25000, 26000],
            'strategies': [{'name': 'Only one', 'legs': [{'type': 'CE', 'side': 'BUY', 'strike': 25000, 'premium': 100, 'quantity': 1}]}],
        }, format='json')
        self.assertEqual(one.status_code, 400)
        invalid = client.post('/api/options/strategy/compare/', {
            'expiry_spots': [24000, 25000, 26000],
            'strategies': [
                {'name': 'A', 'legs': [{'type': 'EQ', 'side': 'BUY', 'strike': 25000, 'premium': 0, 'quantity': 1}]},
                {'name': 'B', 'legs': [{'type': 'CE', 'side': 'BUY', 'strike': 25000, 'premium': 100, 'quantity': 1}]},
            ],
        }, format='json')
        self.assertEqual(invalid.status_code, 400)

    def test_preset_api_includes_defined_single_expiry_structures(self):
        response = APIClient().get('/api/options/strategy/presets/')
        self.assertEqual(response.status_code, 200)
        ids = {item['id'] for item in response.data['presets']}
        self.assertTrue({'short_straddle', 'short_strangle', 'put_butterfly', 'iron_butterfly'}.issubset(ids))


from datetime import date as correlation_date, timedelta as correlation_timedelta
from market.services import MarketDataError
from .portfolio import build_correlation_matrix, daily_returns


class PortfolioCorrelationCalculationTests(SimpleTestCase):
    def test_daily_returns_use_provider_timestamp_and_close_values(self):
        candles = [
            {'time': '2026-01-01T00:00:00+05:30', 'close': 100},
            {'time': '2026-01-02T00:00:00+05:30', 'close': 110},
            {'time': '2026-01-03T00:00:00+05:30', 'close': 99},
        ]
        result = daily_returns(candles)
        self.assertEqual(len(result), 2)
        self.assertAlmostEqual(result['2026-01-02'], 0.10)
        self.assertAlmostEqual(result['2026-01-03'], -0.10)

    def test_matrix_uses_pairwise_aligned_dates_and_reports_observations(self):
        left = {f'2026-01-{day:02d}': value / 1000 for day, value in enumerate(
            [1, -2, 3, -1, 2, -3, 1, 4, -2, 3, -1, 2, -4, 1, 3, -2, 4, -1, 2, -3, 1, 2, -1, 3], start=2
        )}
        right = {key: -value for key, value in left.items()}
        right.pop('2026-01-05')
        result = build_correlation_matrix({'AAA': left, 'BBB': right}, min_observations=20)
        self.assertEqual(result['symbols'], ['AAA', 'BBB'])
        self.assertEqual(result['observation_counts'][0][1], 23)
        self.assertAlmostEqual(result['matrix'][0][1], -1.0, places=4)

    def test_matrix_marks_insufficient_history_and_constant_returns_unavailable(self):
        series = {'AAA': {'2026-01-01': 0.01, '2026-01-02': 0.01}}
        result = build_correlation_matrix({'AAA': series, 'BBB': series}, min_observations=20)
        self.assertIsNone(result['matrix'][0][1])
        self.assertEqual(result['pairs'][0]['status'], 'INSUFFICIENT_OVERLAP')


class PortfolioCorrelationAPITests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='correlation-user', password='safe-password-123')
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    @staticmethod
    def _candles(symbol):
        rows = []
        close_a = 100.0
        close_b = 200.0
        changes = [0.012, -0.008, 0.015, -0.011, 0.006, -0.014, 0.009, 0.018, -0.007, 0.011,
                   -0.013, 0.005, 0.014, -0.009, 0.007, -0.016, 0.01, 0.013, -0.006, 0.008,
                   -0.012, 0.016, -0.005, 0.01, -0.009, 0.014, -0.007, 0.012, -0.004, 0.009]
        for index, change in enumerate(changes):
            if symbol == 'AAA':
                close_a *= 1 + change
                close = close_a
            else:
                close_b *= 1 - change
                close = close_b
            stamp = correlation_date(2026, 1, 1) + correlation_timedelta(days=index)
            rows.append({
                'time': stamp.isoformat(),
                'open': close,
                'high': close * 1.01,
                'low': close * 0.99,
                'close': close,
                'volume': 1000,
            })
        return rows

    def test_authenticated_api_returns_real_provider_correlation_matrix(self):
        class Provider:
            name = 'upstox'
            def candles(self, symbol, interval='1day', outputsize=120):
                return PortfolioCorrelationAPITests._candles(symbol)

        with patch('ai_options.views.get_provider', return_value=Provider()):
            response = self.client.post('/api/options/portfolio/correlation/', {
                'provider': 'upstox',
                'symbols': ['AAA', 'BBB'],
                'outputsize': 60,
            }, format='json')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'AVAILABLE')
        self.assertEqual(response.data['provider'], 'upstox')
        self.assertEqual(response.data['observation_counts'][0][1], 29)
        self.assertLess(response.data['matrix'][0][1], -0.99)
        self.assertIn('Only provider-returned daily closes', response.data['scope_note'])

    def test_missing_symbol_is_reported_without_synthetic_fill(self):
        class Provider:
            name = 'upstox'
            def candles(self, symbol, interval='1day', outputsize=120):
                if symbol == 'MISSING':
                    raise MarketDataError('No instrument key found.')
                return PortfolioCorrelationAPITests._candles(symbol)

        with patch('ai_options.views.get_provider', return_value=Provider()):
            response = self.client.post('/api/options/portfolio/correlation/', {
                'provider': 'upstox', 'symbols': ['AAA', 'MISSING'],
            }, format='json')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'PARTIAL')
        self.assertEqual(response.data['coverage'][1]['status'], 'UNAVAILABLE')
        self.assertIsNone(response.data['matrix'][0][1])
        self.assertEqual(response.data['observation_counts'][0][1], 0)

    def test_all_symbols_unavailable_returns_service_unavailable(self):
        class Provider:
            def candles(self, symbol, interval='1day', outputsize=120):
                raise MarketDataError('No provider candle data.')

        with patch('ai_options.views.get_provider', return_value=Provider()):
            response = self.client.post('/api/options/portfolio/correlation/', {
                'provider': 'upstox', 'symbols': ['AAA', 'BBB'],
            }, format='json')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.data['status'], 'DATA_UNAVAILABLE')

    def test_correlation_requires_authentication_and_valid_symbol_count(self):
        self.client.force_authenticate(user=None)
        response = self.client.post('/api/options/portfolio/correlation/', {
            'symbols': ['AAA', 'BBB'],
        }, format='json')
        self.assertEqual(response.status_code, 401)

        self.client.force_authenticate(user=self.user)
        invalid = self.client.post('/api/options/portfolio/correlation/', {
            'symbols': ['AAA'],
        }, format='json')
        self.assertEqual(invalid.status_code, 400)


from .signals import build_recommendation, _contract_quality


class OptionRecommendationLiquidityGateTests(SimpleTestCase):
    @staticmethod
    def _model():
        return {
            'available': True,
            'bullish_score': 0.82,
            'bearish_score': 0.12,
            'neutral_score': 0.06,
            'model_version': 'test',
        }

    @staticmethod
    def _leg(**overrides):
        item = {
            'instrument_key': 'NSE_FO|NIFTY_TEST_CE',
            'ltp': 100.0,
            'bid': 99.0,
            'ask': 101.0,
            'bid_qty': 50,
            'ask_qty': 60,
            'volume': 1200,
            'oi': 15000,
            'iv': 18.5,
            'delta': 0.54,
            'gamma': 0.0012,
            'theta': -3.8,
            'vega': 8.4,
            'quote_timestamp': datetime.now(timezone.utc).isoformat(),
        }
        item.update(overrides)
        return item

    @staticmethod
    def _chain(leg):
        return {
            'underlying': 'NIFTY',
            'spot': 25000,
            'atm_strike': 25000,
            'expiry': '2027-01-07',
            'source': 'upstox',
            'retrieved_at': '2026-12-15T10:00:00+00:00',
            'chain': [{'strike': 25000, 'call': leg, 'put': {}}],
        }

    def _recommend(self, chain):
        with patch('ai_options.signals.predict', return_value=self._model()), \
             patch('ai_options.signals.option_analytics', return_value={'pcr': 1.1, 'max_pain': 25000}), \
             patch('ai_options.signals.shap_explanation', return_value=[]):
            return build_recommendation([], chain, 'upstox', '15min')

    def test_eligible_contract_requires_fresh_exchange_quote_and_complete_greeks(self):
        result = self._recommend(self._chain(self._leg()))
        self.assertEqual(result['signal'], 'CE')
        self.assertEqual(result['status'], 'RECOMMENDATION_ONLY')
        self.assertEqual(result['entry'], 101.0)
        self.assertAlmostEqual(result['option']['spread_percent'], 2.0, places=3)
        self.assertEqual(result['option']['bid_qty'], 50)
        self.assertEqual(result['option']['ask_qty'], 60)
        self.assertEqual(result['option']['quote_timestamp_status'], 'FRESH')
        self.assertLessEqual(result['option']['quote_age_seconds'], 60)
        self.assertEqual(result['option']['iv'], 18.5)
        self.assertEqual(result['option']['delta'], 0.54)
        self.assertEqual(result['option']['gamma'], 0.0012)
        self.assertEqual(result['option']['theta'], -3.8)
        self.assertEqual(result['option']['vega'], 8.4)
        self.assertEqual(len(result['targets']), 3)
        self.assertEqual(result['execution'], 'DISABLED_RECOMMENDATION_ONLY')

    def test_missing_two_sided_quote_forces_no_trade(self):
        result = self._recommend(self._chain(self._leg(bid=None, ask=None)))
        self.assertEqual(result['signal'], 'NO TRADE')
        self.assertEqual(result['status'], 'INSUFFICIENT_LIQUIDITY')
        self.assertIn('Timestamped two-sided bid and ask prices are not both available.', result['liquidity']['rejection_reasons'])

    def test_excessive_spread_forces_no_trade(self):
        result = self._recommend(self._chain(self._leg(bid=90, ask=110)))
        self.assertEqual(result['status'], 'INSUFFICIENT_LIQUIDITY')
        self.assertTrue(any('exceeds the configured' in reason for reason in result['liquidity']['rejection_reasons']))

    def test_low_volume_or_open_interest_forces_no_trade(self):
        low_volume = self._recommend(self._chain(self._leg(volume=10)))
        self.assertEqual(low_volume['signal'], 'NO TRADE')
        self.assertTrue(any('Traded volume' in reason for reason in low_volume['liquidity']['rejection_reasons']))

        low_oi = self._recommend(self._chain(self._leg(oi=100)))
        self.assertEqual(low_oi['signal'], 'NO TRADE')
        self.assertTrue(any('Open interest' in reason for reason in low_oi['liquidity']['rejection_reasons']))

    def test_recommendation_selects_nearest_liquid_contract_not_nearest_illiquid_contract(self):
        illiquid = self._leg(instrument_key='NSE_FO|ILLIQUID', bid=90, ask=110)
        liquid = self._leg(instrument_key='NSE_FO|LIQUID')
        chain = self._chain(illiquid)
        chain['chain'].append({'strike': 25100, 'call': liquid, 'put': {}})
        result = self._recommend(chain)
        self.assertEqual(result['signal'], 'CE')
        self.assertEqual(result['option']['instrument_key'], 'NSE_FO|LIQUID')
        self.assertEqual(result['liquidity']['rejected_contracts'], 1)
        self.assertEqual(result['liquidity']['eligible_contracts'], 1)

    def test_stale_exchange_snapshot_forces_no_trade(self):
        stale = self._leg(quote_timestamp=(datetime.now(timezone.utc) - timedelta(seconds=180)).isoformat())
        result = self._recommend(self._chain(stale))
        self.assertEqual(result['signal'], 'NO TRADE')
        self.assertEqual(result['status'], 'INSUFFICIENT_LIQUIDITY')
        self.assertIn('Quote snapshot is', result['liquidity']['rejection_reasons'][0])
        self.assertTrue(any('configured maximum' in reason for reason in result['liquidity']['rejection_reasons']))

    def test_missing_exchange_quote_timestamp_forces_no_trade(self):
        result = self._recommend(self._chain(self._leg(quote_timestamp=None)))
        self.assertEqual(result['signal'], 'NO TRADE')
        self.assertTrue(any('timestamped exchange quote snapshot is unavailable' in reason for reason in result['liquidity']['rejection_reasons']))

    def test_incomplete_or_invalid_greeks_force_no_trade(self):
        for overrides, expected in (
            ({'iv': None}, 'Implied volatility'),
            ({'delta': None}, 'Delta'),
            ({'gamma': None}, 'Gamma'),
            ({'theta': None}, 'Theta'),
            ({'vega': None}, 'Vega'),
            ({'delta': 1.4}, 'Delta'),
        ):
            with self.subTest(overrides=overrides):
                result = self._recommend(self._chain(self._leg(**overrides)))
                self.assertEqual(result['signal'], 'NO TRADE')
                self.assertTrue(any(expected in reason for reason in result['liquidity']['rejection_reasons']))

    def test_contract_quality_rejects_crossed_quote_and_missing_depth(self):
        crossed = _contract_quality(self._leg(bid=102, ask=101))
        self.assertFalse(crossed['eligible'])
        self.assertIn('The option quote is crossed (ask below bid).', crossed['rejection_reasons'])
        no_depth = _contract_quality(self._leg(bid_qty=None))
        self.assertFalse(no_depth['eligible'])
        self.assertTrue(any('Bid depth' in reason for reason in no_depth['rejection_reasons']))


from .premium_ml import FEATURES as PREMIUM_FEATURES, format_premium_shap_values


class PremiumModelExplainabilityTests(SimpleTestCase):
    def test_shap_attributions_are_ranked_by_absolute_contribution(self):
        contributions = [0.01 * (index + 1) for index in range(len(PREMIUM_FEATURES))]
        contributions[3] = -0.9
        result = format_premium_shap_values([contributions], 0.025)
        self.assertTrue(result['available'])
        self.assertEqual(result['method'], 'SHAP_TREE_EXPLAINER')
        self.assertEqual(result['base_value'], 0.025)
        self.assertEqual(len(result['feature_attributions']), 6)
        self.assertEqual(result['feature_attributions'][0]['feature'], PREMIUM_FEATURES[3])
        self.assertEqual(result['feature_attributions'][0]['contribution'], -0.9)
        self.assertIn('not causal', result['interpretation'])

    def test_shap_formatter_rejects_wrong_feature_count_and_non_finite_values(self):
        with self.assertRaises(ValueError):
            format_premium_shap_values([[0.1, 0.2]], 0.0)
        invalid = [0.0] * len(PREMIUM_FEATURES)
        invalid[2] = float('nan')
        with self.assertRaises(ValueError):
            format_premium_shap_values([invalid], 0.0)

    def test_shap_formatter_handles_single_output_three_dimensional_shape(self):
        contributions = [0.001 * (index + 1) for index in range(len(PREMIUM_FEATURES))]
        result = format_premium_shap_values([[[value] for value in contributions]], [0.01])
        self.assertTrue(result['available'])
        self.assertEqual(result['base_value'], 0.01)
        self.assertEqual(result['feature_attributions'][0]['feature'], PREMIUM_FEATURES[-1])


from .portfolio import weighted_portfolio_metrics


class WeightedPortfolioMetricTests(SimpleTestCase):
    @staticmethod
    def _series():
        changes = [0.012, -0.008, 0.015, -0.011, 0.006, -0.014, 0.009, 0.018, -0.007, 0.011,
                   -0.013, 0.005, 0.014, -0.009, 0.007, -0.016, 0.01, 0.013, -0.006, 0.008,
                   -0.012, 0.016, -0.005, 0.01, -0.009, 0.014, -0.007, 0.012, -0.004, 0.009]
        import datetime as dt
        left = {}
        right = {}
        for index, value in enumerate(changes):
            day = (dt.date(2026, 1, 1) + dt.timedelta(days=index)).isoformat()
            left[day] = value
            right[day] = -value
        return {'AAA': left, 'BBB': right}

    def test_weighted_metrics_report_volatility_concentration_and_variance_contributions(self):
        result = weighted_portfolio_metrics(self._series(), {'AAA': 60, 'BBB': 40})
        self.assertEqual(result['status'], 'AVAILABLE')
        self.assertEqual(result['observations'], 30)
        self.assertAlmostEqual(result['concentration_hhi'], 0.52, places=4)
        self.assertAlmostEqual(result['effective_number_of_positions'], 1 / 0.52, places=3)
        self.assertGreater(result['annualized_volatility_percent'], 0)
        self.assertEqual(sum(item['gross_normalized_weight_percent'] for item in result['risk_contributions']), 100)
        self.assertAlmostEqual(sum(item['variance_contribution_percent'] for item in result['risk_contributions']), 100, places=3)

    def test_weighted_metrics_do_not_fill_missing_dates(self):
        series = self._series()
        series['BBB'].pop('2026-01-05')
        series['BBB'].pop('2026-01-06')
        result = weighted_portfolio_metrics(series, {'AAA': 50, 'BBB': 50})
        self.assertEqual(result['status'], 'AVAILABLE')
        self.assertEqual(result['observations'], 28)

    def test_weighted_metrics_return_insufficient_when_complete_case_history_is_too_short(self):
        series = {'AAA': {'2026-01-01': 0.01}, 'BBB': {'2026-01-02': 0.02}}
        result = weighted_portfolio_metrics(series, {'AAA': 50, 'BBB': 50})
        self.assertEqual(result['status'], 'INSUFFICIENT_OVERLAP')
        self.assertEqual(result['observations'], 0)
        self.assertNotIn('annualized_volatility_percent', result)

    def test_historical_var_reports_empirical_var_and_expected_shortfall(self):
        returns = [0.01] * 95 + [-0.02, -0.03, -0.04, -0.05, -0.06]
        from .portfolio import historical_var_metrics
        result = historical_var_metrics(returns)
        self.assertEqual(result['method'], 'EMPIRICAL_HISTORICAL')
        self.assertEqual(result['confidence_levels']['95']['status'], 'AVAILABLE')
        self.assertGreater(result['confidence_levels']['95']['expected_shortfall_loss_percent'], 0)
        self.assertGreaterEqual(
            result['confidence_levels']['95']['expected_shortfall_loss_percent'],
            result['confidence_levels']['95']['var_loss_percent'],
        )
        self.assertEqual(result['confidence_levels']['99']['status'], 'AVAILABLE')

    def test_historical_var_abstains_below_minimum_history(self):
        from .portfolio import historical_var_metrics
        result = historical_var_metrics([0.01, -0.02] * 20)
        self.assertEqual(result['confidence_levels']['95']['status'], 'INSUFFICIENT_HISTORY')
        self.assertEqual(result['confidence_levels']['99']['status'], 'INSUFFICIENT_HISTORY')
        self.assertIsNone(result['confidence_levels']['95']['var_loss_percent'])

    def test_weighted_metrics_include_historical_var_for_complete_aligned_returns(self):
        result = weighted_portfolio_metrics(self._series(), {'AAA': 60, 'BBB': 40})
        self.assertIn('historical_var', result)
        self.assertEqual(result['historical_var']['observations'], 30)
        self.assertEqual(result['historical_var']['confidence_levels']['95']['status'], 'INSUFFICIENT_HISTORY')

    def test_weighted_metrics_validate_weights(self):
        series = self._series()
        with self.assertRaises(ValueError):
            weighted_portfolio_metrics(series, {'AAA': 50})
        with self.assertRaises(ValueError):
            weighted_portfolio_metrics(series, {'AAA': 0, 'BBB': 0})
        with self.assertRaises(ValueError):
            weighted_portfolio_metrics(series, {'AAA': float('nan'), 'BBB': 100})


class WeightedPortfolioCorrelationAPITests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='weighted-correlation-user', password='safe-password-123')
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_correlation_endpoint_returns_weighted_risk_metrics_when_weights_supplied(self):
        class Provider:
            name = 'upstox'
            def candles(self, symbol, interval='1day', outputsize=120):
                return PortfolioCorrelationAPITests._candles(symbol)

        with patch('ai_options.views.get_provider', return_value=Provider()):
            response = self.client.post('/api/options/portfolio/correlation/', {
                'provider': 'upstox',
                'symbols': ['AAA', 'BBB'],
                'weights': {'AAA': 60, 'BBB': 40},
                'outputsize': 60,
            }, format='json')

        self.assertEqual(response.status_code, 200)
        risk = response.data['weighted_portfolio']
        self.assertEqual(risk['status'], 'AVAILABLE')
        self.assertEqual(risk['observations'], 29)
        self.assertGreater(risk['annualized_volatility_percent'], 0)
        self.assertAlmostEqual(risk['concentration_hhi'], 0.52, places=4)
        self.assertEqual(len(risk['risk_contributions']), 2)
        self.assertEqual(risk['historical_var']['method'], 'EMPIRICAL_HISTORICAL')
        self.assertEqual(risk['historical_var']['confidence_levels']['95']['status'], 'INSUFFICIENT_HISTORY')

    def test_weighted_risk_is_unavailable_when_one_symbol_has_no_real_returns(self):
        class Provider:
            name = 'upstox'
            def candles(self, symbol, interval='1day', outputsize=120):
                if symbol == 'MISSING':
                    raise MarketDataError('No candle data.')
                return PortfolioCorrelationAPITests._candles('AAA')

        with patch('ai_options.views.get_provider', return_value=Provider()):
            response = self.client.post('/api/options/portfolio/correlation/', {
                'provider': 'upstox',
                'symbols': ['AAA', 'MISSING'],
                'weights': {'AAA': 70, 'MISSING': 30},
            }, format='json')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['weighted_portfolio']['status'], 'INSUFFICIENT_OVERLAP')
        self.assertEqual(response.data['weighted_portfolio']['observations'], 0)

    def test_invalid_weight_symbol_map_is_rejected(self):
        class Provider:
            name = 'upstox'
            def candles(self, symbol, interval='1day', outputsize=120):
                return PortfolioCorrelationAPITests._candles(symbol)

        with patch('ai_options.views.get_provider', return_value=Provider()):
            response = self.client.post('/api/options/portfolio/correlation/', {
                'provider': 'upstox',
                'symbols': ['AAA', 'BBB'],
                'weights': {'AAA': 100},
            }, format='json')

        self.assertEqual(response.status_code, 400)


from .data import enrich_option_chain_quotes


class TimestampedOptionQuoteEnrichmentTests(SimpleTestCase):
    class Provider:
        name = 'upstox'

        def __init__(self, quotes):
            self.quotes = quotes
            self.requested_keys = None

        def full_market_quotes(self, instrument_keys):
            self.requested_keys = list(instrument_keys)
            return self.quotes

    @staticmethod
    def _chain():
        return {
            'source': 'upstox',
            'underlying': 'NIFTY',
            'spot': 25000,
            'expiry': '2027-01-07',
            'chain': [{
                'strike': 25000,
                'call': {'instrument_key': 'NSE_FO|CALL1', 'ltp': 999, 'bid': 990, 'ask': 1000},
                'put': {'instrument_key': 'NSE_FO|PUT1', 'ltp': 888, 'bid': 880, 'ask': 890},
            }],
        }

    @staticmethod
    def _quote(instrument, price, bid, ask, timestamp=None):
        return {
            'instrument_token': instrument,
            'timestamp': (timestamp or datetime.now(timezone.utc)).isoformat(),
            'last_trade_time': str(int(datetime.now(timezone.utc).timestamp() * 1000)),
            'last_price': price,
            'volume': 5000,
            'oi': 20000,
            'depth': {
                'buy': [{'price': bid, 'quantity': 100}, {'price': bid - 0.05, 'quantity': 120}],
                'sell': [{'price': ask, 'quantity': 110}, {'price': ask + 0.05, 'quantity': 130}],
            },
        }

    @patch('ai_options.data.get_provider')
    def test_enrichment_replaces_chain_marks_with_timestamped_v3_depth_and_quote(self, get_provider_mock):
        provider = self.Provider({
            'NSE_FO:CALL1': self._quote('NSE_FO|CALL1', 101, 100.95, 101.05),
            'NSE_FO:PUT1': self._quote('NSE_FO|PUT1', 99, 98.95, 99.05),
        })
        get_provider_mock.return_value = provider
        result = enrich_option_chain_quotes(self._chain())

        call = result['chain'][0]['call']
        put = result['chain'][0]['put']
        self.assertEqual(provider.requested_keys, ['NSE_FO|CALL1', 'NSE_FO|PUT1'])
        self.assertEqual(call['ltp'], 101)
        self.assertEqual(call['bid'], 100.95)
        self.assertEqual(call['ask'], 101.05)
        self.assertEqual(call['bid_qty'], 100)
        self.assertEqual(call['ask_qty'], 110)
        self.assertEqual(call['volume'], 5000)
        self.assertEqual(call['oi'], 20000)
        self.assertIsNotNone(call['quote_timestamp'])
        self.assertEqual(call['quote_status'], 'FRESH')
        self.assertEqual(result['quote_enrichment']['quoted_contracts'], 2)
        self.assertEqual(result['quote_enrichment']['missing_contracts'], 0)

        # The enrichment must use the provider snapshot, never the old chain bid/ask.
        self.assertNotEqual(call['bid'], 990)
        self.assertNotEqual(put['ask'], 890)

    @patch('ai_options.data.get_provider')
    def test_missing_quote_contract_is_left_unverified_not_filled_from_chain(self, get_provider_mock):
        provider = self.Provider({
            'NSE_FO:CALL1': self._quote('NSE_FO|CALL1', 101, 100.95, 101.05),
        })
        get_provider_mock.return_value = provider
        result = enrich_option_chain_quotes(self._chain())
        put = result['chain'][0]['put']
        self.assertIsNone(put['quote_timestamp'])
        self.assertEqual(put['quote_status'], 'MISSING')
        self.assertEqual(result['quote_enrichment']['missing_contracts'], 1)

    @patch('ai_options.data.get_provider')
    def test_stale_full_market_snapshot_is_reported_as_stale(self, get_provider_mock):
        stale_time = datetime.now(timezone.utc) - timedelta(minutes=5)
        provider = self.Provider({
            'NSE_FO:CALL1': self._quote('NSE_FO|CALL1', 101, 100.95, 101.05, stale_time),
            'NSE_FO:PUT1': self._quote('NSE_FO|PUT1', 99, 98.95, 99.05, stale_time),
        })
        get_provider_mock.return_value = provider
        result = enrich_option_chain_quotes(self._chain(), max_age_seconds=60)
        self.assertEqual(result['quote_enrichment']['stale_or_unverifiable_contracts'], 2)
        self.assertEqual(result['chain'][0]['call']['quote_status'], 'STALE_OR_UNVERIFIABLE')
        self.assertGreater(result['chain'][0]['call']['quote_age_seconds'], 60)

    @patch('ai_options.data.get_provider')
    def test_non_upstox_provider_is_not_used_as_quote_timestamp_substitute(self, get_provider_mock):
        class Yahoo:
            name = 'yahoo'
        get_provider_mock.return_value = Yahoo()
        with self.assertRaises(MarketDataError):
            enrich_option_chain_quotes(self._chain())


from .paper import evaluate_paper_signal


from django.core.cache import cache


class PaperSignalPremiumTrackingTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(username='premium-paper-user', password='safe-password-123')
        self.signal = PaperSignal.objects.create(
            user=self.user,
            provider='upstox',
            interval='15min',
            signal='CE',
            reference_spot='25000',
            expiry='2027-01-07',
            strike='25000',
            instrument_key='NSE_FO|NIFTY_TEST_CE',
            entry_premium='100',
            horizon_bars=2,
            premium_horizon_observations=2,
            premium_status='PENDING',
            outcome='CORRECT',
        )
        self.signal.created_at = django_timezone.now() - timedelta(hours=1)
        self.signal.save(update_fields=['created_at'])

    def _chain(self, bid, timestamp, status='FRESH'):
        return {
            'source': 'upstox',
            'quote_max_age_seconds': 60,
            'chain': [{
                'strike': 25000,
                'call': {
                    'instrument_key': 'NSE_FO|NIFTY_TEST_CE',
                    'bid': bid,
                    'quote_timestamp': timestamp.isoformat(),
                    'quote_age_seconds': 1.0,
                    'quote_status': status,
                },
                'put': {},
            }],
        }

    def test_premium_tracker_counts_distinct_fresh_bid_snapshots_and_resolves(self):
        first_time = django_timezone.now()
        second_time = first_time + timedelta(seconds=2)
        chains = [
            self._chain(110, first_time),
            self._chain(105, second_time),
        ]
        with patch('ai_options.paper.get_option_chain', side_effect=chains),              patch('ai_options.paper.enrich_option_chain_quotes', side_effect=lambda value: value):
            first = evaluate_paper_signal(self.signal)
            self.signal.refresh_from_db()
            self.assertTrue(first['updated'])
            self.assertEqual(self.signal.premium_observations, 1)
            self.assertEqual(self.signal.premium_status, 'PENDING')
            self.assertEqual(self.signal.latest_option_bid, Decimal('110'))
            self.assertEqual(self.signal.premium_return_percent, Decimal('10.0000'))
            cache.clear()  # Force the second evaluation to read its distinct exchange quote snapshot.

            second = evaluate_paper_signal(self.signal)
            self.signal.refresh_from_db()

        self.assertTrue(second['updated'])
        self.assertEqual(self.signal.premium_observations, 2)
        self.assertEqual(self.signal.premium_status, 'POSITIVE')
        self.assertEqual(self.signal.latest_option_bid, Decimal('105'))
        self.assertEqual(self.signal.premium_return_percent, Decimal('5.0000'))
        self.assertEqual(self.signal.outcome, 'CORRECT')
        self.assertEqual(second['premium_basis'], 'CAPTURED_ENTRY_ASK_VS_LATER_FRESH_EXCHANGE_BID')

    def test_stale_option_quote_does_not_advance_premium_observations(self):
        stale_time = django_timezone.now()
        chain = self._chain(110, stale_time, status='STALE_OR_UNVERIFIABLE')
        with patch('ai_options.paper.get_option_chain', return_value=chain),              patch('ai_options.paper.enrich_option_chain_quotes', side_effect=lambda value: value):
            result = evaluate_paper_signal(self.signal)
        self.signal.refresh_from_db()
        self.assertEqual(self.signal.premium_observations, 0)
        self.assertEqual(self.signal.premium_status, 'PENDING')
        self.assertIsNone(self.signal.latest_option_bid)
        self.assertIn('fresh timestamped V3 quote', self.signal.premium_last_error)
        self.assertEqual(result['premium_status'], 'PENDING')

    def test_quote_not_newer_than_signal_creation_is_not_counted(self):
        old_time = self.signal.created_at - timedelta(minutes=5)
        chain = self._chain(110, old_time)
        with patch('ai_options.paper.get_option_chain', return_value=chain),              patch('ai_options.paper.enrich_option_chain_quotes', side_effect=lambda value: value):
            evaluate_paper_signal(self.signal)
        self.signal.refresh_from_db()
        self.assertEqual(self.signal.premium_observations, 0)
        self.assertIn('newer than the paper-signal creation time', self.signal.premium_last_error)

    def test_repeated_quote_timestamp_is_not_double_counted(self):
        snapshot_time = django_timezone.now()
        chain = self._chain(110, snapshot_time)
        self.signal.premium_observations = 1
        self.signal.premium_quote_timestamp = snapshot_time.isoformat()
        self.signal.save(update_fields=['premium_observations', 'premium_quote_timestamp'])
        with patch('ai_options.paper.get_option_chain', return_value=chain),              patch('ai_options.paper.enrich_option_chain_quotes', side_effect=lambda value: value):
            evaluate_paper_signal(self.signal)
        self.signal.refresh_from_db()
        self.assertEqual(self.signal.premium_observations, 1)
        self.assertIn('No new option quote snapshot', self.signal.premium_last_error)

    def test_legacy_paper_signal_without_premium_contract_is_not_repriced(self):
        self.signal.instrument_key = ''
        self.signal.entry_premium = None
        self.signal.premium_status = 'UNAVAILABLE'
        self.signal.save(update_fields=['instrument_key', 'entry_premium', 'premium_status'])
        result = evaluate_paper_signal(self.signal)
        self.assertFalse(result['updated'])
        self.assertEqual(result['premium_status'], 'UNAVAILABLE')


from .models import RiskPreset, UserRiskProfile, StrategyRiskBudget


class RiskPresetAPITests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='risk-preset-owner', password='test-password-123')
        self.other = get_user_model().objects.create_user(username='risk-preset-other', password='test-password-123')
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def _settings(self):
        return {'risk_percent': '0.75', 'default_lot_size': 25, 'max_daily_loss': '2500',
                'max_weekly_loss': '7500', 'max_trades_per_day': 3, 'cooldown_minutes': 15,
                'kill_switch_enabled': False}

    def test_create_list_and_apply_preset(self):
        created = self.client.post('/api/options/risk/presets/', {'name': 'Conservative', 'settings': self._settings()}, format='json')
        self.assertEqual(created.status_code, 201)
        preset_id = created.data['id']
        listed = self.client.get('/api/options/risk/presets/')
        self.assertEqual(listed.data['count'], 1)
        self.assertEqual(listed.data['results'][0]['name'], 'Conservative')
        applied = self.client.post(f'/api/options/risk/presets/{preset_id}/apply/', {}, format='json')
        self.assertEqual(applied.status_code, 200)
        self.assertTrue(applied.data['applied'])
        profile = UserRiskProfile.objects.get(user=self.user)
        self.assertEqual(profile.risk_percent, Decimal('0.75'))
        self.assertEqual(profile.max_daily_loss, Decimal('2500'))
        self.assertEqual(profile.cooldown_minutes, 15)

    def test_duplicate_names_and_invalid_values_are_rejected(self):
        payload = {'name': 'Intraday', 'settings': self._settings()}
        self.assertEqual(self.client.post('/api/options/risk/presets/', payload, format='json').status_code, 201)
        self.assertEqual(self.client.post('/api/options/risk/presets/', payload, format='json').status_code, 409)
        invalid = self._settings()
        invalid['risk_percent'] = '101'
        response = self.client.post('/api/options/risk/presets/', {'name': 'Unsafe', 'settings': invalid}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_preset_update_and_delete(self):
        preset = RiskPreset.objects.create(user=self.user, name='Old', settings=self._settings())
        updated = self.client.patch(f'/api/options/risk/presets/{preset.id}/', {'name': 'Updated', 'settings': {'risk_percent': '1.25'}}, format='json')
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.data['name'], 'Updated')
        self.assertEqual(self.client.delete(f'/api/options/risk/presets/{preset.id}/').status_code, 204)
        self.assertFalse(RiskPreset.objects.filter(id=preset.id).exists())

    def test_presets_are_private_to_the_owner(self):
        preset = RiskPreset.objects.create(user=self.user, name='Private', settings=self._settings())
        self.client.force_authenticate(user=self.other)
        self.assertEqual(self.client.get('/api/options/risk/presets/').data['count'], 0)
        self.assertEqual(self.client.post(f'/api/options/risk/presets/{preset.id}/apply/', {}, format='json').status_code, 404)
        self.assertEqual(self.client.patch(f'/api/options/risk/presets/{preset.id}/', {'name': 'Stolen'}, format='json').status_code, 404)
        self.assertEqual(self.client.delete(f'/api/options/risk/presets/{preset.id}/').status_code, 404)

    def test_preset_endpoints_require_authentication(self):
        self.client.force_authenticate(user=None)
        self.assertEqual(self.client.get('/api/options/risk/presets/').status_code, 401)
        self.assertEqual(self.client.post('/api/options/risk/presets/', {}, format='json').status_code, 401)


class StrategyRiskBudgetAPITests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='strategy-budget-owner', password='test-password-123')
        self.other = get_user_model().objects.create_user(username='strategy-budget-other', password='test-password-123')
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_create_list_update_and_delete_budget(self):
        created = self.client.post('/api/options/risk/strategy-budgets/', {
            'strategy_id': 'bull_call_spread',
            'risk_percent': '0.5',
            'max_daily_loss': '1500',
            'max_open_trades': 2,
            'enabled': True,
        }, format='json')
        self.assertEqual(created.status_code, 201)
        budget_id = created.data['id']
        self.assertEqual(self.client.get('/api/options/risk/strategy-budgets/').data['count'], 1)
        updated = self.client.patch(f'/api/options/risk/strategy-budgets/{budget_id}/', {
            'risk_percent': '0.75', 'max_open_trades': 3,
        }, format='json')
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.data['risk_percent'], 0.75)
        self.assertEqual(updated.data['max_open_trades'], 3)
        self.assertEqual(self.client.delete(f'/api/options/risk/strategy-budgets/{budget_id}/').status_code, 204)

    def test_invalid_strategy_and_budget_values_are_rejected(self):
        invalid_strategy = self.client.post('/api/options/risk/strategy-budgets/', {
            'strategy_id': 'unknown_strategy', 'risk_percent': 1,
        }, format='json')
        self.assertEqual(invalid_strategy.status_code, 400)
        invalid_limit = self.client.post('/api/options/risk/strategy-budgets/', {
            'strategy_id': 'long_call', 'risk_percent': 101,
        }, format='json')
        self.assertEqual(invalid_limit.status_code, 400)

    def test_strategy_budget_caps_risk_percent(self):
        StrategyRiskBudget.objects.create(
            user=self.user, strategy_id='long_call', risk_percent=Decimal('0.50'),
        )
        response = self.client.post('/api/options/risk/calculate/', {
            'capital': 100000, 'risk_percent': 1, 'entry': 100, 'stop_loss': 75,
            'lot_size': 25, 'strategy_id': 'long_call',
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['effective_risk_percent'], 0.5)
        self.assertEqual(response.data['strategy_budget']['strategy_id'], 'long_call')

    def test_strategy_open_trade_limit_counts_explicit_journal_strategy_id(self):
        StrategyRiskBudget.objects.create(
            user=self.user, strategy_id='long_call', risk_percent=Decimal('1'),
            max_open_trades=1,
        )
        OptionTrade.objects.create(
            user=self.user,
            expiry=(date.today() + timedelta(days=5)).isoformat(),
            strike='25000',
            option_type='CE',
            side='BUY',
            quantity=25,
            entry_premium=100,
            strategy_id='long_call',
            setup='Opening range breakout thesis',
        )
        response = self.client.post('/api/options/risk/calculate/', {
            'capital': 100000, 'risk_percent': 1, 'entry': 100, 'stop_loss': 75,
            'lot_size': 25, 'strategy_id': 'long_call',
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'BLOCKED')
        self.assertTrue(response.data['strategy_context']['blocked'])
        self.assertEqual(response.data['strategy_context']['open_trades'], 1)

    def test_strategy_daily_loss_budget_blocks_new_sizing(self):
        StrategyRiskBudget.objects.create(
            user=self.user, strategy_id='bull_call_spread', risk_percent=Decimal('1'),
            max_daily_loss=Decimal('40'),
        )
        now = django_timezone.now()
        OptionTrade.objects.create(
            user=self.user, setup='bull_call_spread',
            expiry=(now.date() + timedelta(days=5)).isoformat(), strike=25000,
            option_type='CE', side='BUY', quantity=1, entry_premium=100,
            exit_premium=50, charges=0, exit_at=now,
        )
        response = self.client.post('/api/options/risk/calculate/', {
            'capital': 100000, 'risk_percent': 1, 'entry': 100, 'stop_loss': 75,
            'lot_size': 25, 'strategy_id': 'bull_call_spread',
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'BLOCKED')
        self.assertTrue(response.data['strategy_context']['blocked'])

    def test_strategy_budget_is_private_to_owner(self):
        budget = StrategyRiskBudget.objects.create(user=self.user, strategy_id='long_call')
        self.client.force_authenticate(user=self.other)
        self.assertEqual(self.client.get('/api/options/risk/strategy-budgets/').data['count'], 0)
        self.assertEqual(self.client.patch(f'/api/options/risk/strategy-budgets/{budget.id}/', {'enabled': False}, format='json').status_code, 404)
        self.assertEqual(self.client.delete(f'/api/options/risk/strategy-budgets/{budget.id}/').status_code, 404)


from .models import PaperSignal


class OptionJournalReviewAndAttributionTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='review-owner', password='test-password-123')
        self.other = get_user_model().objects.create_user(username='review-other', password='test-password-123')
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.expiry = (date.today() + timedelta(days=14)).isoformat()

    def make_signal(self, owner):
        return PaperSignal.objects.create(
            user=owner,
            provider='upstox',
            signal='CE',
            underlying='NIFTY',
            reference_spot='25000',
            expiry=self.expiry,
            strike='25000',
            instrument_key='NSE_FO|NIFTY_CE',
            entry_premium='100',
            premium_status='PENDING',
        )

    def create_trade(self, **extra):
        payload = {
            'expiry': self.expiry,
            'strike': '25000',
            'option_type': 'CE',
            'side': 'BUY',
            'quantity': 25,
            'entry_premium': '100',
        }
        payload.update(extra)
        return self.client.post('/api/options/journal/', payload, format='json')

    def test_create_trade_saves_normalized_tags_and_owned_signal_attribution(self):
        signal = self.make_signal(self.user)
        response = self.create_trade(
            tags=['Breakout', '  VWAP  ', 'breakout'],
            paper_signal_id=signal.id,
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['tags'], ['breakout', 'vwap'])
        self.assertEqual(response.data['paper_signal_id'], signal.id)
        self.assertEqual(response.data['paper_signal_outcome'], 'PENDING')
        self.assertEqual(OptionTrade.objects.get(id=response.data['id']).paper_signal_id, signal.id)

    def test_trade_cannot_be_linked_to_another_users_paper_signal(self):
        signal = self.make_signal(self.other)
        response = self.create_trade(paper_signal_id=signal.id)
        self.assertEqual(response.status_code, 400)
        self.assertIn('does not exist for this account', response.data['detail'])

    def test_trade_tags_are_validated(self):
        response = self.create_trade(tags=['ok', 123])
        self.assertEqual(response.status_code, 400)
        response = self.create_trade(tags=[f'tag-{index}' for index in range(13)])
        self.assertEqual(response.status_code, 400)

    def test_owner_can_update_review_and_tags(self):
        created = self.create_trade(tags=['opening-range'])
        trade_id = created.data['id']
        response = self.client.patch(
            f'/api/options/journal/{trade_id}/review/',
            {
                'tags': ['reviewed', 'good-risk'],
                'review_status': 'REVIEWED',
                'review_notes': 'Followed the plan; exit was disciplined.',
            },
            format='json',
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['review_status'], 'REVIEWED')
        self.assertEqual(response.data['tags'], ['reviewed', 'good-risk'])
        self.assertIn('disciplined', response.data['review_notes'])

    def test_review_endpoint_is_user_scoped(self):
        trade = OptionTrade.objects.create(
            user=self.user,
            expiry=self.expiry,
            strike='25000',
            option_type='PE',
            side='BUY',
            quantity=25,
            entry_premium='80',
        )
        client = APIClient()
        client.force_authenticate(user=self.other)
        response = client.patch(
            f'/api/options/journal/{trade.id}/review/',
            {'review_status': 'REVIEWED'},
            format='json',
        )
        self.assertEqual(response.status_code, 404)
        trade.refresh_from_db()
        self.assertEqual(trade.review_status, 'PENDING')


class OptionJournalSignalAttributionSummaryTests(TestCase):
    def test_journal_reports_associated_signal_outcomes_and_manual_trade_pnl(self):
        user = get_user_model().objects.create_user(username='attribution-owner', password='test-password-123')
        expiry = (date.today() + timedelta(days=14)).isoformat()
        signal = PaperSignal.objects.create(
            user=user,
            provider='upstox',
            signal='CE',
            underlying='NIFTY',
            reference_spot='25000',
            expiry=expiry,
            strike='25000',
            entry_premium='100',
            premium_status='POSITIVE',
            outcome='CORRECT',
        )
        trade = OptionTrade.objects.create(
            user=user,
            expiry=expiry,
            strike='25000',
            option_type='CE',
            side='BUY',
            quantity=25,
            entry_premium='100',
            exit_premium='120',
            charges='20',
            paper_signal=signal,
        )
        client = APIClient()
        client.force_authenticate(user=user)
        response = client.get('/api/options/journal/')
        self.assertEqual(response.status_code, 200)
        attribution = response.data['paper_signal_attribution']
        self.assertEqual(attribution['linked_trade_count'], 1)
        self.assertEqual(attribution['underlying_signal_outcomes']['CORRECT'], 1)
        self.assertEqual(attribution['signal_premium_statuses']['POSITIVE'], 1)
        self.assertEqual(attribution['closed_trade_net_pnl_by_signal_outcome']['CORRECT'], 480)
        self.assertIn('Associational grouping only', attribution['method'])


class OfficialOptionsMarginEstimateAPITests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='margin-owner', password='test-password-123', is_staff=True)
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.expiry = (date.today() + timedelta(days=14)).isoformat()
        self.contracts = {
            'NSE_FO|NIFTY_CE': {
                'instrument_key': 'NSE_FO|NIFTY_CE',
                'expiry': self.expiry,
                'segment': 'NSE_FO',
                'underlying_type': 'INDEX',
                'instrument_type': 'CE',
                'lot_size': 25,
                'freeze_quantity': 100,
            },
        }

    def payload(self, quantity=50):
        return {
            'provider': 'upstox',
            'expiry': self.expiry,
            'product': 'I',
            'instruments': [{
                'instrument_key': 'NSE_FO|NIFTY_CE',
                'quantity': quantity,
                'transaction_type': 'SELL',
            }],
        }

    @patch('ai_options.views.get_provider')
    def test_returns_official_margin_estimate_for_valid_option_basket(self, get_provider_mock):
        provider = get_provider_mock.return_value
        provider.option_contracts_for_keys.return_value = self.contracts
        provider.margin_estimate.return_value = {
            'required_margin': 25000,
            'final_margin': 24000,
            'margins': [{'span_margin': 18000, 'exposure_margin': 6000, 'net_buy_premium': 1000}],
        }
        response = self.client.post('/api/options/risk/margin-estimate/', self.payload(), format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'BROKER_ESTIMATE')
        self.assertEqual(response.data['margin']['required_margin'], 25000)
        self.assertEqual(response.data['instrument_count'], 1)
        self.assertEqual(response.data['expiries'], [self.expiry])
        self.assertEqual(response.data['contract_details'][0]['segment'], 'NSE_FO')
        provider.option_contracts_for_keys.assert_called_once_with(['NSE_FO|NIFTY_CE'])
        provider.margin_estimate.assert_called_once()
        self.assertIn('Read-only estimate', response.data['disclaimer'])

    @patch('ai_options.views.get_provider')
    def test_rejects_non_lot_multiple_before_margin_api(self, get_provider_mock):
        provider = get_provider_mock.return_value
        provider.option_contracts_for_keys.return_value = self.contracts
        response = self.client.post('/api/options/risk/margin-estimate/', self.payload(quantity=30), format='json')
        self.assertEqual(response.status_code, 400)
        provider.margin_estimate.assert_not_called()

    @patch('ai_options.views.get_provider')
    def test_estimates_mixed_currency_and_commodity_futures_with_different_expiries(self, get_provider_mock):
        commodity_expiry = (date.today() + timedelta(days=20)).isoformat()
        currency_expiry = (date.today() + timedelta(days=27)).isoformat()
        contracts = {
            'MCX_FO|GOLD': {
                'instrument_key': 'MCX_FO|GOLD', 'expiry': commodity_expiry,
                'segment': 'MCX_FO', 'underlying_type': 'COM', 'instrument_type': 'FUT',
                'lot_size': 1, 'freeze_quantity': 10,
            },
            'NCD_FO|USDINR': {
                'instrument_key': 'NCD_FO|USDINR', 'expiry': currency_expiry,
                'segment': 'NCD_FO', 'underlying_type': 'CUR', 'instrument_type': 'FUT',
                'lot_size': 1, 'freeze_quantity': 20,
            },
        }
        provider = get_provider_mock.return_value
        provider.option_contracts_for_keys.return_value = contracts
        provider.margin_estimate.return_value = {
            'required_margin': 90000,
            'final_margin': 85000,
            'margins': [{'span_margin': 40000}, {'span_margin': 50000}],
        }
        response = self.client.post('/api/options/risk/margin-estimate/', {
            'provider': 'upstox',
            'product': 'D',
            'instruments': [
                {'instrument_key': 'MCX_FO|GOLD', 'quantity': 1, 'transaction_type': 'BUY'},
                {'instrument_key': 'NCD_FO|USDINR', 'quantity': 2, 'transaction_type': 'SELL'},
            ],
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data['expiry'])
        self.assertEqual(response.data['expiries'], [commodity_expiry, currency_expiry])
        self.assertEqual(response.data['instrument_count'], 2)
        self.assertEqual({item['segment'] for item in response.data['contract_details']}, {'MCX_FO', 'NCD_FO'})
        provider.margin_estimate.assert_called_once()

    @patch('ai_options.views.get_provider')
    def test_rejects_commodity_options_and_interest_rate_derivatives(self, get_provider_mock):
        provider = get_provider_mock.return_value
        provider.option_contracts_for_keys.return_value = {
            'MCX_FO|GOLDCE': {
                'instrument_key': 'MCX_FO|GOLDCE', 'expiry': self.expiry,
                'segment': 'MCX_FO', 'underlying_type': 'COM', 'instrument_type': 'CE',
                'lot_size': 1, 'freeze_quantity': 10,
            },
        }
        response = self.client.post('/api/options/risk/margin-estimate/', {
            'provider': 'upstox', 'product': 'D',
            'instruments': [{'instrument_key': 'MCX_FO|GOLDCE', 'quantity': 1, 'transaction_type': 'BUY'}],
        }, format='json')
        self.assertEqual(response.status_code, 400)
        provider.margin_estimate.assert_not_called()

    @patch('ai_options.views.get_provider')
    def test_rejects_unknown_instrument_before_margin_api(self, get_provider_mock):
        provider = get_provider_mock.return_value
        provider.option_contracts_for_keys.return_value = {}
        response = self.client.post('/api/options/risk/margin-estimate/', self.payload(), format='json')
        self.assertEqual(response.status_code, 400)
        provider.margin_estimate.assert_not_called()

    @patch('ai_options.views.get_provider')
    def test_rejects_yahoo_margin_mode(self, get_provider_mock):
        response = self.client.post('/api/options/risk/margin-estimate/', {
            **self.payload(),
            'provider': 'yahoo',
        }, format='json')
        self.assertEqual(response.status_code, 400)
        get_provider_mock.assert_not_called()

    def test_margin_estimate_requires_login(self):
        self.client.force_authenticate(None)
        response = self.client.post('/api/options/risk/margin-estimate/', self.payload(), format='json')
        self.assertEqual(response.status_code, 401)


class OfficialMarginQuantityValidationTests(TestCase):
    @patch('ai_options.views.get_provider')
    def test_fractional_quantity_is_rejected_before_broker_margin_call(self, get_provider_mock):
        user = get_user_model().objects.create_user(username='fractional-margin', password='test-password-123', is_staff=True)
        client = APIClient()
        client.force_authenticate(user=user)
        expiry = (date.today() + timedelta(days=14)).isoformat()
        provider = get_provider_mock.return_value
        provider.option_contracts_for_keys.return_value = {
            'NSE_FO|NIFTY_CE': {
                'instrument_key': 'NSE_FO|NIFTY_CE',
                'expiry': expiry,
                'segment': 'NSE_FO',
                'underlying_type': 'INDEX',
                'instrument_type': 'CE',
                'lot_size': 25,
                'freeze_quantity': 100,
            },
        }
        response = client.post('/api/options/risk/margin-estimate/', {
            'provider': 'upstox',
            'expiry': expiry,
            'product': 'I',
            'instruments': [{
                'instrument_key': 'NSE_FO|NIFTY_CE',
                'quantity': 30.5,
                'transaction_type': 'SELL',
            }],
        }, format='json')
        self.assertEqual(response.status_code, 400)
        provider.margin_estimate.assert_not_called()


class MultiAssetMarginContractMasterAPITests(TestCase):
    @patch('ai_options.views.get_provider')
    def test_margin_scope_returns_only_live_supported_contract_types(self, get_provider_mock):
        today = date.today()
        get_provider_mock.return_value.option_contract_master.return_value = [
            {'instrument_key': 'NSE_FO|NIFTYCE', 'trading_symbol': 'NIFTY CE', 'segment': 'NSE_FO', 'underlying_type': 'INDEX', 'instrument_type': 'CE', 'expiry': (today + timedelta(days=7)).isoformat(), 'lot_size': 25, 'freeze_quantity': 100},
            {'instrument_key': 'MCX_FO|GOLD', 'trading_symbol': 'GOLD FUT', 'segment': 'MCX_FO', 'underlying_type': 'COM', 'instrument_type': 'FUT', 'expiry': (today + timedelta(days=14)).isoformat(), 'lot_size': 1, 'freeze_quantity': 100},
            {'instrument_key': 'NCD_FO|USDINR', 'trading_symbol': 'USDINR FUT', 'segment': 'NCD_FO', 'underlying_type': 'CUR', 'instrument_type': 'FUT', 'expiry': (today + timedelta(days=21)).isoformat(), 'lot_size': 1, 'freeze_quantity': 100},
            {'instrument_key': 'MCX_FO|GOLDCE', 'trading_symbol': 'GOLD CE', 'segment': 'MCX_FO', 'underlying_type': 'COM', 'instrument_type': 'CE', 'expiry': (today + timedelta(days=14)).isoformat(), 'lot_size': 1, 'freeze_quantity': 100},
            {'instrument_key': 'NSE_FO|GSEC', 'trading_symbol': 'GSEC FUT', 'segment': 'NSE_FO', 'underlying_type': 'IRD', 'instrument_type': 'FUT', 'expiry': (today + timedelta(days=30)).isoformat(), 'lot_size': 1, 'freeze_quantity': 100},
            {'instrument_key': 'MCX_FO|OLD', 'trading_symbol': 'OLD FUT', 'segment': 'MCX_FO', 'underlying_type': 'COM', 'instrument_type': 'FUT', 'expiry': (today - timedelta(days=1)).isoformat(), 'lot_size': 1, 'freeze_quantity': 100},
        ]
        response = APIClient().get('/api/options/contracts/?provider=upstox&scope=margin')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['contract_count'], 3)
        self.assertEqual(
            {item['instrument_key'] for item in response.data['contracts']},
            {'NSE_FO|NIFTYCE', 'MCX_FO|GOLD', 'NCD_FO|USDINR'},
        )

    def test_margin_scope_rejects_yahoo(self):
        response = APIClient().get('/api/options/contracts/?provider=yahoo&scope=margin')
        self.assertEqual(response.status_code, 400)


class BrokerPortfolioMarginEstimateAPITests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='broker-margin-portfolio', password='test-password-123', is_staff=True,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    @patch('ai_options.views.get_provider')
    def test_estimates_current_supported_equity_index_and_commodity_positions(self, get_provider_mock):
        provider = Mock()
        provider.portfolio_snapshot.return_value = {
            'captured_at': '2026-12-16T10:00:00+05:30',
            'positions': [
                {'instrument_token': 'NSE_FO|NIFTYCE', 'trading_symbol': 'NIFTY CE', 'quantity': 50, 'product': 'D'},
                {'instrument_token': 'MCX_FO|GOLD27', 'trading_symbol': 'GOLD FUT', 'quantity': -1, 'product': 'D'},
                {'instrument_token': 'NSE_EQ|SBIN', 'trading_symbol': 'SBIN', 'quantity': 10, 'product': 'D'},
            ],
        }
        provider.option_contracts_for_keys.return_value = {
            'NSE_FO|NIFTYCE': {
                'instrument_key': 'NSE_FO|NIFTYCE', 'segment': 'NSE_FO',
                'instrument_type': 'CE', 'underlying_type': 'INDEX', 'lot_size': 25,
            },
            'MCX_FO|GOLD27': {
                'instrument_key': 'MCX_FO|GOLD27', 'segment': 'MCX_FO',
                'instrument_type': 'FUT', 'underlying_type': 'COM', 'lot_size': 1,
            },
        }
        provider.margin_estimate.return_value = {
            'required_margin': 50000,
            'final_margin': 45000,
            'margins': [],
        }
        get_provider_mock.return_value = provider

        response = self.client.get('/api/options/portfolio/broker/margin-estimate/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'PARTIAL_BROKER_ESTIMATE')
        self.assertEqual(response.data['instrument_count'], 2)
        self.assertEqual(response.data['margin']['required_margin'], 50000)
        self.assertEqual(response.data['instruments'], [
            {'instrument_key': 'MCX_FO|GOLD27', 'quantity': 1, 'transaction_type': 'SELL', 'product': 'D'},
            {'instrument_key': 'NSE_FO|NIFTYCE', 'quantity': 50, 'transaction_type': 'BUY', 'product': 'D'},
        ])
        self.assertTrue(any('instrument master' in item['reason'] for item in response.data['skipped_positions']))
        provider.margin_estimate.assert_called_once_with(response.data['instruments'])

    @patch('ai_options.views.get_provider')
    def test_rejects_invalid_lot_quantity_and_unsupported_contracts(self, get_provider_mock):
        provider = Mock()
        provider.portfolio_snapshot.return_value = {
            'positions': [
                {'instrument_token': 'NSE_FO|NIFTYCE', 'trading_symbol': 'NIFTY CE', 'quantity': 30, 'product': 'D'},
                {'instrument_token': 'MCX_FO|GOLDCE', 'trading_symbol': 'GOLD CE', 'quantity': 1, 'product': 'D'},
            ],
        }
        provider.option_contracts_for_keys.return_value = {
            'NSE_FO|NIFTYCE': {
                'segment': 'NSE_FO', 'instrument_type': 'CE', 'underlying_type': 'INDEX', 'lot_size': 25,
            },
            'MCX_FO|GOLDCE': {
                'segment': 'MCX_FO', 'instrument_type': 'CE', 'underlying_type': 'COM', 'lot_size': 1,
            },
        }
        get_provider_mock.return_value = provider

        response = self.client.get('/api/options/portfolio/broker/margin-estimate/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'NO_ELIGIBLE_POSITIONS')
        self.assertEqual(response.data['instrument_count'], 0)
        self.assertEqual(len(response.data['skipped_positions']), 2)
        provider.margin_estimate.assert_not_called()

    @patch('ai_options.views.get_provider')
    def test_yahoo_mode_never_falls_back_to_estimated_or_demo_margin(self, get_provider_mock):
        response = self.client.get('/api/options/portfolio/broker/margin-estimate/?provider=yahoo')
        self.assertEqual(response.status_code, 400)
        get_provider_mock.assert_not_called()

    def test_requires_authentication_and_broker_account_allowlist(self):
        self.client.force_authenticate(user=None)
        response = self.client.get('/api/options/portfolio/broker/margin-estimate/')
        self.assertEqual(response.status_code, 401)
        user = get_user_model().objects.create_user(username='untrusted-margin-user', password='test-password-123')
        self.client.force_authenticate(user=user)
        response = self.client.get('/api/options/portfolio/broker/margin-estimate/')
        self.assertEqual(response.status_code, 403)


class BrokerHistoricalTradesAPITests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='broker-trade-history', password='test-password-123', is_staff=True,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        today = date.today()
        self.end_date = today.isoformat()
        fy_start = date(today.year if today.month >= 4 else today.year - 1, 4, 1)
        self.start_date = fy_start.isoformat()

    @patch('ai_options.views.get_provider')
    def test_returns_validated_executed_fills_and_pagination(self, get_provider_mock):
        get_provider_mock.return_value.historical_trades.return_value = {
            'trades': [
                {
                    'trade_id': 'FILL-1', 'trade_date': self.end_date,
                    'exchange': 'NFO', 'segment': 'FO', 'transaction_type': 'SELL',
                    'quantity': 25, 'price': 120.5, 'amount': 3012.5,
                    'scrip_name': 'NIFTY', 'symbol': 'NIFTY', 'option_type': 'CE',
                    'strike_price': '25000', 'expiry': self.end_date,
                    'isin': '', 'instrument_token': '',
                },
                {
                    'trade_id': 'BROKEN', 'trade_date': self.end_date,
                    'transaction_type': 'BUY', 'quantity': 0, 'price': 100,
                },
            ],
            'metadata': {'page': {'page_number': 2, 'page_size': 100, 'total_records': 150, 'total_pages': 2}},
        }

        response = self.client.get(
            f'/api/options/portfolio/broker/trades/?start_date={self.start_date}&end_date={self.end_date}&segment=FO&page_number=2&page_size=100'
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'PARTIAL')
        self.assertEqual(response.data['trade_count'], 1)
        self.assertEqual(response.data['trades'][0]['trade_id'], 'FILL-1')
        self.assertEqual(response.data['trades'][0]['transaction_type'], 'SELL')
        self.assertEqual(response.data['pagination']['total_pages'], 2)
        self.assertEqual(len(response.data['skipped_rows']), 1)
        get_provider_mock.return_value.historical_trades.assert_called_once_with(
            start_date=self.start_date,
            end_date=self.end_date,
            segment='FO',
            page_number=2,
            page_size=100,
        )

    @patch('ai_options.views.get_provider')
    def test_rejects_date_ranges_outside_last_three_financial_years(self, get_provider_mock):
        today = date.today()
        fy_start = date(today.year if today.month >= 4 else today.year - 1, 4, 1)
        too_old = date(fy_start.year - 3, 3, 31).isoformat()
        response = self.client.get(
            f'/api/options/portfolio/broker/trades/?start_date={too_old}&end_date={self.end_date}'
        )
        self.assertEqual(response.status_code, 400)
        get_provider_mock.assert_not_called()

    @patch('ai_options.views.get_provider')
    def test_rejects_invalid_segment_and_oversized_page(self, get_provider_mock):
        invalid_segment = self.client.get(
            f'/api/options/portfolio/broker/trades/?start_date={self.start_date}&end_date={self.end_date}&segment=BAD'
        )
        oversized_page = self.client.get(
            f'/api/options/portfolio/broker/trades/?start_date={self.start_date}&end_date={self.end_date}&page_size=501'
        )
        self.assertEqual(invalid_segment.status_code, 400)
        self.assertEqual(oversized_page.status_code, 400)
        get_provider_mock.assert_not_called()

    @patch('ai_options.views.get_provider')
    def test_yahoo_is_not_used_as_a_broker_fills_fallback(self, get_provider_mock):
        response = self.client.get('/api/options/portfolio/broker/trades/?provider=yahoo')
        self.assertEqual(response.status_code, 400)
        get_provider_mock.assert_not_called()

    def test_requires_authentication_and_broker_account_allowlist(self):
        self.client.force_authenticate(user=None)
        response = self.client.get('/api/options/portfolio/broker/trades/')
        self.assertEqual(response.status_code, 401)
        user = get_user_model().objects.create_user(username='untrusted-trade-history', password='test-password-123')
        self.client.force_authenticate(user=user)
        response = self.client.get('/api/options/portfolio/broker/trades/')
        self.assertEqual(response.status_code, 403)


class BrokerPortfolioFundsAPITests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='broker-funds-user', password='test-password-123', is_staff=True,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    @patch('ai_options.views.get_provider')
    def test_returns_normalized_upstox_v3_cash_pledge_and_unavailable_funds(self, get_provider_mock):
        get_provider_mock.return_value.funds_and_margin_v3.return_value = {
            'available_to_trade': {
                'total': 5379.03,
                'cash_available_to_trade': {
                    'total': 5117.34,
                    'cash': {
                        'opening_balance': 5137.34, 'added_today': 110,
                        'withdrawn_today': -130, 'amount_from_stock_sale': 0,
                        'unpaid_charges': 0,
                    },
                    'margin_used': {
                        'total': 100, 'mtf': 5,
                        'loss': {'total': 20, 'realised': 8, 'unrealised': 12},
                        'span_exposure': 50, 'cash_margin_var_elm': 25,
                        'premium_present': 10,
                        'delivery_margin': {'total': 10, 'equity': 8, 'fo_settlement': 2},
                    },
                },
                'pledge_available_to_trade': {
                    'total': 261.69,
                    'margin_from_pledge': {'total': 263.49, 'equity': 263.49, 'mutual_funds': 0},
                    'margin_used': {
                        'total': 1.8, 'mtf': 0, 'span_exposure': 0,
                        'cash_margin_var_elm': 1.8, 'premium_present': 0,
                        'delivery_margin': {'total': 0, 'equity': 0, 'fo_settlement': 0},
                    },
                },
            },
            'unavailable_to_trade': {
                'cash_unavailable_to_trade': {
                    'unsettled_profit': {'todays_profit': 3, 'previous_days': 4},
                },
                'pledge_unavailable_to_trade': {'equity': 12, 'mutual_funds': 6},
            },
        }

        response = self.client.get('/api/options/portfolio/broker/funds/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['source'], 'upstox')
        self.assertEqual(response.data['status'], 'AVAILABLE')
        funds = response.data['funds']
        self.assertEqual(funds['available_to_trade']['total'], 5379.03)
        self.assertEqual(funds['available_to_trade']['cash_available_to_trade']['margin_used']['loss']['unrealised'], 12)
        self.assertEqual(funds['available_to_trade']['pledge_available_to_trade']['margin_from_pledge']['equity'], 263.49)
        self.assertEqual(funds['unavailable_to_trade']['cash_unavailable_to_trade']['unsettled_profit']['previous_days'], 4)
        get_provider_mock.return_value.funds_and_margin_v3.assert_called_once()

    @patch('ai_options.views.get_provider')
    def test_invalid_fund_numeric_value_is_not_replaced_with_zero(self, get_provider_mock):
        get_provider_mock.return_value.funds_and_margin_v3.return_value = {
            'available_to_trade': {
                'total': 'not-a-number',
                'cash_available_to_trade': {},
                'pledge_available_to_trade': {},
            },
            'unavailable_to_trade': {},
        }
        response = self.client.get('/api/options/portfolio/broker/funds/')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.data['status'], 'UNAVAILABLE')

    @patch('ai_options.views.get_provider')
    def test_yahoo_is_not_used_as_a_broker_funds_fallback(self, get_provider_mock):
        response = self.client.get('/api/options/portfolio/broker/funds/?provider=yahoo')
        self.assertEqual(response.status_code, 400)
        get_provider_mock.assert_not_called()

    def test_requires_authentication_and_broker_account_allowlist(self):
        self.client.force_authenticate(user=None)
        response = self.client.get('/api/options/portfolio/broker/funds/')
        self.assertEqual(response.status_code, 401)
        user = get_user_model().objects.create_user(username='untrusted-funds-user', password='test-password-123')
        self.client.force_authenticate(user=user)
        response = self.client.get('/api/options/portfolio/broker/funds/')
        self.assertEqual(response.status_code, 403)


class BrokerPortfolioSnapshotAPITests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='broker-portfolio-user', password='test-password-123', is_staff=True)
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    @patch('ai_options.views.get_provider')
    def test_returns_read_only_upstox_positions_and_holdings(self, get_provider_mock):
        provider = Mock()
        provider.portfolio_snapshot.return_value = {
            'source': 'upstox',
            'positions': [{'instrument_token': 'NSE_FO|NIFTYCE', 'quantity': 50}],
            'holdings': [{'instrument_token': 'NSE_EQ|SBIN', 'quantity': 10}],
            'captured_at': '2026-12-15T10:00:00+00:00',
            'disclaimer': 'Read-only broker snapshot.',
        }
        get_provider_mock.return_value = provider
        response = self.client.get('/api/options/portfolio/broker/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['source'], 'upstox')
        self.assertEqual(len(response.data['positions']), 1)
        self.assertEqual(len(response.data['holdings']), 1)
        provider.portfolio_snapshot.assert_called_once()

    @patch('ai_options.views.get_provider')
    def test_yahoo_cannot_be_used_for_broker_portfolio(self, get_provider_mock):
        response = self.client.get('/api/options/portfolio/broker/?provider=yahoo')
        self.assertEqual(response.status_code, 400)
        get_provider_mock.assert_not_called()

    def test_broker_portfolio_requires_authentication(self):
        self.client.force_authenticate(None)
        response = self.client.get('/api/options/portfolio/broker/')
        self.assertEqual(response.status_code, 401)


class BrokerAccountPermissionTests(TestCase):
    def test_non_allowlisted_user_cannot_access_shared_broker_account(self):
        user = get_user_model().objects.create_user(username='regular-tradex-user', password='test-password-123')
        client = APIClient()
        client.force_authenticate(user=user)
        margin = client.post('/api/options/risk/margin-estimate/', {}, format='json')
        portfolio = client.get('/api/options/portfolio/broker/')
        self.assertEqual(margin.status_code, 403)
        self.assertEqual(portfolio.status_code, 403)


from django.test import override_settings


class BrokerAccountAllowlistTests(TestCase):
    @override_settings(TRADEX_BROKER_API_ALLOWED_USERS={'trusted-tradex-user'})
    @patch('ai_options.views.get_provider')
    def test_allowlisted_non_staff_user_can_access_broker_snapshot(self, get_provider_mock):
        user = get_user_model().objects.create_user(username='trusted-tradex-user', password='test-password-123')
        provider = Mock()
        provider.portfolio_snapshot.return_value = {
            'source': 'upstox', 'positions': [], 'holdings': [],
            'captured_at': '2026-12-15T10:00:00+00:00', 'disclaimer': 'Read-only.',
        }
        get_provider_mock.return_value = provider
        client = APIClient()
        client.force_authenticate(user=user)
        response = client.get('/api/options/portfolio/broker/')
        self.assertEqual(response.status_code, 200)
        provider.portfolio_snapshot.assert_called_once()


class BrokerPortfolioGreeksAPITests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='broker-greeks-user', password='test-password-123', is_staff=True,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.expiry = (date.today() + timedelta(days=14)).isoformat()

    def broker_snapshot(self, positions):
        provider = Mock()
        provider.portfolio_snapshot.return_value = {
            'source': 'upstox',
            'positions': positions,
            'holdings': [],
            'captured_at': '2026-12-15T10:00:00+05:30',
            'disclaimer': 'Read-only.',
        }
        return provider

    @patch('ai_options.views.black_scholes_greeks')
    @patch('ai_options.views.enrich_option_chain_quotes')
    @patch('ai_options.views.get_option_chain')
    @patch('ai_options.views.get_option_contracts')
    @patch('ai_options.views.get_provider')
    def test_aggregates_signed_live_nifty_option_positions(
        self, get_provider_mock, contracts_mock, chain_mock, enrich_mock, greeks_mock,
    ):
        get_provider_mock.return_value = self.broker_snapshot([
            {'instrument_token': 'NSE_FO|NIFTYCE', 'trading_symbol': 'NIFTY CE', 'quantity': 50},
            {'instrument_token': 'NSE_FO|NIFTYPE', 'trading_symbol': 'NIFTY PE', 'quantity': -25},
            {'instrument_token': 'NSE_EQ|SBIN', 'trading_symbol': 'SBIN', 'quantity': 10},
        ])
        contracts_mock.return_value = {'contracts': [
            {
                'instrument_key': 'NSE_FO|NIFTYCE', 'underlying_symbol': 'NIFTY',
                'instrument_type': 'CE', 'expiry': self.expiry, 'strike_price': 25000, 'lot_size': 25,
            },
            {
                'instrument_key': 'NSE_FO|NIFTYPE', 'underlying_symbol': 'NIFTY',
                'instrument_type': 'PE', 'expiry': self.expiry, 'strike_price': 25000, 'lot_size': 25,
            },
        ]}
        chain_mock.return_value = {'source': 'upstox', 'expiry': self.expiry}
        enrich_mock.return_value = {
            'spot': 25050,
            'chain': [
                {'strike': 25000, 'call': {
                    'instrument_key': 'NSE_FO|NIFTYCE', 'iv': 20, 'ltp': 100,
                    'quote_status': 'FRESH', 'quote_timestamp': '2026-12-15T10:00:00+05:30',
                }, 'put': {
                    'instrument_key': 'NSE_FO|NIFTYPE', 'iv': 22, 'ltp': 90,
                    'quote_status': 'FRESH', 'quote_timestamp': '2026-12-15T10:00:00+05:30',
                }},
            ],
        }
        greeks_mock.side_effect = [
            {'delta': .6, 'gamma': .01, 'theta_per_day': -2, 'vega_per_1pct_iv': 3},
            {'delta': -.4, 'gamma': .02, 'theta_per_day': -1, 'vega_per_1pct_iv': 2},
        ]

        response = self.client.get('/api/options/portfolio/broker/greeks/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'PARTIAL')
        self.assertEqual(response.data['coverage']['greeks_calculated'], 2)
        self.assertEqual(response.data['coverage']['skipped'], 1)
        self.assertEqual(response.data['portfolio_greeks']['delta'], 40.0)
        self.assertEqual(response.data['positions'][0]['side'], 'BUY')
        self.assertEqual(response.data['positions'][1]['side'], 'SELL')
        self.assertEqual(response.data['positions'][1]['quantity_units'], 25)
        greeks_mock.assert_has_calls([
            call(25050, 25000, ANY, 0.07, 0.2, 'CE'),
            call(25050, 25000, ANY, 0.07, 0.22, 'PE'),
        ])

    @patch('ai_options.views.enrich_option_chain_quotes')
    @patch('ai_options.views.get_option_chain')
    @patch('ai_options.views.get_option_contracts')
    @patch('ai_options.views.get_provider')
    def test_excludes_stale_option_quotes_without_filling_them(
        self, get_provider_mock, contracts_mock, chain_mock, enrich_mock,
    ):
        get_provider_mock.return_value = self.broker_snapshot([
            {'instrument_token': 'NSE_FO|NIFTYCE', 'trading_symbol': 'NIFTY CE', 'quantity': 25},
        ])
        contracts_mock.return_value = {'contracts': [{
            'instrument_key': 'NSE_FO|NIFTYCE', 'underlying_symbol': 'NIFTY',
            'instrument_type': 'CE', 'expiry': self.expiry, 'strike_price': 25000, 'lot_size': 25,
        }]}
        chain_mock.return_value = {'source': 'upstox', 'expiry': self.expiry}
        enrich_mock.return_value = {'spot': 25050, 'chain': [{
            'strike': 25000, 'call': {
                'instrument_key': 'NSE_FO|NIFTYCE', 'iv': 20, 'ltp': 100,
                'quote_status': 'STALE_OR_UNVERIFIABLE',
            }, 'put': {},
        }]}

        response = self.client.get('/api/options/portfolio/broker/greeks/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'NO_FRESH_ELIGIBLE_QUOTES')
        self.assertEqual(response.data['coverage']['greeks_calculated'], 0)
        self.assertEqual(response.data['portfolio_greeks']['delta'], 0)
        self.assertIn('stale', response.data['skipped_positions'][0]['reason'].lower())

    def test_broker_portfolio_greeks_requires_authentication(self):
        self.client.force_authenticate(None)
        response = self.client.get('/api/options/portfolio/broker/greeks/')
        self.assertEqual(response.status_code, 401)



class BrokerPortfolioHoldingsRiskAPITests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='holdings-risk', password='test-password-123', is_staff=True)
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    @patch('ai_options.views.get_provider')
    def test_returns_actual_equity_and_etf_exposure_and_concentration(self, get_provider_mock):
        get_provider_mock.return_value.portfolio_snapshot.return_value = {
            'source': 'upstox',
            'captured_at': '2026-12-15T10:00:00+00:00',
            'holdings': [
                {'instrument_token': 'NSE_EQ|INE001A01036', 'trading_symbol': 'HDFC', 'quantity': 10, 'quantity_t1': 2, 'last_price': 100},
                {'instrument_token': 'NSE_EQ|INF123', 'trading_symbol': 'ETF1', 'quantity': 5, 'last_price': 200, 'instrument_type': 'ETF'},
            ],
            'positions': [
                {'instrument_token': 'NSE_EQ|INE001A01036', 'trading_symbol': 'HDFC', 'quantity': -2, 'last_price': 100},
                {'instrument_token': 'NFO|NIFTY', 'trading_symbol': 'NIFTY', 'quantity': 50, 'last_price': 200, 'segment': 'NFO'},
            ],
        }
        response = self.client.get('/api/options/portfolio/broker/holdings-risk/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['summary']['instrument_count'], 2)
        self.assertEqual(response.data['summary']['gross_market_value'], 2000)
        self.assertEqual(response.data['summary']['net_market_value'], 2000)
        self.assertEqual(response.data['positions'][0]['quantity_units'], 10)
        self.assertEqual(response.data['positions'][0]['market_value'], 1000)
        self.assertEqual(response.data['positions'][0]['sources'], ['holdings', 'positions'])
        self.assertEqual(response.data['summary']['effective_number_of_positions'], 2.0)
        self.assertEqual(len(response.data['skipped_positions']), 1)

    @patch('ai_options.views.get_provider')
    def test_invalid_or_missing_marks_are_excluded_without_fallback(self, get_provider_mock):
        get_provider_mock.return_value.portfolio_snapshot.return_value = {
            'holdings': [
                {'instrument_token': 'NSE_EQ|ONE', 'trading_symbol': 'ONE', 'quantity': 3, 'last_price': None},
                {'instrument_token': 'NSE_EQ|TWO', 'trading_symbol': 'TWO', 'quantity': 2, 'last_price': 0},
            ],
            'positions': [],
        }
        response = self.client.get('/api/options/portfolio/broker/holdings-risk/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'NO_ELIGIBLE_EQUITY_HOLDINGS')
        self.assertEqual(response.data['positions'], [])
        self.assertEqual(len(response.data['skipped_positions']), 2)

    @patch('ai_options.views.get_provider')
    def test_yahoo_mode_is_not_used_as_broker_portfolio_fallback(self, get_provider_mock):
        response = self.client.get('/api/options/portfolio/broker/holdings-risk/?provider=yahoo')
        self.assertEqual(response.status_code, 400)
        get_provider_mock.assert_not_called()

    def test_requires_authentication(self):
        self.client.force_authenticate(user=None)
        response = self.client.get('/api/options/portfolio/broker/holdings-risk/')
        self.assertEqual(response.status_code, 401)



class BrokerPortfolioAggregateRiskAPITests(TestCase):
    def setUp(self):
        from django.utils import timezone
        self.user = get_user_model().objects.create_user(username='aggregate-risk', password='test-password-123', is_staff=True)
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.quote_time = timezone.now().isoformat()

    @patch('ai_options.views.get_provider')
    def test_combines_sector_equity_and_non_nifty_option_delta_exposure(self, get_provider_mock):
        from django.utils import timezone
        if timezone.localtime().weekday() >= 5:
            self.skipTest('Broker snapshot capture intentionally skips weekend dates.')
        provider = get_provider_mock.return_value
        provider.name = 'upstox'
        provider.portfolio_snapshot.return_value = {
            'source': 'upstox',
            'captured_at': self.quote_time,
            'holdings': [
                {'instrument_token': 'NSE_EQ|INFY', 'trading_symbol': 'INFY', 'quantity': 10, 'last_price': 1500},
            ],
            'positions': [
                {'instrument_token': 'NSE_FO|OPTION1', 'trading_symbol': 'RELIANCE 3000 CE', 'quantity': 50},
            ],
        }
        provider.option_contracts_for_keys.return_value = {
            'NSE_FO|OPTION1': {
                'instrument_key': 'NSE_FO|OPTION1',
                'trading_symbol': 'RELIANCE 3000 CE',
                'segment': 'NSE_FO',
                'instrument_type': 'CE',
                'underlying_key': 'NSE_EQ|RELIANCE',
                'underlying_symbol': 'RELIANCE',
                'underlying_type': 'EQUITY',
                'expiry': '2027-01-28',
                'strike_price': 3000,
            },
        }
        provider.option_greeks.return_value = {
            'NSE_FO|OPTION1': {'instrument_token': 'NSE_FO|OPTION1', 'delta': 0.5, 'gamma': 0.001, 'theta': -3, 'vega': 4, 'iv': 0.25},
        }
        provider.full_market_quotes.return_value = {
            'NSE_FO:OPTION1': {'instrument_token': 'NSE_FO|OPTION1', 'timestamp': self.quote_time, 'last_price': 200},
            'NSE_EQ:RELIANCE': {'instrument_token': 'NSE_EQ|RELIANCE', 'timestamp': self.quote_time, 'last_price': 1000},
        }

        with TemporaryDirectory() as temporary_directory:
            with override_settings(BASE_DIR=Path(temporary_directory)):
                response = self.client.get('/api/options/portfolio/broker/aggregate-risk/')
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data['equity']['sector_breakdown'][0]['sector'], 'IT')
                self.assertEqual(response.data['equity']['summary']['gross_market_value'], 15000)
                self.assertEqual(response.data['derivatives']['summary']['delta_notional'], 25000, response.data['derivatives'])
                self.assertEqual(response.data['combined']['summary']['combined_gross_delta_adjusted_exposure'], 40000)
                self.assertEqual(response.data['stress']['status'], 'AVAILABLE')
                self.assertEqual(response.data['stress']['summary']['cash_equity_positions'], 1)
                self.assertEqual(response.data['stress']['summary']['derivative_positions'], 1)
                self.assertEqual(response.data['volatility_time_stress']['status'], 'AVAILABLE')
                self.assertEqual(response.data['volatility_time_stress']['summary']['option_positions'], 1)
                self.assertEqual(response.data['volatility_time_stress']['summary']['scenario_count'], 25)
                self.assertEqual(response.data['snapshot_record']['status'], 'RECORDED')
                self.assertEqual(response.data['historical_holdings_var']['status'], 'INSUFFICIENT_HISTORY')
                self.assertEqual(response.data['historical_holdings_var']['snapshot_count'], 1)
                self.assertEqual(response.data['snapshot_record']['positions'], 2)
                self.assertEqual(response.data['derivatives']['positions'][0]['greeks_source'], 'UPSTOX_V3_OPTION_GREEK')
                provider.option_greeks.assert_called_once_with(['NSE_FO|OPTION1'])

    @patch('ai_options.views.get_provider')
    def test_stale_option_or_underlying_quote_is_excluded(self, get_provider_mock):
        provider = get_provider_mock.return_value
        provider.name = 'upstox'
        provider.portfolio_snapshot.return_value = {
            'positions': [{'instrument_token': 'NSE_FO|OPTION1', 'trading_symbol': 'RELIANCE CE', 'quantity': 50}],
            'holdings': [],
        }
        provider.option_contracts_for_keys.return_value = {
            'NSE_FO|OPTION1': {
                'instrument_key': 'NSE_FO|OPTION1', 'segment': 'NSE_FO', 'instrument_type': 'CE',
                'underlying_key': 'NSE_EQ|RELIANCE', 'underlying_symbol': 'RELIANCE',
                'underlying_type': 'EQUITY', 'expiry': '2027-01-28',
            },
        }
        provider.option_greeks.return_value = {
            'NSE_FO|OPTION1': {'delta': 0.5, 'gamma': 0.001, 'theta': -3, 'vega': 4, 'iv': 0.25},
        }
        provider.full_market_quotes.return_value = {
            'NSE_FO:OPTION1': {'instrument_token': 'NSE_FO|OPTION1', 'timestamp': '2020-01-01T00:00:00+00:00', 'last_price': 200},
            'NSE_EQ:RELIANCE': {'instrument_token': 'NSE_EQ|RELIANCE', 'timestamp': self.quote_time, 'last_price': 1000},
        }
        response = self.client.get('/api/options/portfolio/broker/aggregate-risk/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['derivatives']['positions'], [])
        self.assertEqual(response.data['derivatives']['skipped_positions'][0]['reason'], 'Derivative quote is stale or has no verifiable exchange timestamp.')

    def test_requires_authentication(self):
        self.client.force_authenticate(user=None)
        response = self.client.get('/api/options/portfolio/broker/aggregate-risk/')
        self.assertEqual(response.status_code, 401)

    @patch('ai_options.views.get_provider')
    def test_yahoo_is_not_a_broker_portfolio_fallback(self, get_provider_mock):
        response = self.client.get('/api/options/portfolio/broker/aggregate-risk/?provider=yahoo')
        self.assertEqual(response.status_code, 400)
        get_provider_mock.assert_not_called()

from .portfolio import build_cross_asset_stress, build_cross_asset_volatility_time_stress


class CrossAssetStressTests(SimpleTestCase):
    def test_parallel_shock_combines_cash_equity_delta_and_gamma(self):
        equity = {
            'status': 'AVAILABLE',
            'summary': {'gross_market_value': 10000},
            'positions': [{'trading_symbol': 'INFY', 'market_value': 10000}],
        }
        derivatives = {
            'status': 'AVAILABLE',
            'summary': {'gross_delta_notional': 2000},
            'positions': [{
                'trading_symbol': 'RELIANCE CE',
                'underlying_price': 1000,
                'exposure': {'delta_units': 2, 'gamma_units': 0.1},
            }],
        }
        result = build_cross_asset_stress(equity, derivatives)
        down = next(item for item in result['scenarios'] if item['underlying_shock_percent'] == -10)
        up = next(item for item in result['scenarios'] if item['underlying_shock_percent'] == 10)
        self.assertEqual(down['cash_equity_pnl'], -1000)
        self.assertEqual(down['derivatives_delta_pnl'], -200)
        self.assertEqual(down['derivatives_gamma_pnl'], 500)
        self.assertEqual(down['combined_estimated_pnl'], -700)
        self.assertEqual(up['combined_estimated_pnl'], 1700)
        self.assertEqual(result['summary']['gross_exposure_denominator'], 12000)

    def test_currency_and_commodity_futures_are_separately_reported_in_stress(self):
        derivatives = {
            'summary': {'gross_delta_notional': 849000},
            'positions': [
                {
                    'trading_symbol': 'GOLD FUT',
                    'underlying_type': 'COM',
                    'segment': 'MCX_FO',
                    'instrument_type': 'FUT',
                    'underlying_price': 6000,
                    'exposure': {'delta_units': 100, 'gamma_units': 0},
                },
                {
                    'trading_symbol': 'USDINR FUT',
                    'underlying_type': 'CUR',
                    'segment': 'NCD_FO',
                    'instrument_type': 'FUT',
                    'underlying_price': 83,
                    'exposure': {'delta_units': 3000, 'gamma_units': 0},
                },
                {
                    'trading_symbol': 'NIFTY FUT',
                    'underlying_type': 'INDEX',
                    'segment': 'NSE_FO',
                    'instrument_type': 'FUT',
                    'underlying_price': 25000,
                    'exposure': {'delta_units': 50, 'gamma_units': 0},
                },
            ],
        }
        result = build_cross_asset_stress(
            {'summary': {'gross_market_value': 0}, 'positions': []},
            derivatives,
        )
        down = next(item for item in result['scenarios'] if item['underlying_shock_percent'] == -10)
        classes = {item['asset_class']: item for item in down['derivative_asset_class_pnl']}
        self.assertEqual(classes['COMMODITY_DERIVATIVES']['total_pnl'], -60000)
        self.assertEqual(classes['CURRENCY_DERIVATIVES']['total_pnl'], -24900)
        self.assertEqual(classes['INDEX_DERIVATIVES']['total_pnl'], -125000)
        self.assertEqual(down['derivatives_delta_pnl'], -209900)
        self.assertEqual(result['summary']['derivative_positions_by_asset_class'], {
            'COMMODITY_DERIVATIVES': 1,
            'CURRENCY_DERIVATIVES': 1,
            'INDEX_DERIVATIVES': 1,
        })

    def test_unsupported_commodity_options_and_interest_rate_derivatives_are_excluded(self):
        result = build_cross_asset_stress(
            {'summary': {'gross_market_value': 0}, 'positions': []},
            {'summary': {'gross_delta_notional': 0}, 'positions': [
                {
                    'trading_symbol': 'GOLD CE',
                    'underlying_type': 'COM',
                    'segment': 'MCX_FO',
                    'instrument_type': 'CE',
                    'underlying_price': 6000,
                    'exposure': {'delta_units': 10, 'gamma_units': 0},
                },
                {
                    'trading_symbol': 'GSEC FUT',
                    'underlying_type': 'IRD',
                    'segment': 'NSE_FO',
                    'instrument_type': 'FUT',
                    'underlying_price': 100,
                    'exposure': {'delta_units': 10, 'gamma_units': 0},
                },
            ]},
        )
        self.assertEqual(result['status'], 'NO_ELIGIBLE_EXPOSURES')
        self.assertEqual(result['summary']['skipped_positions'], 2)
        self.assertEqual(len(result['scenarios'][0]['derivative_asset_class_pnl']), 0)

    def test_invalid_derivative_marks_are_reported_as_skipped(self):
        result = build_cross_asset_stress(
            {'status': 'NO_ELIGIBLE_EQUITY_HOLDINGS', 'summary': {'gross_market_value': 0}, 'positions': []},
            {'status': 'PARTIAL', 'summary': {'gross_delta_notional': 0}, 'positions': [{
                'trading_symbol': 'UNKNOWN FUT',
                'underlying_price': None,
                'exposure': {'delta_units': 1},
            }]},
        )
        self.assertEqual(result['status'], 'NO_ELIGIBLE_EXPOSURES')
        self.assertEqual(result['summary']['skipped_positions'], 1)
        self.assertEqual(result['skipped_positions'][0]['instrument'], 'UNKNOWN FUT')

    def test_volatility_and_time_stress_combines_signed_vega_and_theta(self):
        derivatives = {
            'summary': {'gross_delta_notional': 999999},
            'positions': [
                {
                    'trading_symbol': 'LONG CE',
                    'instrument_type': 'CE',
                    'iv_decimal': 0.20,
                    'exposure': {'vega_provider_units': 100, 'theta_provider_units': -20, 'delta_notional': 50000},
                },
                {
                    'trading_symbol': 'SHORT PE',
                    'instrument_type': 'PE',
                    'iv_decimal': 0.05,
                    'exposure': {'vega_provider_units': -40, 'theta_provider_units': 10, 'delta_notional': -10000},
                },
                {
                    'trading_symbol': 'INDEX FUT',
                    'instrument_type': 'FUT',
                    'iv_decimal': None,
                    'exposure': {'vega_provider_units': None, 'theta_provider_units': None, 'delta_notional': 500000},
                },
            ],
        }
        result = build_cross_asset_volatility_time_stress(derivatives)
        self.assertEqual(result['status'], 'AVAILABLE')
        self.assertEqual(result['summary']['option_positions'], 2)
        self.assertEqual(result['summary']['gross_delta_denominator'], 60000)
        self.assertEqual(result['summary']['scenario_count'], 25)
        scenario = next(
            item for item in result['scenarios']
            if item['volatility_shock_points'] == 5 and item['time_decay_sessions'] == 1
        )
        self.assertEqual(scenario['vega_estimated_pnl'], 300)
        self.assertEqual(scenario['theta_estimated_pnl'], -10)
        self.assertEqual(scenario['combined_estimated_pnl'], 290)

    def test_negative_iv_scenarios_exclude_options_that_would_cross_zero(self):
        derivatives = {
            'summary': {'gross_delta_notional': 1000},
            'positions': [{
                'trading_symbol': 'LOW IV PE',
                'instrument_type': 'PE',
                'iv_decimal': 0.04,
                'exposure': {'vega_provider_units': 20, 'theta_provider_units': -5, 'delta_notional': 1000},
            }],
        }
        result = build_cross_asset_volatility_time_stress(derivatives)
        scenario = next(
            item for item in result['scenarios']
            if item['volatility_shock_points'] == -10 and item['time_decay_sessions'] == 1
        )
        self.assertEqual(scenario['eligible_option_positions'], 0)
        self.assertEqual(scenario['excluded_negative_iv_positions'], 1)
        self.assertEqual(scenario['combined_estimated_pnl'], 0)

    def test_volatility_time_stress_abstains_without_valid_option_greeks(self):
        result = build_cross_asset_volatility_time_stress({
            'positions': [{'trading_symbol': 'FUT', 'instrument_type': 'FUT', 'exposure': {}}],
        })
        self.assertEqual(result['status'], 'NO_ELIGIBLE_OPTION_GREEKS')
        self.assertEqual(result['summary']['option_positions'], 0)

from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from .portfolio_history import broker_equity_historical_var, record_broker_equity_snapshot


class BrokerPortfolioHistoryTests(SimpleTestCase):
    def test_daily_private_snapshots_build_broker_portfolio_historical_var(self):
        with TemporaryDirectory() as temporary_directory:
            with override_settings(BASE_DIR=Path(temporary_directory)):
                captured_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
                index = 0
                while index < 62:
                    if captured_at.weekday() >= 5:
                        captured_at += timedelta(days=1)
                        continue
                    price = 100 - index * 0.1
                    recorded = record_broker_equity_snapshot({
                        'status': 'AVAILABLE',
                        'positions': [{
                            'instrument_key': 'NSE_EQ|TEST123',
                            'trading_symbol': 'TEST',
                            'segment': 'NSE_EQ',
                            'quantity_units': 10,
                            'last_price': price,
                        }],
                    }, captured_at=captured_at.isoformat(), derivatives_result={
                        'positions': [{
                            'instrument_key': 'NSE_FO|TESTCE',
                            'trading_symbol': 'TEST CE',
                            'segment': 'NSE_FO',
                            'quantity_units': 2,
                            'last_price': 10 - index * 0.01,
                        }],
                    })
                    self.assertEqual(recorded['status'], 'RECORDED')
                    captured_at += timedelta(days=1)
                    index += 1

                result = broker_equity_historical_var()
                self.assertEqual(result['status'], 'AVAILABLE')
                self.assertEqual(result['snapshot_count'], 62)
                self.assertEqual(result['observations'], 61)
                self.assertEqual(result['historical_var']['confidence_levels']['95']['status'], 'AVAILABLE')
                self.assertGreater(result['historical_var']['confidence_levels']['95']['var_loss_percent'], 0)
                self.assertEqual(result['historical_var']['confidence_levels']['99']['status'], 'INSUFFICIENT_HISTORY')

    def test_historical_var_includes_currency_and_commodity_futures_with_stable_quote_units(self):
        with TemporaryDirectory() as temporary_directory:
            with override_settings(BASE_DIR=Path(temporary_directory)):
                day_one = datetime(2026, 3, 2, tzinfo=timezone.utc)
                day_two = day_one + timedelta(days=1)
                for captured_at, equity_price, gold_price, fx_price in (
                    (day_one, 100, 6000, 83),
                    (day_two, 101, 6100, 82.9),
                ):
                    recorded = record_broker_equity_snapshot({
                        'positions': [{
                            'instrument_key': 'NSE_EQ|INFY',
                            'trading_symbol': 'INFY',
                            'quantity_units': 10,
                            'last_price': equity_price,
                        }],
                    }, captured_at=captured_at.isoformat(), derivatives_result={
                        'positions': [
                            {
                                'instrument_key': 'MCX_FO|GOLD27',
                                'trading_symbol': 'GOLD FUT',
                                'segment': 'MCX_FO',
                                'underlying_type': 'COM',
                                'underlying_symbol': 'GOLD',
                                'instrument_type': 'FUT',
                                'quantity_units': 100,
                                'quantity_multiplier': 100,
                                'price_quote_unit': 'INR_PER_10_GRAMS',
                                'last_price': gold_price,
                            },
                            {
                                'instrument_key': 'NCD_FO|USDINR27',
                                'trading_symbol': 'USDINR FUT',
                                'segment': 'NCD_FO',
                                'underlying_type': 'CUR',
                                'underlying_symbol': 'USDINR',
                                'instrument_type': 'FUT',
                                'quantity_units': 3000,
                                'quantity_multiplier': 1000,
                                'price_quote_unit': 'INR_PER_USD',
                                'last_price': fx_price,
                            },
                        ],
                    })
                    self.assertEqual(recorded['status'], 'RECORDED')
                result = broker_equity_historical_var()
                self.assertEqual(result['scope'], 'CASH_EQUITY_ETF_AND_SUPPORTED_FO')
                self.assertEqual(result['observations'], 1)
                interval = result['recent_intervals'][0]
                self.assertEqual(interval['positions_marked'], 3)
                self.assertAlmostEqual(interval['gross_normalized_return_percent'], 1.1424, places=4)
                self.assertEqual(interval['asset_class_positions'], {
                    'CASH_EQUITY_ETF': 1,
                    'COMMODITY_FUTURE': 1,
                    'CURRENCY_FUTURE': 1,
                })

    def test_historical_var_excludes_commodity_contract_when_quote_unit_changes(self):
        with TemporaryDirectory() as temporary_directory:
            with override_settings(BASE_DIR=Path(temporary_directory)):
                day_one = datetime(2026, 3, 2, tzinfo=timezone.utc)
                day_two = day_one + timedelta(days=1)
                for captured_at, quote_unit in (
                    (day_one, 'INR_PER_10_GRAMS'),
                    (day_two, 'INR_PER_GRAM'),
                ):
                    record_broker_equity_snapshot(
                        {'positions': []},
                        captured_at=captured_at.isoformat(),
                        derivatives_result={'positions': [{
                            'instrument_key': 'MCX_FO|GOLD27',
                            'trading_symbol': 'GOLD FUT',
                            'segment': 'MCX_FO',
                            'underlying_type': 'COM',
                            'underlying_symbol': 'GOLD',
                            'instrument_type': 'FUT',
                            'quantity_units': 100,
                            'price_quote_unit': quote_unit,
                            'last_price': 6000,
                        }]},
                    )
                result = broker_equity_historical_var()
                self.assertEqual(result['observations'], 0)
                self.assertEqual(result['skipped_intervals'], 1)
                self.assertIn('quote unit', result['recent_history_exclusions'][0]['reason'])

    def test_historical_var_excludes_commodity_future_without_quote_unit(self):
        with TemporaryDirectory() as temporary_directory:
            with override_settings(BASE_DIR=Path(temporary_directory)):
                day_one = datetime(2026, 3, 2, tzinfo=timezone.utc)
                day_two = day_one + timedelta(days=1)
                for captured_at in (day_one, day_two):
                    record_broker_equity_snapshot(
                        {'positions': []},
                        captured_at=captured_at.isoformat(),
                        derivatives_result={'positions': [{
                            'instrument_key': 'MCX_FO|GOLD27',
                            'trading_symbol': 'GOLD FUT',
                            'segment': 'MCX_FO',
                            'underlying_type': 'COM',
                            'underlying_symbol': 'GOLD',
                            'instrument_type': 'FUT',
                            'quantity_units': 100,
                            'last_price': 6000,
                        }]},
                    )
                result = broker_equity_historical_var()
                self.assertEqual(result['observations'], 0)
                self.assertEqual(result['skipped_intervals'], 1)
                self.assertIn('quote unit is missing', result['recent_history_exclusions'][0]['reason'])

    def test_incomplete_mark_coverage_skips_interval(self):
        with TemporaryDirectory() as temporary_directory:
            with override_settings(BASE_DIR=Path(temporary_directory)):
                day_one = datetime(2026, 3, 2, tzinfo=timezone.utc)
                day_two = day_one + timedelta(days=1)
                record_broker_equity_snapshot({
                    'positions': [
                        {'instrument_key': 'NSE_EQ|A', 'trading_symbol': 'A', 'quantity_units': 10, 'last_price': 100},
                        {'instrument_key': 'NSE_EQ|B', 'trading_symbol': 'B', 'quantity_units': 10, 'last_price': 100},
                    ],
                }, captured_at=day_one.isoformat())
                record_broker_equity_snapshot({
                    'positions': [
                        {'instrument_key': 'NSE_EQ|A', 'trading_symbol': 'A', 'quantity_units': 10, 'last_price': 99},
                    ],
                }, captured_at=day_two.isoformat())
                result = broker_equity_historical_var()
                self.assertEqual(result['observations'], 0)
                self.assertEqual(result['skipped_intervals'], 1)
                self.assertEqual(result['status'], 'INSUFFICIENT_HISTORY')

import sqlite3
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory
from .local_backup import create_local_backup, restore_local_backup


class LocalBackupRestoreTests(SimpleTestCase):
    def test_backup_and_restore_round_trip_sqlite_private_data_and_media(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            database = root / 'db.sqlite3'
            private_data = root / 'private_data'
            media = root / 'media'
            private_data.mkdir()
            media.mkdir()
            (private_data / 'broker.json').write_text('original-private', encoding='utf-8')
            (media / 'evidence.png').write_bytes(b'original-media')
            (root / '.env').write_text('SECRET=keep-separate', encoding='utf-8')
            connection = sqlite3.connect(database)
            connection.execute('CREATE TABLE notes (value TEXT)')
            connection.execute('INSERT INTO notes(value) VALUES (?)', ('original-db',))
            connection.commit()
            connection.close()

            with override_settings(
                BASE_DIR=root,
                MEDIA_ROOT=media,
                DATABASES={'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': str(database)}},
            ):
                backup = create_local_backup(root / 'backups')
                self.assertEqual(backup['status'], 'CREATED')
                archive_path = Path(backup['archive'])
                self.assertEqual(archive_path.stat().st_mode & 0o777, 0o600)
                with tarfile.open(archive_path, 'r:gz') as archive:
                    names = archive.getnames()
                    self.assertIn('database.sqlite3', names)
                    self.assertIn('private_data/broker.json', names)
                    self.assertIn('media/evidence.png', names)
                    self.assertFalse(any(name.endswith('.env') for name in names))

                connection = sqlite3.connect(database)
                connection.execute('UPDATE notes SET value=?', ('modified-db',))
                connection.commit()
                connection.close()
                (private_data / 'broker.json').write_text('modified-private', encoding='utf-8')
                (media / 'evidence.png').write_bytes(b'modified-media')
                (root / '.env').write_text('SECRET=still-separate', encoding='utf-8')

                restored = restore_local_backup(
                    archive_path,
                    confirm=True,
                    safety_backup_dir=root / 'safety-backups',
                )

                connection = sqlite3.connect(database)
                value = connection.execute('SELECT value FROM notes').fetchone()[0]
                connection.close()
                self.assertEqual(value, 'original-db')
                self.assertEqual((private_data / 'broker.json').read_text(encoding='utf-8'), 'original-private')
                self.assertEqual((media / 'evidence.png').read_bytes(), b'original-media')
                self.assertEqual((root / '.env').read_text(encoding='utf-8'), 'SECRET=still-separate')
                self.assertTrue(Path(restored['safety_backup']).is_file())
                self.assertFalse(restored['env_file_restored'])

    def test_restore_requires_explicit_confirmation(self):
        with self.assertRaisesMessage(ValueError, 'Restore is destructive'):
            restore_local_backup('/not-used.tar.gz', confirm=False)

    def test_restore_rejects_path_traversal_members(self):
        with TemporaryDirectory() as temporary:
            archive_path = Path(temporary) / 'unsafe.tar.gz'
            with tarfile.open(archive_path, 'w:gz') as archive:
                info = tarfile.TarInfo('../outside.txt')
                info.size = 1
                import io
                archive.addfile(info, io.BytesIO(b'x'))
            with self.assertRaisesMessage(ValueError, 'Unsafe path'):
                restore_local_backup(archive_path, confirm=True)

    def test_restore_rejects_environment_secret_files(self):
        with TemporaryDirectory() as temporary:
            archive_path = Path(temporary) / 'env.tar.gz'
            with tarfile.open(archive_path, 'w:gz') as archive:
                info = tarfile.TarInfo('private_data/.env.production')
                info.size = 1
                import io
                archive.addfile(info, io.BytesIO(b'x'))
            with self.assertRaisesMessage(ValueError, 'Environment secret files'):
                restore_local_backup(archive_path, confirm=True)

from .portfolio import _sector_for_underlying, build_cross_asset_exposure


class CrossAssetSectorAggregationTests(SimpleTestCase):
    def test_equity_symbols_normalize_broker_suffixes(self):
        self.assertEqual(_sector_for_underlying('RELIANCE-EQ'), 'Energy')
        self.assertEqual(_sector_for_underlying('HDFCBANK-EQ'), 'Private Banks')
        self.assertEqual(_sector_for_underlying('TCS-EQ'), 'IT')
        self.assertEqual(_sector_for_underlying('M&M-EQ'), 'Auto')

    def test_index_underlyings_receive_explicit_index_buckets(self):
        self.assertEqual(_sector_for_underlying('BANKNIFTY', 'INDEX'), 'Index - Banking')
        self.assertEqual(_sector_for_underlying('NIFTY 50', 'INDEX'), 'Index - Broad Market')

    def test_unknown_underlying_is_never_guessed(self):
        self.assertEqual(_sector_for_underlying('UNKNOWNXYZ'), 'UNCLASSIFIED')
        self.assertEqual(_sector_for_underlying('GOLD', 'COM'), 'Commodities')
        self.assertEqual(_sector_for_underlying('USDINR', 'CUR'), 'Currencies')

    def test_combined_exposure_groups_cash_equity_and_derivatives_by_sector_and_asset_class(self):
        equity = {
            'status': 'AVAILABLE',
            'summary': {'gross_market_value': 1000, 'net_market_value': 1000},
            'positions': [{'trading_symbol': 'RELIANCE-EQ', 'market_value': 1000, 'sector': 'Energy'}],
        }
        derivatives = {
            'status': 'AVAILABLE',
            'summary': {'gross_delta_notional': 700, 'delta_notional': 300},
            'positions': [{
                'trading_symbol': 'RELIANCE FUT', 'underlying_symbol': 'RELIANCE',
                'underlying_type': 'EQUITY', 'exposure': {'delta_notional': 500},
            }, {
                'trading_symbol': 'BANKNIFTY FUT', 'underlying_symbol': 'BANKNIFTY',
                'underlying_type': 'INDEX', 'exposure': {'delta_notional': -200},
            }],
        }
        result = build_cross_asset_exposure(equity, derivatives)
        sectors = {item['sector']: item for item in result['sector_breakdown']}
        assets = {item['asset_class']: item for item in result['asset_class_breakdown']}
        self.assertEqual(sectors['Energy']['gross_exposure'], 1500)
        self.assertEqual(sectors['Energy']['net_exposure'], 1500)
        self.assertEqual(sectors['Index - Banking']['net_exposure'], -200)
        self.assertEqual(assets['CASH_EQUITY_ETF']['gross_exposure'], 1000)
        self.assertEqual(assets['EQUITY_DERIVATIVES']['gross_exposure'], 500)
        self.assertEqual(assets['INDEX_DERIVATIVES']['net_exposure'], -200)
        multi_asset = build_cross_asset_exposure(
            {'status': 'AVAILABLE', 'summary': {'gross_market_value': 0, 'net_market_value': 0}, 'positions': []},
            {'status': 'AVAILABLE', 'summary': {'gross_delta_notional': 180, 'delta_notional': 20}, 'positions': [
                {'trading_symbol': 'GOLD FUT', 'underlying_symbol': 'GOLD', 'underlying_type': 'COM', 'segment': 'MCX_FO', 'exposure': {'delta_notional': 100}},
                {'trading_symbol': 'USDINR FUT', 'underlying_symbol': 'USDINR', 'underlying_type': 'CUR', 'segment': 'NCD_FO', 'exposure': {'delta_notional': -80}},
            ]},
        )
        multi_assets = {item['asset_class']: item for item in multi_asset['asset_class_breakdown']}
        self.assertEqual(multi_assets['COMMODITY_DERIVATIVES']['net_exposure'], 100)
        self.assertEqual(multi_assets['CURRENCY_DERIVATIVES']['net_exposure'], -80)
        self.assertAlmostEqual(result['summary']['classified_gross_exposure_percent'], 100)


from .portfolio import build_broker_derivatives_exposure


class MultiAssetFuturesRiskTests(SimpleTestCase):
    def _provider(self, contracts, quotes):
        provider = Mock()
        provider.name = 'upstox'
        provider.option_contracts_for_keys.return_value = contracts
        provider.full_market_quotes.return_value = quotes
        provider.option_greeks.return_value = {}
        return provider

    def test_mcx_commodity_future_uses_broker_position_multiplier(self):
        key = 'MCX_FO|12345'
        now = datetime.now(timezone.utc).isoformat()
        provider = self._provider(
            {key: {'instrument_key': key, 'segment': 'MCX_FO', 'instrument_type': 'FUT', 'underlying_type': 'COM', 'underlying_symbol': 'GOLD', 'expiry': '2027-01-05'}},
            {key: {'instrument_token': key, 'last_price': 6000, 'timestamp': now}},
        )
        result = build_broker_derivatives_exposure({
            'positions': [{'instrument_token': key, 'trading_symbol': 'GOLD FUT', 'quantity': 2, 'multiplier': 100}],
            'captured_at': now,
        }, provider)
        self.assertEqual(result['status'], 'AVAILABLE')
        self.assertEqual(result['positions'][0]['quantity_units'], 200)
        self.assertEqual(result['positions'][0]['exposure']['delta_notional'], 1200000)
        self.assertEqual(result['positions'][0]['underlying_type'], 'COM')
        provider.option_greeks.assert_not_called()

    def test_currency_future_uses_broker_position_multiplier(self):
        key = 'NCD_FO|98765'
        now = datetime.now(timezone.utc).isoformat()
        provider = self._provider(
            {key: {'instrument_key': key, 'segment': 'NCD_FO', 'instrument_type': 'FUT', 'underlying_type': 'CUR', 'underlying_symbol': 'USDINR', 'expiry': '2027-01-05'}},
            {key: {'instrument_token': key, 'last_price': 83, 'timestamp': now}},
        )
        result = build_broker_derivatives_exposure({
            'positions': [{'instrument_token': key, 'trading_symbol': 'USDINR FUT', 'quantity': 3, 'multiplier': 1000}],
            'captured_at': now,
        }, provider)
        self.assertEqual(result['status'], 'AVAILABLE')
        self.assertEqual(result['positions'][0]['quantity_units'], 3000)
        self.assertEqual(result['positions'][0]['exposure']['delta_notional'], 249000)

    def test_commodity_future_without_broker_multiplier_is_excluded(self):
        key = 'MCX_FO|12345'
        provider = self._provider(
            {key: {'instrument_key': key, 'segment': 'MCX_FO', 'instrument_type': 'FUT', 'underlying_type': 'COM', 'underlying_symbol': 'GOLD'}},
            {},
        )
        result = build_broker_derivatives_exposure({
            'positions': [{'instrument_token': key, 'trading_symbol': 'GOLD FUT', 'quantity': 2}],
        }, provider)
        self.assertEqual(result['status'], 'NO_ELIGIBLE_DERIVATIVES')
        self.assertIn('multiplier', result['skipped_positions'][0]['reason'])


from datetime import date, timedelta
from decimal import Decimal
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .models import BrokerTradeFill, OptionTrade


class BrokerFillJournalReconciliationTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='broker-fill-owner', password='test-password-123', is_staff=True,
        )
        self.other_user = get_user_model().objects.create_user(
            username='broker-fill-other', password='test-password-123', is_staff=True,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.expiry = (date.today() + timedelta(days=14)).isoformat()
        self.trade = OptionTrade.objects.create(
            user=self.user,
            underlying='NIFTY',
            expiry=self.expiry,
            strike=Decimal('25000'),
            option_type='CE',
            side='BUY',
            quantity=20,
            entry_premium=Decimal('105'),
            charges=Decimal('40'),
        )

    @patch('ai_options.views.get_provider')
    def test_import_is_idempotent_and_private_to_account_owner(self, get_provider_mock):
        get_provider_mock.return_value.historical_trades.return_value = {
            'trades': [{
                'trade_id': 'UPSTOX-FILL-1',
                'trade_date': date.today().isoformat(),
                'exchange': 'NFO',
                'segment': 'FO',
                'transaction_type': 'BUY',
                'quantity': 20,
                'price': 105,
                'amount': 2100,
                'scrip_name': 'NIFTY',
                'symbol': 'NIFTY',
                'option_type': 'CE',
                'strike_price': 25000,
                'expiry': self.expiry,
                'isin': '',
                'instrument_token': 'NSE_FO|NIFTY',
            }],
            'metadata': {'page': {'page_number': 1, 'page_size': 100, 'total_records': 1, 'total_pages': 1}},
        }
        url = f'/api/options/portfolio/broker/fills/import/?start_date={date.today().isoformat()}&end_date={date.today().isoformat()}&segment=FO'
        first = self.client.post(url, {}, format='json')
        second = self.client.post(url, {}, format='json')
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.data['created'], 1)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.data['created'], 0)
        self.assertEqual(second.data['updated'], 1)
        self.assertEqual(BrokerTradeFill.objects.filter(user=self.user).count(), 1)
        other_client = APIClient()
        other_client.force_authenticate(user=self.other_user)
        other = other_client.get('/api/options/portfolio/broker/fills/')
        self.assertEqual(other.status_code, 200)
        self.assertEqual(other.data['count'], 0)

    def _fill(self, broker_id, side, quantity, price, role=''):
        return BrokerTradeFill.objects.create(
            user=self.user,
            broker_trade_id=broker_id,
            trade_date=date.today(),
            exchange='NFO',
            segment='FO',
            transaction_type=side,
            quantity=quantity,
            price=Decimal(str(price)),
            amount=Decimal(str(quantity * price)),
            scrip_name='NIFTY',
            symbol='NIFTY',
            option_type='CE',
            strike_price=Decimal('25000'),
            expiry=self.expiry,
            instrument_token='NSE_FO|NIFTY',
            journal_role=role,
        )

    def test_entry_and_exit_fills_reconcile_weighted_average_and_gross_realized_pnl(self):
        entry_one = self._fill('ENTRY-1', 'BUY', 10, 100)
        entry_two = self._fill('ENTRY-2', 'BUY', 10, 110)
        exit_fill = self._fill('EXIT-1', 'SELL', 20, 120)
        entry_response = self.client.post('/api/options/portfolio/broker/fills/link/', {
            'journal_trade_id': self.trade.id,
            'role': 'ENTRY',
            'fill_ids': [entry_one.id, entry_two.id],
        }, format='json')
        self.assertEqual(entry_response.status_code, 200)
        exit_response = self.client.post('/api/options/portfolio/broker/fills/link/', {
            'journal_trade_id': self.trade.id,
            'role': 'EXIT',
            'fill_ids': [exit_fill.id],
        }, format='json')
        self.assertEqual(exit_response.status_code, 200)
        reconciliation = exit_response.data['trade']['broker_fill_reconciliation']
        self.assertEqual(reconciliation['status'], 'FULLY_RECONCILED')
        self.assertEqual(reconciliation['entry_quantity'], 20)
        self.assertEqual(reconciliation['exit_quantity'], 20)
        self.assertEqual(reconciliation['entry_average_price'], 105)
        self.assertEqual(reconciliation['exit_average_price'], 120)
        self.assertEqual(reconciliation['gross_realized_pnl'], 300)
        self.assertEqual(reconciliation['manual_charges_allocated'], 40)
        self.assertEqual(reconciliation['net_after_manual_charges'], 260)
        self.assertEqual(reconciliation['charges_source'], 'USER_ENTERED_JOURNAL_CHARGES')

    def test_link_rejects_wrong_side_overfill_and_cross_account_fill(self):
        wrong_side = self._fill('WRONG-SIDE', 'SELL', 20, 100)
        response = self.client.post('/api/options/portfolio/broker/fills/link/', {
            'journal_trade_id': self.trade.id,
            'role': 'ENTRY',
            'fill_ids': [wrong_side.id],
        }, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIsNone(BrokerTradeFill.objects.get(id=wrong_side.id).journal_trade_id)

        entry = self._fill('ENTRY-OK', 'BUY', 20, 100)
        response = self.client.post('/api/options/portfolio/broker/fills/link/', {
            'journal_trade_id': self.trade.id,
            'role': 'ENTRY',
            'fill_ids': [entry.id],
        }, format='json')
        self.assertEqual(response.status_code, 200)

        extra = self._fill('ENTRY-EXTRA', 'BUY', 1, 100)
        response = self.client.post('/api/options/portfolio/broker/fills/link/', {
            'journal_trade_id': self.trade.id,
            'role': 'ENTRY',
            'fill_ids': [extra.id],
        }, format='json')
        self.assertEqual(response.status_code, 400)

        other_trade = OptionTrade.objects.create(
            user=self.other_user,
            underlying='NIFTY',
            expiry=self.expiry,
            strike=Decimal('25000'),
            option_type='CE',
            side='BUY',
            quantity=20,
            entry_premium=Decimal('100'),
        )
        response = self.client.post('/api/options/portfolio/broker/fills/link/', {
            'journal_trade_id': other_trade.id,
            'role': 'ENTRY',
            'fill_ids': [entry.id],
        }, format='json')
        self.assertEqual(response.status_code, 404)



class BrokerTradeChargesViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='broker-charges-owner', password='test-password-123', is_staff=True,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    @patch('ai_options.views.get_provider')
    def test_returns_validated_official_aggregate_segment_charges(self, get_provider_mock):
        get_provider_mock.return_value.historical_trade_charges.return_value = {
            'total': 123.45,
            'brokerage': 50,
            'taxes': {'gst': 9, 'stt': 20, 'stamp_duty': 2},
            'charges': {'transaction': 3, 'clearing': 0, 'ipft': None, 'others': 0, 'sebi_turnover': 0.1, 'demat_transaction': 39.35},
        }
        response = self.client.get('/api/options/portfolio/broker/trade-charges/?start_date=2026-04-01&end_date=2026-12-16&segment=FO')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['financial_year'], '2627')
        self.assertEqual(response.data['charges_breakdown']['total'], 123.45)
        self.assertEqual(response.data['charges_breakdown']['taxes']['gst'], 9)
        self.assertEqual(response.data['allocation'], 'AGGREGATE_SEGMENT_PERIOD_ONLY')
        get_provider_mock.return_value.historical_trade_charges.assert_called_once_with(
            from_date='01-04-2026',
            to_date='16-12-2026',
            segment='FO',
            financial_year='2627',
        )

    def test_rejects_date_range_crossing_financial_year(self):
        response = self.client.get('/api/options/portfolio/broker/trade-charges/?start_date=2026-03-31&end_date=2026-04-01&segment=FO')
        self.assertEqual(response.status_code, 400)

    def test_rejects_yahoo_for_account_trade_charges(self):
        response = self.client.get('/api/options/portfolio/broker/trade-charges/?provider=yahoo&start_date=2026-04-01&end_date=2026-12-16&segment=FO')
        self.assertEqual(response.status_code, 400)

    @patch('ai_options.views.get_provider')
    def test_invalid_negative_charge_is_reported_unavailable(self, get_provider_mock):
        get_provider_mock.return_value.historical_trade_charges.return_value = {
            'total': -1,
            'brokerage': 0,
            'taxes': {},
            'charges': {},
        }
        response = self.client.get('/api/options/portfolio/broker/trade-charges/?start_date=2026-04-01&end_date=2026-12-16&segment=FO')
        self.assertEqual(response.status_code, 503)



class MultiUnderlyingOptionJournalTests(TestCase):
    def setUp(self):
        from datetime import date, timedelta
        self.user = get_user_model().objects.create_user(
            username='multi-underlying-owner', password='test-password-123', is_staff=True,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.expiry = (date.today() + timedelta(days=14)).isoformat()

    def test_journal_accepts_non_nifty_equity_option_underlying(self):
        response = self.client.post('/api/options/journal/', {
            'underlying': 'RELIANCE',
            'expiry': self.expiry,
            'strike': '1500',
            'option_type': 'CE',
            'side': 'BUY',
            'quantity': 250,
            'entry_premium': '32.5',
            'charges': '12',
        }, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['underlying'], 'RELIANCE')

    def test_journal_rejects_invalid_underlying_symbol(self):
        response = self.client.post('/api/options/journal/', {
            'underlying': 'NIFTY;DROP',
            'expiry': self.expiry,
            'strike': '25000',
            'option_type': 'CE',
            'side': 'BUY',
            'quantity': 25,
            'entry_premium': '100',
            'charges': '0',
        }, format='json')
        self.assertEqual(response.status_code, 400)

    def test_non_nifty_option_fills_can_link_to_matching_journal_trade(self):
        from decimal import Decimal
        from .models import BrokerTradeFill, OptionTrade
        trade = OptionTrade.objects.create(
            user=self.user,
            underlying='RELIANCE',
            expiry=self.expiry,
            strike=Decimal('1500'),
            option_type='CE',
            side='BUY',
            quantity=250,
            entry_premium=Decimal('32.5'),
        )
        fill = BrokerTradeFill.objects.create(
            user=self.user,
            broker_trade_id='RELIANCE-ENTRY-1',
            trade_date=date.today(),
            exchange='NFO',
            segment='FO',
            transaction_type='BUY',
            quantity=250,
            price=Decimal('32.5'),
            scrip_name='RELIANCE',
            symbol='RELIANCE',
            option_type='CE',
            strike_price=Decimal('1500'),
            expiry=self.expiry,
            instrument_token='NSE_FO|RELIANCE',
        )
        response = self.client.post('/api/options/portfolio/broker/fills/link/', {
            'journal_trade_id': trade.id,
            'role': 'ENTRY',
            'fill_ids': [fill.id],
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['trade']['underlying'], 'RELIANCE')
        self.assertEqual(response.data['trade']['broker_fill_reconciliation']['entry_quantity'], 250)

    def test_linked_paper_signal_must_match_journal_underlying(self):
        from .models import PaperSignal
        signal = PaperSignal.objects.create(
            user=self.user,
            provider='upstox',
            interval='15min',
            signal='CE',
            underlying='NIFTY',
            reference_spot='25000',
        )
        response = self.client.post('/api/options/journal/', {
            'underlying': 'RELIANCE',
            'expiry': self.expiry,
            'strike': '1500',
            'option_type': 'CE',
            'side': 'BUY',
            'quantity': 250,
            'entry_premium': '32.5',
            'charges': '0',
            'paper_signal_id': signal.id,
        }, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('same underlying', response.data['detail'])



class CalendarDiagonalStrategyTests(TestCase):
    def test_calendar_strategy_uses_intrinsic_for_expired_leg_and_bsm_for_live_leg(self):
        from datetime import date, timedelta
        valuation = date.today()
        near_expiry = valuation + timedelta(days=4)
        far_expiry = valuation + timedelta(days=34)
        target = near_expiry
        result = calendar_diagonal_strategy_payoff(
            legs=[
                {
                    'expiry': near_expiry.isoformat(),
                    'option_type': 'CE',
                    'side': 'SELL',
                    'strike': 25000,
                    'entry_premium': 100,
                    'quantity': 25,
                    'implied_volatility_percent': 20,
                },
                {
                    'expiry': far_expiry.isoformat(),
                    'option_type': 'CE',
                    'side': 'BUY',
                    'strike': 25000,
                    'entry_premium': 200,
                    'quantity': 25,
                    'implied_volatility_percent': 22,
                },
            ],
            spot_scenarios=[26000, 24000, 25000],
            target_date=target.isoformat(),
            risk_free_rate_percent=7,
            charges=25,
            valuation_date=valuation.isoformat(),
        )
        self.assertEqual(result['status'], 'AVAILABLE')
        self.assertEqual([row['spot'] for row in result['scenarios']], [24000, 25000, 26000])
        middle = result['scenarios'][1]
        self.assertEqual(middle['legs'][0]['valuation_method'], 'INTRINSIC_AT_EXPIRY')
        self.assertEqual(middle['legs'][1]['valuation_method'], 'BLACK_SCHOLES_MARK_TO_MODEL')
        self.assertEqual(middle['legs'][1]['remaining_days'], 30)
        self.assertEqual(middle['charges'], 25)
        self.assertEqual(middle['net_pnl_after_supplied_charges'], middle['gross_pnl'] - 25)

    def test_calendar_strategy_rejects_target_after_all_expiries(self):
        from datetime import date, timedelta
        valuation = date.today()
        expiry = valuation + timedelta(days=5)
        with self.assertRaisesMessage(ValueError, 'Target date cannot be later than every option expiry'):
            calendar_diagonal_strategy_payoff(
                legs=[
                    {'expiry': expiry.isoformat(), 'option_type': 'CE', 'side': 'BUY', 'strike': 25000, 'entry_premium': 100, 'quantity': 25, 'implied_volatility_percent': 20},
                    {'expiry': expiry.isoformat(), 'option_type': 'PE', 'side': 'SELL', 'strike': 25000, 'entry_premium': 100, 'quantity': 25, 'implied_volatility_percent': 20},
                ],
                spot_scenarios=[24000, 25000, 26000],
                target_date=(expiry + timedelta(days=1)).isoformat(),
                valuation_date=valuation.isoformat(),
            )

    def test_calendar_strategy_rejects_missing_or_invalid_iv(self):
        from datetime import date, timedelta
        valuation = date.today()
        expiry = valuation + timedelta(days=5)
        with self.assertRaisesMessage(ValueError, 'implied volatility must be greater than 0'):
            calendar_diagonal_strategy_payoff(
                legs=[
                    {'expiry': expiry.isoformat(), 'option_type': 'CE', 'side': 'BUY', 'strike': 25000, 'entry_premium': 100, 'quantity': 25, 'implied_volatility_percent': 0},
                    {'expiry': expiry.isoformat(), 'option_type': 'PE', 'side': 'SELL', 'strike': 25000, 'entry_premium': 100, 'quantity': 25, 'implied_volatility_percent': 20},
                ],
                spot_scenarios=[24000, 25000, 26000],
                target_date=(valuation + timedelta(days=2)).isoformat(),
                valuation_date=valuation.isoformat(),
            )

    def test_calendar_diagonal_endpoint_returns_scenario_surface(self):
        from datetime import date, timedelta
        valuation = date.today()
        near_expiry = valuation + timedelta(days=4)
        far_expiry = valuation + timedelta(days=34)
        response = APIClient().post('/api/options/strategy/calendar-diagonal/', {
            'target_date': near_expiry.isoformat(),
            'risk_free_rate_percent': 7,
            'charges': 0,
            'spot_scenarios': [24000, 25000, 26000],
            'legs': [
                {'expiry': near_expiry.isoformat(), 'option_type': 'CE', 'side': 'SELL', 'strike': 25000, 'entry_premium': 100, 'quantity': 25, 'implied_volatility_percent': 20},
                {'expiry': far_expiry.isoformat(), 'option_type': 'CE', 'side': 'BUY', 'strike': 25000, 'entry_premium': 200, 'quantity': 25, 'implied_volatility_percent': 22},
            ],
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['scenario_count'], 3)
        self.assertEqual(response.data['scenarios'][1]['legs'][0]['valuation_method'], 'INTRINSIC_AT_EXPIRY')



class EquityOptionStrategyTests(SimpleTestCase):
    def test_covered_call_has_capped_upside_and_defined_stock_downside(self):
        legs = [
            {'type': 'EQ', 'side': 'BUY', 'premium': 100, 'quantity': 100},
            {'type': 'CE', 'side': 'SELL', 'strike': 110, 'premium': 5, 'quantity': 100},
        ]
        self.assertEqual(strategy_payoff(legs, 110), 1500)
        self.assertEqual(strategy_payoff(legs, 150), 1500)
        self.assertEqual(strategy_payoff(legs, 0), -9500)
        risk = strategy_risk_profile(legs)
        self.assertFalse(risk['max_profit_unlimited'])
        self.assertFalse(risk['max_loss_unlimited'])
        self.assertEqual(risk['maximum_profit'], 1500)
        self.assertEqual(risk['maximum_loss'], 9500)
        self.assertEqual(risk['breakeven_points'], [95.0])

    def test_protective_put_has_defined_downside_and_unlimited_equity_upside(self):
        legs = [
            {'type': 'EQ', 'side': 'BUY', 'premium': 100, 'quantity': 100},
            {'type': 'PE', 'side': 'BUY', 'strike': 95, 'premium': 3, 'quantity': 100},
        ]
        self.assertEqual(strategy_payoff(legs, 0), -800)
        self.assertEqual(strategy_payoff(legs, 95), -800)
        risk = strategy_risk_profile(legs)
        self.assertTrue(risk['max_profit_unlimited'])
        self.assertFalse(risk['max_loss_unlimited'])
        self.assertEqual(risk['maximum_loss'], 800)
        self.assertEqual(risk['breakeven_points'], [103.0])

    def test_equity_leg_requires_positive_stock_entry_price(self):
        with self.assertRaisesMessage(ValueError, 'positive stock entry price'):
            strategy_payoff([
                {'type': 'EQ', 'side': 'BUY', 'premium': 0, 'quantity': 100},
                {'type': 'PE', 'side': 'BUY', 'strike': 95, 'premium': 3, 'quantity': 100},
            ], 100)

