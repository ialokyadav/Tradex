import test from 'node:test';
import assert from 'node:assert/strict';
import { applyLiveTickToSnapshot, chunkInstrumentKeys, isFreshMarketTick, overlayQuoteWithLiveTick, summarizeMarketTicks } from './marketDataUtils.js';

test('instrument subscriptions are deduplicated and batched within gateway limit', () => {
  const keys = Array.from({ length: 121 }, (_, index) => 'NSE|KEY' + index).concat('NSE|KEY0');
  const groups = chunkInstrumentKeys(keys, 50);
  assert.deepEqual(groups.map(group => group.length), [50, 50, 21]);
  assert.equal(new Set(groups.flat()).size, 121);
});

test('fresh exchange ticks override only fields actually received', () => {
  const now = Date.parse('2026-12-16T10:00:00.000Z');
  const quote = { instrument_key: 'NSE_FO|123', ltp: 100, bid: 99, ask: 101, oi: 500 };
  const tick = {
    received_at: new Date(now - 1000).toISOString(),
    exchange_timestamp: new Date(now - 1100).toISOString(),
    ltp: 102,
    market_depth: [{ bid_price: 101.5, ask_price: 102.5 }],
    open_interest: 700,
  };
  const result = overlayQuoteWithLiveTick(quote, tick, now);
  assert.equal(result.ltp, 102);
  assert.equal(result.bid, 101.5);
  assert.equal(result.ask, 102.5);
  assert.equal(result.oi, 700);
  assert.equal(result.live_source, 'UPSTOX_V3');
});

test('stale, future-dated and missing ticks never replace provider snapshots', () => {
  const now = Date.parse('2026-12-16T10:00:00.000Z');
  const quote = { instrument_key: 'NSE_FO|123', ltp: 100 };
  const stale = { received_at: new Date(now - 31000).toISOString(), ltp: 999 };
  const future = { received_at: new Date(now + 10000).toISOString(), ltp: 999 };
  assert.equal(isFreshMarketTick(stale, now), false);
  assert.equal(isFreshMarketTick(future, now), false);
  assert.equal(overlayQuoteWithLiveTick(quote, stale, now), quote);
  assert.equal(overlayQuoteWithLiveTick(quote, null, now), quote);
});

test('a fresh tick without a field preserves the snapshot value', () => {
  const now = Date.now();
  const quote = { ltp: 100, bid: 99, ask: 101 };
  const tick = { received_at: new Date(now).toISOString(), ltp: 101 };
  const result = overlayQuoteWithLiveTick(quote, tick, now);
  assert.equal(result.ltp, 101);
  assert.equal(result.bid, 99);
  assert.equal(result.ask, 101);
});

test('dashboard prices revert to the real provider snapshot when a live tick becomes stale', () => {
  const now = Date.parse('2026-12-16T10:00:00.000Z');
  const snapshot = { price: 100, change: 1.5, previous_close: 98.52 };
  const fresh = { received_at: new Date(now - 1000).toISOString(), exchange_timestamp: new Date(now - 900).toISOString(), ltp: 102 };
  const live = applyLiveTickToSnapshot(snapshot, fresh, now);
  assert.equal(live.price, 102);
  assert.equal(live.price_source, 'UPSTOX_V3_LIVE');
  const stale = { ...fresh, received_at: new Date(now - 31000).toISOString() };
  const restored = applyLiveTickToSnapshot(live, stale, now);
  assert.equal(restored.price, 100);
  assert.equal(restored.change, 1.5);
  assert.equal(restored.price_source, 'UPSTOX_REST_SNAPSHOT');
});


test('shared feed freshness is based on browser-received ticks, not worker heartbeat', () => {
  const now = Date.parse('2026-12-16T10:00:00.000Z');
  const summary = summarizeMarketTicks({
    'NSE_EQ|FRESH': { received_at: new Date(now - 1500).toISOString(), ltp: 100 },
    'NSE_EQ|STALE': { received_at: new Date(now - 45000).toISOString(), ltp: 90 },
  }, now);
  assert.equal(summary.freshTickCount, 1);
  assert.equal(summary.tickAgeSeconds, 1);
  assert.equal(summary.freshness, 'RECENT TICK');
  assert.equal(summary.latestBrowserTickAt.getTime(), now - 1500);
});

test('shared feed summary distinguishes stale, absent and future-dated ticks', () => {
  const now = Date.parse('2026-12-16T10:00:00.000Z');
  const stale = summarizeMarketTicks({ old: { received_at: new Date(now - 60000).toISOString() } }, now);
  const absent = summarizeMarketTicks({}, now);
  const future = summarizeMarketTicks({ future: { received_at: new Date(now + 10000).toISOString() } }, now);
  assert.equal(stale.freshness, 'STALE');
  assert.equal(absent.freshness, 'NO TICK YET');
  assert.equal(future.freshness, 'NO TICK YET');
  assert.equal(future.tickAgeSeconds, null);
});
