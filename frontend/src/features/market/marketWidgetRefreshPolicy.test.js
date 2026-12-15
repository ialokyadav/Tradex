import test from 'node:test';
import assert from 'node:assert/strict';
import { MARKET_WIDGET_REFRESH_OPTIONS, getMarketWidgetFreshness, normalizeMarketWidgetRefreshInterval } from './marketWidgetRefreshPolicy.js';

test('market widget refresh policy supports off, one, five and fifteen minutes', () => {
  assert.deepEqual(MARKET_WIDGET_REFRESH_OPTIONS, [0, 60, 300, 900]);
  assert.equal(normalizeMarketWidgetRefreshInterval(60, 'upstox'), 60);
  assert.equal(normalizeMarketWidgetRefreshInterval(0, 'upstox'), 0);
  assert.equal(normalizeMarketWidgetRefreshInterval(300, 'yahoo'), 300);
  assert.equal(normalizeMarketWidgetRefreshInterval(30, 'upstox'), 60);
});

test('Yahoo market widget refresh is rate-limited to five minutes', () => {
  assert.equal(normalizeMarketWidgetRefreshInterval(60, 'yahoo'), 300);
  assert.equal(normalizeMarketWidgetRefreshInterval(300, 'yahoo'), 300);
  assert.equal(normalizeMarketWidgetRefreshInterval(900, 'yahoo'), 900);
});

test('market widget freshness uses provider-specific stale thresholds', () => {
  const updatedAt = new Date('2026-12-16T10:00:00.000Z');
  assert.equal(getMarketWidgetFreshness(updatedAt, updatedAt.getTime() + 180000, 'upstox', true).isStale, false);
  assert.equal(getMarketWidgetFreshness(updatedAt, updatedAt.getTime() + 181000, 'upstox', true).isStale, true);
  assert.equal(getMarketWidgetFreshness(updatedAt, updatedAt.getTime() + 900000, 'yahoo', true).isStale, false);
  assert.equal(getMarketWidgetFreshness(updatedAt, updatedAt.getTime() + 901000, 'yahoo', true).isStale, true);
});
