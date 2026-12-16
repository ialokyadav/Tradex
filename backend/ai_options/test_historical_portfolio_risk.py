from django.test import SimpleTestCase

from .portfolio import build_historical_portfolio_risk


class HistoricalPortfolioRiskTests(SimpleTestCase):
    def make_series(self, count=100):
        return {
            f'2026-01-{(index % 28) + 1:02d}T00:{index // 28:02d}:00': 0.001
            for index in range(count)
        }

    def test_calculates_empirical_var_and_expected_shortfall(self):
        dates = [f'day-{index:03d}' for index in range(100)]
        series = {day: (0.001 if index < 95 else -0.05) for index, day in enumerate(dates)}
        result = build_historical_portfolio_risk(
            {'RELIANCE': 100000},
            {'RELIANCE': series},
            min_observations=60,
        )
        self.assertEqual(result['status'], 'AVAILABLE')
        self.assertEqual(result['observations'], 100)
        self.assertGreater(result['risk']['95']['var_1d'], 0)
        self.assertEqual(result['risk']['95']['expected_shortfall_1d'], 5000.0)
        self.assertGreater(result['risk']['99']['var_1d'], 0)

    def test_refuses_partial_portfolio_coverage(self):
        result = build_historical_portfolio_risk(
            {'RELIANCE': 100000, 'INFY': 50000},
            {'RELIANCE': {'day-1': 0.01}},
            min_observations=1,
        )
        self.assertEqual(result['status'], 'INCOMPLETE_COVERAGE')
        self.assertEqual(result['missing_symbols'], ['INFY'])
        self.assertEqual(result['risk'], {})

    def test_refuses_insufficient_aligned_history(self):
        result = build_historical_portfolio_risk(
            {'RELIANCE': 100000},
            {'RELIANCE': {'day-1': -0.01, 'day-2': 0.02}},
            min_observations=60,
        )
        self.assertEqual(result['status'], 'INSUFFICIENT_HISTORY')
        self.assertEqual(result['observations'], 2)
        self.assertEqual(result['risk'], {})

    def test_signed_short_exposure_benefits_from_price_decline(self):
        result = build_historical_portfolio_risk(
            {'SHORT_POSITION': -10000},
            {'SHORT_POSITION': {'day-1': -0.10, 'day-2': -0.05, 'day-3': 0.01}},
            min_observations=3,
        )
        self.assertEqual(result['status'], 'AVAILABLE')
        self.assertGreater(result['average_daily_pnl'], 0)

    def test_invalid_non_finite_history_is_rejected(self):
        result = build_historical_portfolio_risk(
            {'RELIANCE': 100000},
            {'RELIANCE': {'day-1': 0.01, 'day-2': float('nan')}},
            min_observations=1,
        )
        self.assertEqual(result['status'], 'INVALID_HISTORY')
        self.assertEqual(result['risk'], {})

    def test_empty_exposure_returns_unavailable(self):
        result = build_historical_portfolio_risk({}, {})
        self.assertEqual(result['status'], 'NO_ELIGIBLE_EXPOSURES')
