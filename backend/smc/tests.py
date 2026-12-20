from django.test import SimpleTestCase, TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from math import isfinite
import os
from io import BytesIO
from decimal import Decimal
from django.core.cache import cache
from unittest.mock import patch
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from .engine import (
    _dealing_range, _equal_liquidity_pools, _session_liquidity, analyze_market_structure,
    backtest_order_block_retests, walk_forward_backtest_order_blocks, rolling_walk_forward_backtest_order_blocks, calculate_indicators, normalize_candles,
)
from .services import scan_market
from .models import SMCReview, SMCReviewEvidence, SavedSMCScan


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


class PredictiveZoneTests(SimpleTestCase):
    def test_price_zone_clustering_uses_confirmed_pivots_and_returns_ranked_zones(self):
        from .engine import _cluster_price_zones
        pivots = [
            {"price": 100.0, "time": "a"},
            {"price": 100.1, "time": "b"},
            {"price": 105.0, "time": "c"},
        ]
        zones = _cluster_price_zones(pivots, "support", 101.0, 2.0)
        self.assertTrue(zones)
        self.assertEqual(zones[0]["touches"], 2)
        self.assertEqual(zones[0]["side"], "support")
        self.assertIn(zones[0]["status"], ("near", "active"))

    def test_early_warning_never_claims_probability_or_confirmation(self):
        from .engine import _early_warning, _true_ranges
        rows, _ = normalize_candles(sample_candles())
        result = _early_warning(rows, "range", "neutral", [], [], 2.0, _true_ranges(rows))
        self.assertIsNone(result["probability"])
        self.assertFalse(result["confirmed"])
        self.assertIn("confirmation_required", result)


class WalkForwardBacktestTests(SimpleTestCase):
    def test_holdout_is_chronological_and_test_signals_start_at_split(self):
        rows = sample_candles()
        with patch("smc.engine.normalize_candles", return_value=(rows, 0)), \
             patch("smc.engine.backtest_order_block_retests", side_effect=[
                 {"summary": {"trades": 1}}, {"summary": {"trades": 2}}
             ]) as backtest:
            result = walk_forward_backtest_order_blocks(rows, train_fraction=0.7)
        split = int(len(rows) * 0.7)
        self.assertEqual(result["split_index"], split)
        self.assertEqual(result["train_candles"], split)
        self.assertEqual(result["test_candles"], len(rows) - split)
        self.assertEqual(backtest.call_args_list[0].args[0], rows[:split])
        self.assertEqual(backtest.call_args_list[1].args[0], rows)
        self.assertEqual(backtest.call_args_list[1].kwargs["signal_start_index"], split)
        self.assertEqual(result["test"]["summary"]["trades"], 2)

    def test_holdout_rejects_invalid_train_fraction(self):
        rows = sample_candles()
        with patch("smc.engine.normalize_candles", return_value=(rows, 0)):
            with self.assertRaises(ValueError):
                walk_forward_backtest_order_blocks(rows, train_fraction=0.4)


    def test_walk_forward_api_mode_is_available_and_forwards_split(self):
        client = APIClient()
        with patch("smc.views.walk_forward_backtest_symbol", return_value={
            "symbol": "SBIN", "train": {"summary": {"trades": 2}},
            "test": {"summary": {"trades": 1}}, "split_index": 210,
        }) as backtest_mock:
            response = client.get(
                "/api/smc/backtest/SBIN/?walk_forward=1&train_fraction=0.7&provider=yahoo&interval=15min"
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["split_index"], 210)
        self.assertEqual(backtest_mock.call_args.args[0], "SBIN")
        self.assertEqual(backtest_mock.call_args.args[4], 0.7)


class RollingWalkForwardBacktestTests(SimpleTestCase):
    def test_folds_are_chronological_non_overlapping_and_bound_trade_horizons(self):
        rows = []
        for index in range(120):
            close = 100 + index * 0.1
            rows.append({
                "time": index, "open": close, "high": close + 1,
                "low": close - 1, "close": close, "volume": 1000,
            })
        with patch("smc.engine.normalize_candles", return_value=(rows, 0)), \
             patch("smc.engine.backtest_order_block_retests", side_effect=[
                 {"trades": [{"outcome": "win", "net_r_multiple": 2.0}]},
                 {"trades": [{"outcome": "loss", "net_r_multiple": -1.0}]},
                 {"trades": [{"outcome": "win", "net_r_multiple": 2.0}]},
             ]) as backtest:
            result = rolling_walk_forward_backtest_order_blocks(rows, initial_train_fraction=0.5, folds=3)
        self.assertEqual(result["fold_count"], 3)
        self.assertEqual(result["aggregate"]["trades"], 3)
        self.assertEqual(result["aggregate"]["net_expectancy_r"], 1.0)
        calls = backtest.call_args_list
        self.assertEqual([call.kwargs["signal_start_index"] for call in calls], [60, 80, 100])
        self.assertEqual([call.kwargs["signal_end_index"] for call in calls], [80, 100, 120])
        self.assertEqual([call.kwargs["evaluation_end_index"] for call in calls], [80, 100, 120])

    def test_invalid_fold_configuration_is_rejected(self):
        rows = sample_candles() * 2
        rows = [dict(row, time=index) for index, row in enumerate(rows)]
        with patch("smc.engine.normalize_candles", return_value=(rows, 0)):
            with self.assertRaises(ValueError):
                rolling_walk_forward_backtest_order_blocks(rows, folds=1)


