from django.test import SimpleTestCase

from .portfolio import build_broker_stress_coverage


class BrokerStressCoverageTests(SimpleTestCase):
    def setUp(self):
        self.stress = {
            'status': 'AVAILABLE',
            'scenarios': [
                {'id': 'selloff', 'name': 'Broad selloff', 'estimated_pnl': -7500},
                {'id': 'rally', 'name': 'Relief rally', 'estimated_pnl': 2500},
                {'id': 'severe', 'name': 'Severe selloff', 'estimated_pnl': -12500},
            ],
        }
        self.funds = {
            'status': 'AVAILABLE',
            'available_to_trade': {'available_to_trade_total': 10000},
        }

    def test_compares_stress_losses_with_actual_available_to_trade(self):
        result = build_broker_stress_coverage(self.stress, self.funds)
        self.assertEqual(result['status'], 'AVAILABLE')
        self.assertEqual(result['available_to_trade'], 10000.0)
        self.assertEqual(result['worst_scenario']['id'], 'severe')
        self.assertEqual(result['worst_scenario']['indicative_remaining_buffer'], -2500.0)
        severe = next(item for item in result['scenarios'] if item['id'] == 'severe')
        self.assertEqual(severe['status'], 'EXCEEDS_AVAILABLE_TO_TRADE')
        self.assertEqual(severe['loss_to_available_percent'], 125.0)

    def test_profit_scenario_has_no_stress_loss(self):
        result = build_broker_stress_coverage(self.stress, self.funds)
        rally = next(item for item in result['scenarios'] if item['id'] == 'rally')
        self.assertEqual(rally['stress_loss'], 0.0)
        self.assertEqual(rally['status'], 'WITHIN_AVAILABLE_TO_TRADE')
        self.assertIsNone(rally['available_to_trade_coverage_percent'])

    def test_incomplete_funds_withholds_coverage(self):
        result = build_broker_stress_coverage(
            self.stress,
            {'status': 'INCOMPLETE', 'detail': 'Missing available funds.'},
        )
        self.assertEqual(result['status'], 'FUNDS_UNAVAILABLE')
        self.assertEqual(result['scenarios'], [])

    def test_invalid_available_funds_withholds_coverage(self):
        result = build_broker_stress_coverage(
            self.stress,
            {'status': 'AVAILABLE', 'available_to_trade': {'available_to_trade_total': float('nan')}},
        )
        self.assertEqual(result['status'], 'FUNDS_UNAVAILABLE')

    def test_no_eligible_positions_does_not_show_zero_risk_coverage(self):
        result = build_broker_stress_coverage(
            {'status': 'NO_ELIGIBLE_EXPOSURES', 'scenarios': [{'id': 'empty', 'estimated_pnl': 0}]},
            self.funds,
        )
        self.assertEqual(result['status'], 'NO_ELIGIBLE_EXPOSURES')
        self.assertEqual(result['scenarios'], [])

    def test_no_stress_scenarios_returns_explicit_status(self):
        result = build_broker_stress_coverage(
            {'status': 'AVAILABLE', 'scenarios': []},
            self.funds,
        )
        self.assertEqual(result['status'], 'NO_STRESS_SCENARIOS')
        self.assertEqual(result['available_to_trade'], 10000.0)
