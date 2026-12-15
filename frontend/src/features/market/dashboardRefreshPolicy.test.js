import test from 'node:test';
import assert from 'node:assert/strict';
import { DASHBOARD_REFRESH_OPTIONS, getDashboardSnapshotFreshness, normalizeDashboardRefreshInterval } from './dashboardRefreshPolicy.js';

test('refresh policy accepts only supported intervals and defaults safely', () => {
  assert.deepEqual(DASHBOARD_REFRESH_OPTIONS, [0, 15, 30, 60, 120, 300]);
  assert.equal(normalizeDashboardRefreshInterval(30, 'upstox'), 30);
  assert.equal(normalizeDashboardRefreshInterval(45, 'upstox'), 60);
  assert.equal(normalizeDashboardRefreshInterval('invalid', 'upstox'), 60);
  assert.equal(normalizeDashboardRefreshInterval(0, 'yahoo'), 0);
});

test('Yahoo snapshot refresh is rate-limited to at least one minute', () => {
  assert.equal(normalizeDashboardRefreshInterval(15, 'yahoo'), 60);
  assert.equal(normalizeDashboardRefreshInterval(30, 'yahoo'), 60);
  assert.equal(normalizeDashboardRefreshInterval(120, 'yahoo'), 120);
});

test('freshness policy marks Upstox snapshots stale after 90 seconds', () => {
  const updatedAt = new Date('2026-12-16T10:00:00.000Z');
  assert.equal(getDashboardSnapshotFreshness(updatedAt, updatedAt.getTime() + 90000, 'upstox', true).isStale, false);
  assert.equal(getDashboardSnapshotFreshness(updatedAt, updatedAt.getTime() + 91000, 'upstox', true).isStale, true);
});

test('Yahoo snapshot freshness allows a longer 15-minute interval', () => {
  const updatedAt = new Date('2026-12-16T10:00:00.000Z');
  assert.equal(getDashboardSnapshotFreshness(updatedAt, updatedAt.getTime() + 900000, 'yahoo', true).isStale, false);
  assert.equal(getDashboardSnapshotFreshness(updatedAt, updatedAt.getTime() + 901000, 'yahoo', true).isStale, true);
});

test('missing provider data is never described as a fresh snapshot', () => {
  const result = getDashboardSnapshotFreshness(new Date(NaN), Date.now(), 'upstox', false);
  assert.equal(result.isStale, false);
  assert.equal(result.ageSeconds, null);
});
