import test from 'node:test';
import assert from 'node:assert/strict';
import { appendActivityEvent, clearActivityEvents, filterActivityEvents, readActivityEvents } from './localActivityLog.js';

function createStorage() {
  const values = new Map();
  return {
    getItem: key => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
    removeItem: key => values.delete(key),
  };
}

test('activity events persist only safe, bounded metadata', () => {
  const storage = createStorage();
  const now = new Date('2026-12-16T10:00:00.000Z');
  const event = appendActivityEvent('provider', 'Switched provider to Upstox', {
    provider: 'upstox',
    symbol: 'NIFTY 50',
    access_token: 'never-store-this',
    password: 'never-store-this-either',
    request_count: 2,
  }, storage, now);
  const events = readActivityEvents(storage);
  assert.equal(events.length, 1);
  assert.equal(events[0].id, event.id);
  assert.equal(events[0].metadata.provider, 'upstox');
  assert.equal(events[0].metadata.symbol, 'NIFTY 50');
  assert.equal('access_token' in events[0].metadata, false);
  assert.equal('password' in events[0].metadata, false);
  const redacted = appendActivityEvent('system', 'Bearer super-secret token=hidden api_key=also-hidden', { note: 'refresh_token=private', api_key: 'must-not-persist' }, storage, now);
  assert.equal(redacted.message.includes('super-secret'), false);
  assert.equal(redacted.message.includes('hidden'), false);
  assert.equal('api_key' in redacted.metadata, false);
  assert.equal(readActivityEvents(storage)[0].metadata.note, 'refresh_token=[redacted]');
});

test('activity events are capped at 500 and sorted newest first', () => {
  const storage = createStorage();
  for (let index = 0; index < 520; index += 1) {
    appendActivityEvent('market_data', 'Refresh ' + index, { index }, storage, new Date(Date.UTC(2026, 0, 1, 0, 0, index)));
  }
  const events = readActivityEvents(storage);
  assert.equal(events.length, 500);
  assert.equal(events[0].message, 'Refresh 519');
  assert.equal(events[499].message, 'Refresh 20');
});

test('activity filters match event type and searchable metadata', () => {
  const events = [
    { id: '1', timestamp: '2026-12-16T10:00:00Z', type: 'provider', message: 'Switched to Upstox', metadata: { provider: 'upstox' } },
    { id: '2', timestamp: '2026-12-16T10:01:00Z', type: 'alert', message: 'NIFTY crossed target', metadata: { symbol: 'NIFTY' } },
  ];
  assert.deepEqual(filterActivityEvents(events, 'alert').map(item => item.id), ['2']);
  assert.deepEqual(filterActivityEvents(events, 'all', 'upstox').map(item => item.id), ['1']);
});

test('activity logging remains non-blocking when browser storage is unavailable', () => {
  const event = appendActivityEvent('system', 'Storage unavailable', {}, null);
  assert.equal(event.message, 'Storage unavailable');
  assert.deepEqual(readActivityEvents(null), []);
  clearActivityEvents(null);
});