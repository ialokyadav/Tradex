from django.test import SimpleTestCase
from django.core.cache import cache
from unittest.mock import patch

from .engine import analyze_market_structure, backtest_order_block_retests, calculate_indicators, normalize_candles


def sample_candles():
    closes = [
        100, 101, 102, 104, 103, 101, 99, 97, 96, 98, 100, 102, 105, 109,
        112, 110, 107, 104, 101, 98, 96, 94, 96, 99, 103, 108, 114, 118,
        116, 112, 108, 104, 100, 97, 95, 98, 102, 107, 113, 120, 124, 121,
        117, 112, 106, 101, 97, 94, 98, 103, 109, 116, 122, 127, 124, 119,
        113, 107, 102, 98, 95, 99, 105, 112, 120, 128, 132, 127, 121, 114,
        108, 103, 99, 96, 101, 108, 116, 125, 134, 140, 136, 129, 121, 114,
    ]
    rows = []
    for index, close in enumerate(closes):
        open_price = close - (1.5 if index % 3 else -1.2)
        rows.append({
            "time": index, "open": open_price, "high": max(open_price, close) + 1.0,
            "low": min(open_price, close) - 1.0, "close": close, "volume": 1000 + index * 10,
        })
    return rows


class CandleValidationTests(SimpleTestCase):
    def test_invalid_and_duplicate_candles_are_rejected_not_filled(self):
        candles = sample_candles()
        candles += [dict(candles[-1]), {"time": 999, "open": 10, "high": 8, "low": 9, "close": 10, "volume": 1}]
        valid, rejected = normalize_candles(candles)
        self.assertEqual(len(valid), len(sample_candles()))
        self.assertEqual(rejected, 2)

    def test_indicator_output_is_finite(self):
        valid, _ = normalize_candles(sample_candles())
        indicators = calculate_indicators(valid)
        self.assertGreater(indicators["atr"], 0)
        self.assertGreaterEqual(indicators["rsi_14"], 0)
        self.assertLessEqual(indicators["rsi_14"], 100)
        self.assertIn("macd_histogram", indicators)

    def test_analysis_reports_lifecycle_and_never_calls_score_probability(self):
        result = analyze_market_structure(sample_candles())
        self.assertIn(result["summary"]["bias"], ("bullish", "bearish", "neutral"))
        self.assertIn("setup_score", result["summary"])
        self.assertNotIn("probability", result["summary"])
        for zone in result["order_blocks"]:
            self.assertIn(zone["status"], ("fresh", "mitigated", "invalidated"))
        self.assertIn("liquidity_levels", result)

    def test_short_history_returns_empty_analysis_without_crashing(self):
        result = analyze_market_structure(sample_candles()[:10])
        self.assertEqual(result["summary"]["trend"], "unknown")
        self.assertEqual(result["order_blocks"], [])

    def test_backtest_returns_research_metrics(self):
        result = backtest_order_block_retests(sample_candles(), reward_risk=2, max_hold=10)
        self.assertIn("win_rate", result["summary"])
        self.assertIn("expectancy_r", result["summary"])
        self.assertIn("limitations", result)


class ProviderAdapterTests(SimpleTestCase):
    class StubProvider:
        name = "yahoo"

        def __init__(self):
            self.requested = []

        def candles(self, symbol, interval, outputsize):
            self.requested.append((symbol, interval, outputsize))
            return sample_candles()

    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    def test_smc_uses_selected_tradex_provider_and_never_creates_sample_data(self):
        from .services import analyze_symbol

        provider = self.StubProvider()
        with patch("smc.services.get_provider", return_value=provider) as selected:
            result = analyze_symbol("SBIN", "yahoo", "15min", 180)

        selected.assert_called_once_with("yahoo")
        self.assertEqual(provider.requested, [("SBIN", "15min", 180)])
        self.assertEqual(result["provider"], "yahoo")
        self.assertEqual(result["symbol"], "SBIN")
        self.assertGreater(result["candle_count"], 0)
