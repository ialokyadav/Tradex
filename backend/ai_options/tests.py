from django.test import SimpleTestCase
from .analytics import option_analytics, strategy_payoff
from .greeks import black_scholes_greeks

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