class RollingWalkForwardAPITests(SimpleTestCase):
    def test_rolling_validation_endpoint_forwards_fold_settings(self):
        client = APIClient()
        with patch("smc.views.rolling_walk_forward_backtest_symbol", return_value={
            "symbol": "NIFTY", "fold_count": 3, "aggregate": {"trades": 5},
        }) as backtest_mock:
            response = client.get(
                "/api/smc/backtest/NIFTY/?rolling_walk_forward=1&initial_train_fraction=0.5&folds=3&provider=yahoo"
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["fold_count"], 3)
        self.assertEqual(backtest_mock.call_args.args[0], "NIFTY")
        self.assertEqual(backtest_mock.call_args.args[4], 0.5)
        self.assertEqual(backtest_mock.call_args.args[5], 3)


class MultiTimeframeConfluenceTests(SimpleTestCase):
    def test_higher_timeframes_receive_more_weight_than_intraday_noise(self):
        from .services import _aggregate_timeframe_confluence
        result = _aggregate_timeframe_confluence([
            {"interval": "5min", "bias": "bearish", "score": 100},
            {"interval": "1day", "bias": "bullish", "score": 80},
            {"interval": "4h", "bias": "bullish", "score": 80},
        ])
        self.assertEqual(result["direction"], "bullish")
        self.assertGreater(result["bullish_weight"], result["bearish_weight"])
        self.assertNotIn("probability", result)

    def test_equal_directional_weights_are_reported_as_conflict(self):
        from .services import _aggregate_timeframe_confluence
        result = _aggregate_timeframe_confluence([
            {"interval": "1h", "bias": "bullish", "score": 100},
            {"interval": "1h", "bias": "bearish", "score": 100},
        ])
        self.assertEqual(result["direction"], "mixed")
        self.assertEqual(result["label"], "BALANCED_CONFLICT")

    def test_neutral_only_frames_do_not_claim_directional_alignment(self):
        from .services import _aggregate_timeframe_confluence
        result = _aggregate_timeframe_confluence([
            {"interval": "15min", "bias": "neutral", "score": 90},
        ])
        self.assertEqual(result["direction"], "neutral")
        self.assertEqual(result["alignment_score"], 0)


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
        self.assertIn("profit_factor", result["summary"])
        self.assertIn("max_drawdown_r", result["summary"])
        self.assertIn("limitations", result)
        for trade in result["trades"]:
            self.assertIn("signal_index", trade)
            self.assertGreater(trade["entry_index"], trade["signal_index"])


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


class ExpandedTechnicalIndicatorTests(SimpleTestCase):
    def test_full_indicator_suite_returns_finite_latest_values(self):
        rows, rejected = normalize_candles(sample_candles())
        self.assertEqual(rejected, 0)
        result = calculate_indicators(rows)
        required = [
            'sma_20', 'sma_50',
            'bollinger_mid_20', 'bollinger_upper_20', 'bollinger_lower_20',
            'stochastic_k_14', 'stochastic_d_3',
            'adx_14', 'plus_di_14', 'minus_di_14',
            'supertrend_10_3', 'supertrend_direction',
            'last_candle_pivot', 'last_candle_r1', 'last_candle_s1',
            'last_candle_r2', 'last_candle_s2',
            'volume_profile_high_volume_nodes',
        ]
        for key in required:
            self.assertIn(key, result)
        for key in required:
            value = result[key]
            if isinstance(value, (int, float)):
                self.assertTrue(isfinite(value), key)
        self.assertIn(result['supertrend_direction'], ('bullish', 'bearish'))
        self.assertLessEqual(len(result['volume_profile_high_volume_nodes']), 3)
        self.assertLessEqual(result['stochastic_k_14'], 100)
        self.assertGreaterEqual(result['stochastic_k_14'], 0)
        self.assertGreaterEqual(result['adx_14'], 0)
        self.assertLessEqual(result['adx_14'], 100)

    def test_indicator_suite_handles_flat_price_and_zero_volume_history(self):
        candles = [
            {'time': index, 'open': 100, 'high': 100, 'low': 100, 'close': 100, 'volume': 0}
            for index in range(25)
        ]
        rows, _ = normalize_candles(candles)
        result = calculate_indicators(rows)
        self.assertEqual(result['rsi_14'], 50)
        self.assertIsNone(result['vwap'])
        self.assertEqual(result['stochastic_k_14'], 50)
        self.assertEqual(result['volume_profile_high_volume_nodes'], [])


