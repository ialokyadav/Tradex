import test from 'node:test';
import assert from 'node:assert/strict';
import { hasFreshWatchlistAlertPrice, shouldTriggerWatchlistAlert, sortWatchlistStocks } from './watchlistUtils.js';

test('watchlist sorting supports numeric and string fields in both directions', () => {
  const stocks = [
    { symbol: 'TCS', price: 3500, strength: 60 },
    { symbol: 'INFY', price: 1500, strength: 90 },
    { symbol: 'HDFCBANK', price: 1700, strength: 75 },
  ];
  assert.deepEqual(sortWatchlistStocks(stocks, 'price', 'asc').map(item => item.symbol), ['INFY', 'HDFCBANK', 'TCS']);
  assert.deepEqual(sortWatchlistStocks(stocks, 'strength', 'desc').map(item => item.symbol), ['INFY', 'HDFCBANK', 'TCS']);
  assert.deepEqual(sortWatchlistStocks(stocks, 'symbol', 'asc').map(item => item.symbol), ['HDFCBANK', 'INFY', 'TCS']);
  assert.deepEqual(stocks.map(item => item.symbol), ['TCS', 'INFY', 'HDFCBANK']);
});

test('above and below price alerts trigger at their inclusive target', () => {
  assert.equal(shouldTriggerWatchlistAlert({ direction: 'above', targetPrice: 100, enabled: true }, 100), true);
  assert.equal(shouldTriggerWatchlistAlert({ direction: 'below', targetPrice: 100, enabled: true }, 100), true);
  assert.equal(shouldTriggerWatchlistAlert({ direction: 'above', targetPrice: 100, enabled: true }, 99.9), false);
  assert.equal(shouldTriggerWatchlistAlert({ direction: 'below', targetPrice: 100, enabled: true }, 100.1), false);
});

test('triggered, disabled and invalid alerts never fire', () => {
  assert.equal(shouldTriggerWatchlistAlert({ direction: 'above', targetPrice: 100, enabled: false }, 110), false);
  assert.equal(shouldTriggerWatchlistAlert({ direction: 'above', targetPrice: 100, enabled: true, triggeredAt: '2026-12-16T10:00:00Z' }, 110), false);
  assert.equal(shouldTriggerWatchlistAlert({ direction: 'above', targetPrice: 100, enabled: true }, null), false);
  assert.equal(shouldTriggerWatchlistAlert({ direction: 'unknown', targetPrice: 100, enabled: true }, 110), false);
});

test('watchlist alerts require a fresh snapshot or a fresh tick for that exact Upstox symbol', () => {
  const now = Date.parse('2026-12-16T10:00:00.000Z');
  assert.equal(hasFreshWatchlistAlertPrice({ provider: 'yahoo', snapshotFresh: true, now }), true);
  assert.equal(hasFreshWatchlistAlertPrice({ provider: 'yahoo', snapshotFresh: false, receivedAt: '2026-12-16T09:59:59.000Z', now }), false);
  assert.equal(hasFreshWatchlistAlertPrice({ provider: 'upstox', snapshotFresh: false, receivedAt: '2026-12-16T09:59:40.000Z', now }), true);
  assert.equal(hasFreshWatchlistAlertPrice({ provider: 'upstox', snapshotFresh: false, receivedAt: '2026-12-16T09:59:20.000Z', now }), false);
  assert.equal(hasFreshWatchlistAlertPrice({ provider: 'upstox', snapshotFresh: false, receivedAt: 'not-a-date', now }), false);
});
