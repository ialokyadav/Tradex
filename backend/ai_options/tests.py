from django.test import SimpleTestCase
from .analytics import option_analytics, strategy_payoff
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
        self.assertGreater(result['gamma'], 0)
        self.assertGreater(result['vega_per_1pct_iv'], 0)
    def test_position_size_respects_risk_and_lot(self):
        result = calculate_position_risk(100000, 1, 100, 75, 25)
        self.assertEqual(result['quantity_units'] % 25, 0)
        self.assertLessEqual(result['max_loss_at_stop'], 1000)
    def test_daily_loss_limit_blocks_new_risk(self):
        result = calculate_position_risk(100000, 1, 100, 75, 25, daily_pnl=-5000, max_daily_loss=5000)
        self.assertEqual(result['quantity_units'], 0)