class ConfigurableScannerTests(SimpleTestCase):
    class Provider:
        name = 'yahoo'

    @patch('smc.services.get_provider')
    @patch('smc.services.analyze_symbol')
    def test_scan_filters_and_score_weights_are_applied(self, analyze, get_provider_mock):
        get_provider_mock.return_value = self.Provider()

        def analysis_for(symbol, *args):
            bullish = symbol == 'AAA'
            return {
                'interval': '15min',
                'summary': {
                    'bias': 'bullish' if bullish else 'bearish',
                    'trend': 'bullish' if bullish else 'bearish',
                    'setup_score': 60,
                    'score_components': {
                        'structure': 35 if bullish else 0,
                        'momentum': 20,
                        'volume': 10,
                        'indicator_alignment': 20 if bullish else 0,
                    },
                    'last_price': 100 if bullish else 90,
                    'relative_volume': 2 if bullish else 0.5,
                },
                'order_blocks': [{'status': 'fresh', 'side': 'bullish', 'low': 98.5, 'high': 100.5, 'index': 12}] if bullish else [],
                'structure_breaks': [],
            }

        analyze.side_effect = analysis_for
        result = scan_market(
            'yahoo',
            '15min',
            'AAA,BBB',
            10,
            filters={'bias': 'bullish', 'min_score': 50, 'min_relative_volume': 1, 'require_fresh_ob': True},
            weights={'structure': 50, 'momentum': 20, 'volume': 10, 'indicator_alignment': 20},
        )
        self.assertEqual(result['universe_count'], 2)
        self.assertEqual(result['count'], 1)
        self.assertEqual(result['results'][0]['symbol'], 'AAA')
        self.assertEqual(result['results'][0]['active_order_blocks'], 1)
        self.assertEqual(result['results'][0]['latest_order_block']['low'], 98.5)
        self.assertEqual(len(result['results'][0]['order_blocks']), 1)
        self.assertEqual(result['weights']['structure'], 50)
        self.assertEqual(result['filters']['bias'], 'bullish')

    @patch('smc.services.get_provider')
    @patch('smc.services.analyze_symbol')
    def test_scan_supports_full_market_universe_above_legacy_fifty_symbol_cap(self, analyze, get_provider_mock):
        get_provider_mock.return_value = self.Provider()
        analyze.return_value = {
            'interval': '15min',
            'summary': {
                'bias': 'neutral', 'trend': 'range', 'setup_score': 40,
                'score_components': {'structure': 10, 'momentum': 10, 'volume': 10, 'indicator_alignment': 10},
                'last_price': 100, 'relative_volume': 1,
            },
            'order_blocks': [], 'structure_breaks': [],
        }
        symbols = ','.join(f'SYM{index}' for index in range(1, 219))
        result = scan_market('yahoo', '15min', symbols, 250)
        self.assertEqual(result['universe_count'], 218)
        self.assertEqual(result['count'], 218)
        self.assertEqual(analyze.call_count, 218)

    @patch('smc.services.get_provider')
    def test_scan_rejects_negative_weights_and_invalid_bias(self, get_provider_mock):
        get_provider_mock.return_value = self.Provider()
        with self.assertRaisesMessage(ValueError, 'bias must be any'):
            scan_market('yahoo', '15min', 'AAA', 10, filters={'bias': 'sideways'})
        with self.assertRaisesMessage(ValueError, 'cannot be negative'):
            scan_market('yahoo', '15min', 'AAA', 10, weights={'structure': -1})


class SavedSMCScanAPITests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='smc-owner', password='test-password-123')
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_create_and_list_saved_scan_configuration(self):
        response = self.client.post('/api/smc/saved-scans/', {
            'name': 'NIFTY momentum',
            'provider': 'upstox',
            'interval': '15min',
            'symbols': ['NIFTY 50', 'BANK NIFTY'],
            'filters': {'bias': 'bullish', 'min_score': 65, 'min_relative_volume': 1.5, 'require_fresh_ob': True},
            'weights': {'structure': 50, 'momentum': 20, 'volume': 10, 'indicator_alignment': 20},
        }, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['symbols'], ['NIFTY 50', 'BANK NIFTY'])
        self.assertEqual(response.data['filters']['min_score'], 65.0)
        saved = self.client.get('/api/smc/saved-scans/')
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(len(saved.data), 1)
        self.assertEqual(saved.data[0]['name'], 'NIFTY momentum')

    def test_saving_same_name_updates_owned_configuration(self):
        first = self.client.post('/api/smc/saved-scans/', {
            'name': 'My scan', 'provider': 'upstox', 'interval': '15min',
        }, format='json')
        self.assertEqual(first.status_code, 201)
        second = self.client.post('/api/smc/saved-scans/', {
            'name': 'My scan', 'provider': 'yahoo', 'interval': '1h',
        }, format='json')
        self.assertEqual(second.status_code, 200)
        self.assertEqual(SavedSMCScan.objects.filter(user=self.user, name='My scan').count(), 1)
        self.assertEqual(second.data['provider'], 'yahoo')

    def test_saved_scans_are_user_scoped(self):
        self.client.post('/api/smc/saved-scans/', {
            'name': 'Private scan', 'provider': 'upstox', 'interval': '15min',
        }, format='json')
        other = get_user_model().objects.create_user(username='smc-other', password='test-password-123')
        client = APIClient()
        client.force_authenticate(user=other)
        self.assertEqual(client.get('/api/smc/saved-scans/').data, [])

    def test_delete_saved_scan_is_user_scoped(self):
        created = self.client.post('/api/smc/saved-scans/', {
            'name': 'Delete me', 'provider': 'upstox', 'interval': '15min',
        }, format='json')
        other = get_user_model().objects.create_user(username='smc-delete-other', password='test-password-123')
        client = APIClient()
        client.force_authenticate(user=other)
        response = client.delete(f"/api/smc/saved-scans/{created.data['id']}/")
        self.assertEqual(response.status_code, 404)



