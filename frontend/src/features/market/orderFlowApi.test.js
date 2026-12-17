import { describe, expect, it, vi } from 'vitest';
import { fetchOrderFlow } from './orderFlowApi';

describe('fetchOrderFlow', () => {
  it('requests the selected provider and symbol', async () => {
    const fetchImpl = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ supported: true, source: 'upstox', symbol: 'SBIN' }),
    });

    await fetchOrderFlow({ apiBase: 'http://localhost', symbol: 'SBIN', provider: 'upstox', fetchImpl });

    expect(fetchImpl).toHaveBeenCalledWith(
      'http://localhost/api/market/order-flow/SBIN/?provider=upstox',
    );
  });

  it('returns an explicit Yahoo unsupported state', async () => {
    const payload = {
      supported: false,
      source: 'yahoo',
      metric_availability: { bid_ask_depth: 'unsupported' },
      detail: 'Yahoo Finance does not provide exchange order-book depth.',
    };
    const fetchImpl = vi.fn().mockResolvedValue({ ok: true, json: async () => payload });

    await expect(fetchOrderFlow({ symbol: 'SBIN', provider: 'yahoo', fetchImpl })).resolves.toEqual(payload);
  });

  it('surfaces provider failures', async () => {
    const fetchImpl = vi.fn().mockResolvedValue({
      ok: false,
      json: async () => ({ detail: 'UPSTOX_ACCESS_TOKEN is not configured.' }),
    });

    await expect(fetchOrderFlow({ symbol: 'SBIN', provider: 'upstox', fetchImpl }))
      .rejects.toThrow('UPSTOX_ACCESS_TOKEN is not configured.');
  });

  it('handles malformed JSON', async () => {
    const fetchImpl = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => { throw new SyntaxError('bad json'); },
    });

    await expect(fetchOrderFlow({ symbol: 'SBIN', provider: 'upstox', fetchImpl }))
      .rejects.toThrow('non-JSON');
  });
});
