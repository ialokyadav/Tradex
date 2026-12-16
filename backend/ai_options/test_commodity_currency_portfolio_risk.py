from datetime import datetime, timezone

from django.test import SimpleTestCase

from .portfolio import build_broker_derivatives_exposure, build_cross_asset_stress_scenarios


class FakeUpstoxPortfolioProvider:
    name = 'upstox'

    def __init__(self, contracts, prices):
        self.contracts = contracts
        self.prices = prices
        self.option_greeks_called = False

    def margin_instruments_for_keys(self, keys):
        return {key: self.contracts[key] for key in keys if key in self.contracts}

    def option_greeks(self, keys):
        self.option_greeks_called = True
        return {}

    def full_market_quotes(self, keys):
        timestamp = datetime.now(timezone.utc).isoformat()
        return {
            key: {
                'instrument_token': key,
                'timestamp': timestamp,
                'last_price': self.prices[key],
            }
            for key in keys
            if key in self.prices
        }


class CommodityCurrencyPortfolioRiskTests(SimpleTestCase):
    def test_mc_and_currency_futures_are_included_with_unit_delta(self):
        contracts = {
            'MCX_FO|GOLDM': {
                'instrument_key': 'MCX_FO|GOLDM',
                'trading_symbol': 'GOLDM FUT',
                'segment': 'MCX_FO',
                'instrument_type': 'FUT',
                'underlying_type': 'COMMODITY',
                'underlying_symbol': 'GOLD',
                'underlying_key': '',
                'expiry': '2027-01-05',
                'strike_price': None,
            },
            'NCD_FO|USDINR': {
                'instrument_key': 'NCD_FO|USDINR',
                'trading_symbol': 'USDINR FUT',
                'segment': 'NCD_FO',
                'instrument_type': 'FUT',
                'underlying_type': 'CURRENCY',
                'underlying_symbol': 'USDINR',
                'underlying_key': '',
                'expiry': '2027-01-27',
                'strike_price': None,
            },
        }
        provider = FakeUpstoxPortfolioProvider(
            contracts,
            {'MCX_FO|GOLDM': 70000, 'NCD_FO|USDINR': 83.5},
        )
        snapshot = {
            'captured_at': '2026-12-16T10:00:00+05:30',
            'positions': [
                {'instrument_token': 'MCX_FO|GOLDM', 'trading_symbol': 'GOLDM FUT', 'quantity': 100},
                {'instrument_token': 'NCD_FO|USDINR', 'trading_symbol': 'USDINR FUT', 'quantity': -1000},
            ],
        }
        result = build_broker_derivatives_exposure(snapshot, provider)
        self.assertEqual(result['status'], 'AVAILABLE')
        self.assertEqual(result['summary']['position_count'], 2)
        gold = next(item for item in result['positions'] if item['segment'] == 'MCX_FO')
        fx = next(item for item in result['positions'] if item['segment'] == 'NCD_FO')
        self.assertEqual(gold['exposure']['delta_notional'], 7000000.0)
        self.assertEqual(fx['exposure']['delta_notional'], -83500.0)
        self.assertEqual(gold['underlying_type'], 'COMMODITY')
        self.assertEqual(gold['history_symbol'], 'GOLDM FUT')
        self.assertEqual(fx['underlying_type'], 'CURRENCY')
        self.assertFalse(provider.option_greeks_called)

    def test_commodity_and_currency_options_are_excluded_without_validated_greeks(self):
        contracts = {
            'MCX_FO|GOLDM_CE': {
                'instrument_key': 'MCX_FO|GOLDM_CE',
                'trading_symbol': 'GOLDM CE',
                'segment': 'MCX_FO',
                'instrument_type': 'CE',
                'underlying_type': 'COMMODITY',
                'underlying_symbol': 'GOLD',
            },
        }
        provider = FakeUpstoxPortfolioProvider(contracts, {'MCX_FO|GOLDM_CE': 100})
        result = build_broker_derivatives_exposure({
            'positions': [{'instrument_token': 'MCX_FO|GOLDM_CE', 'trading_symbol': 'GOLDM CE', 'quantity': 100}],
        }, provider)
        self.assertEqual(result['status'], 'NO_ELIGIBLE_DERIVATIVES')
        self.assertFalse(provider.option_greeks_called)
        self.assertIn('excluded until broker Greeks are validated', result['skipped_positions'][0]['reason'])

    def test_commodity_and_fx_stress_scenarios_use_segment_specific_shocks(self):
        equity = {'positions': [], 'summary': {'gross_market_value': 0}}
        derivatives = {
            'positions': [
                {'segment': 'MCX_FO', 'underlying_type': 'COMMODITY', 'underlying_symbol': 'GOLD',
                 'exposure': {'delta_notional': 100000}},
                {'segment': 'NCD_FO', 'underlying_type': 'CURRENCY', 'underlying_symbol': 'USDINR',
                 'exposure': {'delta_notional': 100000}},
            ],
            'summary': {'gross_delta_notional': 200000},
        }
        result = build_cross_asset_stress_scenarios(equity, derivatives)
        commodity = next(item for item in result['scenarios'] if item['id'] == 'commodity_selloff_10')
        fx_down = next(item for item in result['scenarios'] if item['id'] == 'currency_shock_down_3')
        fx_up = next(item for item in result['scenarios'] if item['id'] == 'currency_shock_up_3')
        self.assertEqual(commodity['derivatives_delta_pnl'], -12000.0)
        self.assertEqual(fx_down['derivatives_delta_pnl'], -5000.0)
        self.assertEqual(fx_up['derivatives_delta_pnl'], 1000.0)