class LiquidityContextTests(SimpleTestCase):
    def test_equal_highs_are_grouped_and_marked_as_a_liquidity_pool(self):
        rows, _ = normalize_candles(sample_candles())
        pivots = [
            {"price": 110.0, "index": 10, "confirmed_at": 13, "time": 10},
            {"price": 110.04, "index": 22, "confirmed_at": 25, "time": 22},
            {"price": 130.0, "index": 40, "confirmed_at": 43, "time": 40},
        ]
        pools = _equal_liquidity_pools(pivots, rows, "buy-side", 0.1)
        self.assertEqual(len(pools), 1)
        self.assertEqual(pools[0]["type"], "EQUAL_HIGHS")
        self.assertEqual(pools[0]["side"], "buy-side")
        self.assertEqual(pools[0]["touches"], 2)
        self.assertIn(pools[0]["status"], ("resting", "swept"))

    def test_dealing_range_reports_bounded_premium_discount_position(self):
        rows, _ = normalize_candles(sample_candles())
        highs = [{"price": 150, "index": 60, "confirmed_at": 63, "time": 60}]
        lows = [{"price": 80, "index": 50, "confirmed_at": 53, "time": 50}]
        result = _dealing_range(rows, highs, lows)
        self.assertEqual(result["high"], 150)
        self.assertEqual(result["low"], 80)
        self.assertGreaterEqual(result["position_pct"], 0)
        self.assertLessEqual(result["position_pct"], 100)
        self.assertIn(result["zone"], ("premium", "discount", "equilibrium"))

    def test_analysis_exposes_liquidity_pools_and_dealing_range(self):
        result = analyze_market_structure(sample_candles())
        self.assertIn("liquidity_pools", result)
        self.assertIn("dealing_range", result)
        self.assertIn(result["dealing_range"]["zone"], ("premium", "discount", "equilibrium", "unavailable"))


class SessionLiquidityTests(SimpleTestCase):
    def test_latest_nse_session_reports_range_and_previous_session_sweeps(self):
        rows = [
            {"time": "2026-12-14T09:15:00+05:30", "open": 25000, "high": 25100, "low": 24950, "close": 25020, "volume": 10},
            {"time": "2026-12-14T09:30:00+05:30", "open": 25020, "high": 25080, "low": 24900, "close": 25010, "volume": 10},
            {"time": "2026-12-15T09:15:00+05:30", "open": 25000, "high": 25060, "low": 24940, "close": 25020, "volume": 10},
            {"time": "2026-12-15T09:30:00+05:30", "open": 25020, "high": 25150, "low": 24950, "close": 25080, "volume": 10},
            {"time": "2026-12-15T09:45:00+05:30", "open": 25080, "high": 25090, "low": 24850, "close": 24950, "volume": 10},
        ]
        result = _session_liquidity(rows)
        self.assertEqual(result["status"], "AVAILABLE")
        self.assertEqual(result["current_session"]["date"], "2026-12-15")
        self.assertEqual(result["current_session"]["high"], 25150)
        self.assertEqual(result["previous_session"]["high"], 25100)
        self.assertEqual(result["opening_range_15m"]["low"], 24940)
        self.assertEqual(
            {item["type"] for item in result["previous_session_sweeps"]},
            {"PREVIOUS_SESSION_HIGH_SWEEP", "PREVIOUS_SESSION_LOW_SWEEP"},
        )

    def test_session_context_is_unavailable_without_parseable_intraday_timestamps(self):
        rows, _ = normalize_candles(sample_candles())
        result = _session_liquidity(rows)
        self.assertEqual(result["status"], "UNAVAILABLE")
        self.assertEqual(result["previous_session_sweeps"], [])


