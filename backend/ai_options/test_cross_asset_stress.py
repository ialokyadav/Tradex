from django.test import SimpleTestCase

from .portfolio import build_cross_asset_stress_scenarios


class CrossAssetStressScenarioTests(SimpleTestCase):
    def setUp(self):
        self.equity = {
            'status': 'AVAILABLE',
            'summary': {'gross_market_value': 15000},
            'positions': [
                {'trading_symbol': 'SBIN', 'market_value': 10000, 'sector': 'PSU Banks'},
                {'trading_symbol': 'INFY', 'market_value': 5000, 'sector': 'IT'},
                {'trading_symbol': 'SHORT', 'market_value': -1000, 'sector': 'UNCLASSIFIED'},
            ],
        }
        self.derivatives = {
            'status': 'AVAILABLE',
            'summary': {'gross_delta_notional': 30000},
            'positions': [
                {'trading_symbol': 'BANKNIFTY FUT', 'underlying_symbol': 'BANKNIFTY',
                 'exposure': {'delta_notional': 20000}},
                {'trading_symbol': 'RELIANCE CE', 'underlying_symbol': 'RELIANCE',
                 'exposure': {'delta_notional': 10000}},
            ],
        }

    def test_broad_selloff_combines_cash_and_derivative_delta_pnl(self):
        result = build_cross_asset_stress_scenarios(self.equity, self.derivatives)
        scenario = next(item for item in result['scenarios'] if item['id'] == 'broad_selloff_5')
        self.assertEqual(scenario['cash_equity_pnl'], -700.0)
        self.assertEqual(scenario['derivatives_delta_pnl'], -1500.0)
        self.assertEqual(scenario['estimated_pnl'], -2200.0)

    def test_sector_stress_applies_bank_shock_to_bank_equity_and_index(self):
        result = build_cross_asset_stress_scenarios(self.equity, self.derivatives)
        scenario = next(item for item in result['scenarios'] if item['id'] == 'banking_sector_stress')
        self.assertEqual(scenario['cash_equity_pnl'], -790.0)
        self.assertEqual(scenario['derivatives_delta_pnl'], -1800.0)
        self.assertEqual(scenario['estimated_pnl'], -2590.0)

    def test_short_cash_position_benefits_from_market_decline(self):
        result = build_cross_asset_stress_scenarios(self.equity, self.derivatives)
        scenario = next(item for item in result['scenarios'] if item['id'] == 'broad_selloff_5')
        short = next(item for item in scenario['sector_contributions'] if item['sector'] == 'UNCLASSIFIED')
        self.assertEqual(short['estimated_pnl'], 50.0)

    def test_no_positions_returns_explicit_unavailable_status(self):
        result = build_cross_asset_stress_scenarios(
            {'positions': [], 'summary': {}},
            {'positions': [], 'summary': {}},
        )
        self.assertEqual(result['status'], 'NO_ELIGIBLE_EXPOSURES')
        self.assertIsNone(result['worst_scenario'])
        self.assertIsNone(result['best_scenario'])

    def test_malformed_exposures_are_not_counted(self):
        result = build_cross_asset_stress_scenarios(
            {'positions': [{'market_value': 'NaN', 'sector': 'IT'}], 'summary': {}},
            {'positions': [{'exposure': {'delta_notional': 'invalid'}}], 'summary': {}},
        )
        scenario = result['scenarios'][0]
        self.assertEqual(scenario['coverage']['cash_equity_positions'], 0)
        self.assertEqual(scenario['coverage']['derivative_positions'], 0)
        self.assertEqual(scenario['estimated_pnl'], 0.0)
