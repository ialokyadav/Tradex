from django.test import SimpleTestCase

from market.management.commands.smoke_test_tradex import _valid_ohlc_candle


class SmokeCandleIntegrityTests(SimpleTestCase):
    def test_accepts_consistent_provider_ohlc(self):
        self.assertTrue(_valid_ohlc_candle({
            'open': 99.0, 'high': 101.0, 'low': 98.0, 'close': 100.0,
        }))

    def test_rejects_high_below_open_or_close(self):
        self.assertFalse(_valid_ohlc_candle({
            'open': 102.0, 'high': 101.0, 'low': 98.0, 'close': 100.0,
        }))

    def test_rejects_low_above_open_or_close(self):
        self.assertFalse(_valid_ohlc_candle({
            'open': 99.0, 'high': 103.0, 'low': 100.0, 'close': 102.0,
        }))

    def test_rejects_non_finite_non_positive_and_boolean_prices(self):
        for value in (0, -1, float('nan'), float('inf'), True, '100'):
            with self.subTest(value=value):
                self.assertFalse(_valid_ohlc_candle({
                    'open': value, 'high': 103.0, 'low': 98.0, 'close': 100.0,
                }))

    def test_rejects_non_mapping_candles(self):
        self.assertFalse(_valid_ohlc_candle(None))