class CostAwareSMCBacktestTests(SimpleTestCase):
    @staticmethod
    def _rows():
        return [
            {
                'time': index,
                'open': 100,
                'high': 110,
                'low': 90,
                'close': 100,
                'volume': 1000,
            }
            for index in range(50)
        ]

    @staticmethod
    def _analysis():
        return {
            'order_blocks': [{
                'side': 'bullish',
                'low': 100,
                'high': 101,
                'break_index': 20,
                'index': 10,
            }],
        }

    def _run(self, **overrides):
        settings = {
            'reward_risk': 2,
            'max_hold': 10,
            'spread_bps': 0,
            'slippage_bps': 0,
            'fee_per_unit_round_trip': 0,
            'risk_budget': 1000,
            'point_value': 1,
            'quantity_step': 5,
        }
        settings.update(overrides)
        with patch('smc.engine.normalize_candles', return_value=(self._rows(), 0)), \
             patch('smc.engine.analyze_market_structure', return_value=self._analysis()):
            return backtest_order_block_retests(self._rows(), **settings)

    def test_costs_reduce_net_r_and_risk_budget_sizes_quantity_step(self):
        free = self._run()
        charged = self._run(
            spread_bps=10,
            slippage_bps=5,
            fee_per_unit_round_trip=1,
        )
        self.assertEqual(charged['summary']['trades'], 1)
        trade = charged['trades'][0]
        self.assertEqual(trade['outcome'], 'loss')
        self.assertEqual(trade['quantity_units'], 2000)
        self.assertEqual(trade['quantity_units'] % 5, 0)
        self.assertEqual(trade['gross_r_multiple'], -1)
        self.assertLess(trade['net_r_multiple'], trade['gross_r_multiple'])
        self.assertGreater(charged['summary']['total_estimated_costs'], 0)
        self.assertLess(charged['summary']['total_net_pnl'], charged['summary']['total_gross_pnl'])
        self.assertLess(charged['summary']['net_expectancy_r'], free['summary']['net_expectancy_r'])

    def test_invalid_cost_and_position_sizing_assumptions_are_rejected(self):
        with self.assertRaises(ValueError):
            self._run(spread_bps=501)
        with self.assertRaises(ValueError):
            self._run(slippage_bps=-1)
        with self.assertRaises(ValueError):
            self._run(risk_budget=0)
        with self.assertRaises(ValueError):
            self._run(quantity_step=0)

    def test_backtest_api_forwards_user_cost_and_risk_parameters(self):
        client = APIClient()
        with patch('smc.views.backtest_symbol', return_value={
            'symbol': 'SBIN',
            'settings': {'spread_bps_round_trip': 10, 'risk_budget': 5000},
            'summary': {'net_expectancy_r': 0.5},
        }) as backtest_mock:
            response = client.get(
                '/api/smc/backtest/SBIN/?provider=yahoo&interval=15min&spread_bps=10&slippage_bps=3&fee_per_unit_round_trip=1&risk_budget=5000&point_value=2&quantity_step=25'
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(backtest_mock.call_args.args[0], 'SBIN')
        self.assertEqual(backtest_mock.call_args.args[6], 10)
        self.assertEqual(backtest_mock.call_args.args[7], 3)
        self.assertEqual(backtest_mock.call_args.args[8], 1)
        self.assertEqual(backtest_mock.call_args.args[9], 5000)
        self.assertEqual(backtest_mock.call_args.args[10], 2)
        self.assertEqual(backtest_mock.call_args.args[11], 25)


from django.utils import timezone as django_timezone
from market.services import MarketDataError





from datetime import datetime, timedelta
from .reviews import evaluate_smc_review


class SMCReviewFollowThroughTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='smc-followthrough-user', password='test-password-123')
        self.review = SMCReview.objects.create(
            user=self.user,
            symbol='NIFTY 50',
            provider='upstox',
            interval='15min',
            bias='bullish',
            reference_price='25000',
            tracking_horizon_bars=2,
            baseline_candle_time='2026-12-15T09:15:00+05:30',
            last_candle_time='2026-12-15T09:15:00+05:30',
            captured_at=django_timezone.now() - timedelta(minutes=30),
        )

    def test_followthrough_consumes_only_new_provider_candles_and_scores_favourable_bias_move(self):
        class Provider:
            def candles(self, symbol, interval, outputsize):
                return [
                    {'time': '2026-12-15T09:15:00+05:30', 'close': 25000},
                    {'time': '2026-12-15T09:30:00+05:30', 'close': 25040},
                    {'time': '2026-12-15T09:45:00+05:30', 'close': 25100},
                    {'time': '2026-12-15T10:00:00+05:30', 'close': 24900},
                ]

        with patch('smc.reviews.get_provider', return_value=Provider()):
            result = evaluate_smc_review(self.review)
        self.review.refresh_from_db()
        self.assertTrue(result['updated'])
        self.assertEqual(self.review.observed_bars, 2)
        self.assertEqual(self.review.latest_price, Decimal('25100'))
        self.assertEqual(self.review.price_change_percent, Decimal('0.4000'))
        self.assertEqual(self.review.market_followthrough, 'FAVOURABLE')
        self.assertEqual(self.review.last_candle_time, '2026-12-15T09:45:00+05:30')
        self.assertEqual(self.review.outcome, 'PENDING')

    def test_bearish_bias_with_price_increase_is_adverse(self):
        self.review.bias = 'bearish'
        self.review.save(update_fields=['bias'])

        class Provider:
            def candles(self, symbol, interval, outputsize):
                return [
                    {'time': '2026-12-15T09:15:00+05:30', 'close': 25000},
                    {'time': '2026-12-15T09:30:00+05:30', 'close': 25050},
                    {'time': '2026-12-15T09:45:00+05:30', 'close': 25100},
                ]

        with patch('smc.reviews.get_provider', return_value=Provider()):
            result = evaluate_smc_review(self.review)
        self.review.refresh_from_db()
        self.assertEqual(result['market_followthrough'], 'ADVERSE')
        self.assertEqual(self.review.market_followthrough, 'ADVERSE')

    def test_no_new_candles_does_not_advance_tracking_horizon(self):
        class Provider:
            def candles(self, symbol, interval, outputsize):
                return [{'time': '2026-12-15T09:15:00+05:30', 'close': 25000}]

        with patch('smc.reviews.get_provider', return_value=Provider()):
            result = evaluate_smc_review(self.review)
        self.review.refresh_from_db()
        self.assertFalse(result['updated'])
        self.assertEqual(self.review.observed_bars, 0)
        self.assertEqual(self.review.market_followthrough, 'PENDING')

    def test_neutral_bias_is_not_misclassified_as_a_directional_signal(self):
        self.review.bias = 'neutral'
        self.review.save(update_fields=['bias'])
        result = evaluate_smc_review(self.review)
        self.review.refresh_from_db()
        self.assertEqual(result['market_followthrough'], 'NOT_DIRECTIONAL')
        self.assertEqual(self.review.market_followthrough, 'NOT_DIRECTIONAL')

    def test_authenticated_evaluate_endpoint_updates_only_users_pending_reviews(self):
        client = APIClient()
        client.force_authenticate(user=self.user)

        class Provider:
            def candles(self, symbol, interval, outputsize):
                return [
                    {'time': '2026-12-15T09:15:00+05:30', 'close': 25000},
                    {'time': '2026-12-15T09:30:00+05:30', 'close': 25080},
                    {'time': '2026-12-15T09:45:00+05:30', 'close': 25100},
                ]

        other = get_user_model().objects.create_user(username='smc-followthrough-other', password='test-password-123')
        SMCReview.objects.create(
            user=other,
            symbol='TCS',
            provider='yahoo',
            interval='1day',
            bias='bullish',
            reference_price='100',
            captured_at=django_timezone.now(),
            tracking_horizon_bars=2,
        )
        with patch('smc.reviews.get_provider', return_value=Provider()):
            response = client.post('/api/smc/review-journal/evaluate/', {}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['market_followthrough'], 'FAVOURABLE')
        self.assertEqual(SMCReview.objects.filter(user=other, market_followthrough='PENDING').count(), 1)

    def test_followthrough_neutral_band_is_reported_as_flat(self):
        class Provider:
            def candles(self, symbol, interval, outputsize):
                return [
                    {'time': '2026-12-15T09:15:00+05:30', 'close': 25000},
                    {'time': '2026-12-15T09:30:00+05:30', 'close': 25010},
                    {'time': '2026-12-15T09:45:00+05:30', 'close': 25020},
                ]
        with patch('smc.reviews.get_provider', return_value=Provider()):
            result = evaluate_smc_review(self.review)
        self.review.refresh_from_db()
        self.assertEqual(result['market_followthrough'], 'FLAT')
        self.assertEqual(self.review.price_change_percent, Decimal('0.0800'))


