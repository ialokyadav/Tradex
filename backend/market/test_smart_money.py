from datetime import datetime, timedelta, timezone as dt_timezone

from django.core.cache import cache
from django.test import SimpleTestCase

from .smart_money import get_live_pressure_snapshot, record_live_tick


class SmartMoneyPressureScannerTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    def test_live_tick_history_produces_estimated_buying_pressure(self):
        key = 'NSE_EQ|INE123A01016'
        for price in (100.0, 100.1, 100.5):
            record_live_tick({
                'instrument_key': key,
                'ltp': price,
                'total_traded_volume': 1000,
                'market_depth': [
                    {'bid_quantity': 900, 'ask_quantity': 100},
                ],
                'received_at': datetime.now(dt_timezone.utc).isoformat(),
            })

        from .streaming import STREAM_STATUS_CACHE_KEY
        cache.set(STREAM_STATUS_CACHE_KEY, {
            'status': 'CONNECTED',
            'instruments': [key],
        }, timeout=60)
        snapshot = get_live_pressure_snapshot()

        self.assertEqual(snapshot['status'], 'LIVE')
        self.assertEqual(len(snapshot['rows']), 1)
        self.assertEqual(snapshot['rows'][0]['status'], 'BUYING_PRESSURE')
        self.assertEqual(snapshot['rows'][0]['symbol'], 'INE123A01016')
        self.assertGreater(snapshot['rows'][0]['depth_imbalance_pct'], 0)

    def test_old_tick_is_marked_stale_not_as_a_signal(self):
        key = 'NSE_EQ|INE123A01016'
        old_time = (datetime.now(dt_timezone.utc) - timedelta(minutes=2)).isoformat()
        record_live_tick({
            'instrument_key': key,
            'ltp': 100.0,
            'received_at': old_time,
        })
        from .streaming import STREAM_STATUS_CACHE_KEY
        cache.set(STREAM_STATUS_CACHE_KEY, {'status': 'CONNECTED', 'instruments': [key]}, timeout=60)

        snapshot = get_live_pressure_snapshot()

        self.assertEqual(snapshot['status'], 'UNAVAILABLE')
        self.assertEqual(snapshot['rows'][0]['status'], 'STALE')
        self.assertIsNone(snapshot['rows'][0]['pressure_score'])

    def test_invalid_price_tick_is_ignored(self):
        record_live_tick({'instrument_key': 'NSE_EQ|TEST', 'ltp': None})
        from .streaming import STREAM_STATUS_CACHE_KEY
        cache.set(STREAM_STATUS_CACHE_KEY, {'status': 'CONNECTED', 'instruments': ['NSE_EQ|TEST']}, timeout=60)
        self.assertEqual(get_live_pressure_snapshot()['rows'], [])