class SMCReviewJournalAPITests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='smc-review-owner', password='test-password-123')
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.snapshot = {
            'provider': 'upstox',
            'symbol': 'NIFTY 50',
            'interval': '15min',
            'candles': [{'time': '2026-12-15T09:15:00+05:30', 'close': 25125.5}],
            'candle_count': 240,
            'method': 'confirmed pivots + displacement',
            'summary': {
                'bias': 'bullish',
                'trend': 'bullish',
                'setup_score': 78,
                'last_price': 25125.5,
                'support': 24900,
                'resistance': 25300,
                'relative_volume': 1.8,
                'valid_candles': 240,
            },
            'order_blocks': [{'side': 'bullish', 'low': 24950, 'high': 25000, 'status': 'fresh'}],
            'structure_breaks': [{'type': 'BOS', 'side': 'bullish', 'level': 25100}],
            'fair_value_gaps': [{'side': 'bullish', 'low': 25050, 'high': 25080, 'status': 'open'}],
            'liquidity_sweeps': [{'side': 'sell-side', 'level': 24900}],
            'liquidity_pools': [],
        }

    def _create(self, **overrides):
        payload = {
            'symbol': 'NIFTY 50',
            'provider': 'upstox',
            'interval': '15min',
            'thesis': 'Bullish BOS with fresh demand zone and aligned 1h structure.',
            'invalidation_condition': 'Close below 24900 support.',
            'tags': ['BOS', 'demand', 'intraday'],
            'annotations': [{'kind': 'ENTRY', 'price': 25130, 'label': 'Trigger', 'note': 'Above confirmation candle'}],
        }
        payload.update(overrides)
        with patch('smc.views.analyze_symbol', return_value=self.snapshot) as analyze:
            response = self.client.post('/api/smc/review-journal/', payload, format='json')
        return response, analyze

    def test_create_review_captures_server_provider_analysis_and_user_thesis(self):
        response, analyze = self._create()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['symbol'], 'NIFTY 50')
        self.assertEqual(response.data['bias'], 'bullish')
        self.assertEqual(response.data['setup_score'], 78)
        self.assertEqual(response.data['reference_price'], 25125.5)
        self.assertEqual(response.data['support'], 24900)
        self.assertEqual(response.data['resistance'], 25300)
        self.assertEqual(response.data['thesis'], 'Bullish BOS with fresh demand zone and aligned 1h structure.')
        self.assertEqual(response.data['event_snapshot']['order_blocks'][0]['status'], 'fresh')
        self.assertEqual(response.data['annotations'][0]['kind'], 'ENTRY')
        self.assertEqual(response.data['annotations'][0]['price'], 25130.0)
        self.assertEqual(response.data['outcome'], 'PENDING')
        self.assertEqual(response.data['status'], 'OPEN')
        self.assertEqual(response.data['tracking_horizon_bars'], 8)
        self.assertEqual(response.data['market_followthrough'], 'PENDING')
        self.assertEqual(response.data['baseline_candle_time'], '2026-12-15T09:15:00+05:30')
        analyze.assert_called_once_with('NIFTY 50', 'upstox', '15min', 240)
        self.assertEqual(SMCReview.objects.filter(user=self.user).count(), 1)

    def test_list_filters_and_summary_are_user_scoped(self):
        created, _ = self._create()
        self.assertEqual(created.status_code, 201)
        other = get_user_model().objects.create_user(username='smc-review-other', password='test-password-123')
        SMCReview.objects.create(
            user=other,
            symbol='TCS',
            provider='yahoo',
            interval='1day',
            bias='bearish',
            captured_at=django_timezone.now(),
        )
        response = self.client.get('/api/smc/review-journal/?symbol=NIFTY%2050&status=OPEN')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['summary']['total'], 1)
        self.assertEqual(response.data['results'][0]['symbol'], 'NIFTY 50')

    def test_patch_records_outcome_review_note_and_status(self):
        created, _ = self._create()
        review_id = created.data['id']
        response = self.client.patch(f'/api/smc/review-journal/{review_id}/', {
            'status': 'REVIEWED',
            'outcome': 'WORKED',
            'review_note': 'Price respected the zone and continued higher; journal entry remains separate.',
            'tags': ['follow-through', 'BOS'],
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'REVIEWED')
        self.assertEqual(response.data['outcome'], 'WORKED')
        self.assertIsNotNone(response.data['reviewed_at'])
        self.assertEqual(response.data['tags'], ['follow-through', 'BOS'])
        annotations = self.client.patch(f'/api/smc/review-journal/{review_id}/', {
            'annotations': [
                {'kind': 'INVALIDATION', 'price': 24900, 'label': 'Thesis invalidation', 'note': 'Close below this level'},
            ],
        }, format='json')
        self.assertEqual(annotations.status_code, 200)
        self.assertEqual(annotations.data['annotations'][0]['kind'], 'INVALIDATION')

    def test_invalid_fields_outcomes_and_oversized_notes_are_rejected(self):
        created, _ = self._create()
        review_id = created.data['id']
        unknown = self.client.patch(f'/api/smc/review-journal/{review_id}/', {'reference_price': 100}, format='json')
        invalid = self.client.patch(f'/api/smc/review-journal/{review_id}/', {'outcome': 'PROFITABLE'}, format='json')
        long_note = self.client.patch(f'/api/smc/review-journal/{review_id}/', {'review_note': 'x' * 5001}, format='json')
        self.assertEqual(unknown.status_code, 400)
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(long_note.status_code, 400)

    def test_review_crud_is_authenticated_and_owner_scoped(self):
        self.client.force_authenticate(user=None)
        self.assertEqual(self.client.get('/api/smc/review-journal/').status_code, 401)
        self.client.force_authenticate(user=self.user)
        created, _ = self._create()
        review_id = created.data['id']
        other = get_user_model().objects.create_user(username='smc-review-third', password='test-password-123')
        other_client = APIClient()
        other_client.force_authenticate(user=other)
        self.assertEqual(other_client.patch(f'/api/smc/review-journal/{review_id}/', {'outcome': 'FAILED'}, format='json').status_code, 404)
        self.assertEqual(other_client.delete(f'/api/smc/review-journal/{review_id}/').status_code, 404)
        self.assertEqual(self.client.delete(f'/api/smc/review-journal/{review_id}/').status_code, 204)

    def test_unavailable_provider_data_does_not_create_empty_review(self):
        with patch('smc.views.analyze_symbol', side_effect=MarketDataError('No candles available.')):
            response = self.client.post('/api/smc/review-journal/', {
                'symbol': 'NIFTY 50', 'provider': 'upstox', 'interval': '15min',
            }, format='json')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(SMCReview.objects.filter(user=self.user).count(), 0)

    def test_review_creation_validates_tags_and_symbol(self):
        bad_symbol, _ = self._create(symbol='NIFTY 50!')
        bad_tags, _ = self._create(tags=['x' * 33])
        bad_annotations, _ = self._create(annotations=[{'kind': 'ENTRY', 'price': -1}])
        self.assertEqual(bad_symbol.status_code, 400)
        self.assertEqual(bad_tags.status_code, 400)
        self.assertEqual(bad_annotations.status_code, 400)


from io import BytesIO
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image


class SMCReviewEvidenceAPITests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='smc-evidence-owner', password='test-password-123')
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.review = SMCReview.objects.create(
            user=self.user,
            symbol='NIFTY 50',
            provider='upstox',
            interval='15min',
            bias='bullish',
            reference_price='25000',
            captured_at=django_timezone.now(),
        )

    @staticmethod
    def _png_file(name='chart capture.png'):
        buffer = BytesIO()
        Image.new('RGB', (8, 8), (36, 90, 140)).save(buffer, format='PNG')
        return SimpleUploadedFile(name, buffer.getvalue(), content_type='image/png')

    def test_upload_list_download_and_delete_evidence_for_review_owner(self):
        response = self.client.post(
            f'/api/smc/review-journal/{self.review.id}/evidence/',
            {'file': self._png_file(), 'caption': 'NIFTY bullish structure at capture'},
            format='multipart',
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['content_type'], 'image/png')
        self.assertEqual(response.data['caption'], 'NIFTY bullish structure at capture')
        evidence_id = response.data['id']
        evidence = SMCReviewEvidence.objects.get(id=evidence_id)

        listing = self.client.get(f'/api/smc/review-journal/{self.review.id}/evidence/')
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.data['count'], 1)
        self.assertEqual(listing.data['results'][0]['id'], evidence_id)

        download = self.client.get(f'/api/smc/review-journal/evidence/{evidence_id}/')
        self.assertEqual(download.status_code, 200)
        self.assertIn('attachment;', download['Content-Disposition'])
        self.assertEqual(download['Content-Type'], 'image/png')
        self.assertEqual(b''.join(download.streaming_content)[:8], b'\x89PNG\r\n\x1a\n')

        path = evidence.file.path
        deleted = self.client.delete(f'/api/smc/review-journal/evidence/{evidence_id}/')
        self.assertEqual(deleted.status_code, 204)
        self.assertFalse(os.path.exists(path))
        self.assertEqual(SMCReviewEvidence.objects.filter(id=evidence_id).count(), 0)

    def test_evidence_is_private_to_review_owner(self):
        response = self.client.post(
            f'/api/smc/review-journal/{self.review.id}/evidence/',
            {'file': self._png_file()},
            format='multipart',
        )
        self.assertEqual(response.status_code, 201)
        evidence_id = response.data['id']
        other = get_user_model().objects.create_user(username='smc-evidence-other', password='test-password-123')
        other_client = APIClient()
        other_client.force_authenticate(user=other)
        self.assertEqual(other_client.get(f'/api/smc/review-journal/{self.review.id}/evidence/').status_code, 404)
        self.assertEqual(other_client.get(f'/api/smc/review-journal/evidence/{evidence_id}/').status_code, 404)
        self.assertEqual(other_client.delete(f'/api/smc/review-journal/evidence/{evidence_id}/').status_code, 404)

    def test_invalid_image_format_size_and_caption_are_rejected(self):
        invalid = self.client.post(
            f'/api/smc/review-journal/{self.review.id}/evidence/',
            {'file': SimpleUploadedFile('script.svg', b'<svg/>', content_type='image/svg+xml')},
            format='multipart',
        )
        oversized = self.client.post(
            f'/api/smc/review-journal/{self.review.id}/evidence/',
            {'file': SimpleUploadedFile('too-big.png', b'x' * (5 * 1024 * 1024 + 1), content_type='image/png')},
            format='multipart',
        )
        long_caption = self.client.post(
            f'/api/smc/review-journal/{self.review.id}/evidence/',
            {'file': self._png_file(), 'caption': 'x' * 241},
            format='multipart',
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(oversized.status_code, 400)
        self.assertEqual(long_caption.status_code, 400)
        self.assertEqual(SMCReviewEvidence.objects.count(), 0)

    def test_deleting_review_cleans_up_associated_private_evidence_files(self):
        response = self.client.post(
            f'/api/smc/review-journal/{self.review.id}/evidence/',
            {'file': self._png_file()},
            format='multipart',
        )
        self.assertEqual(response.status_code, 201)
        evidence = SMCReviewEvidence.objects.get(id=response.data['id'])
        path = evidence.file.path
        self.assertTrue(os.path.exists(path))
        deleted = self.client.delete(f'/api/smc/review-journal/{self.review.id}/')
        self.assertEqual(deleted.status_code, 204)
        self.assertFalse(os.path.exists(path))
        self.assertEqual(SMCReviewEvidence.objects.filter(review_id=self.review.id).count(), 0)
