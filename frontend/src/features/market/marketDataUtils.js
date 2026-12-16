export function chunkInstrumentKeys(values, size = 50) {
  const unique = [...new Set((values || []).map(value => String(value || '').trim()).filter(Boolean))];
  const chunks = [];
  for (let index = 0; index < unique.length; index += size) chunks.push(unique.slice(index, index + size));
  return chunks;
}

export function isFreshMarketTick(tick, now = Date.now(), maxAgeMs = 30000) {
  if (!tick?.received_at) return false;
  const timestamp = new Date(tick.received_at).getTime();
  const age = now - timestamp;
  return Number.isFinite(timestamp) && age >= -5000 && age <= maxAgeMs;
}

export function overlayQuoteWithLiveTick(quote, tick, now = Date.now(), maxAgeMs = 30000) {
  if (!quote || !tick || !isFreshMarketTick(tick, now, maxAgeMs)) return quote;
  const depth = Array.isArray(tick.market_depth) ? tick.market_depth[0] : null;
  return {
    ...quote,
    ltp: tick.ltp ?? quote.ltp,
    bid: depth?.bid_price ?? quote.bid,
    ask: depth?.ask_price ?? quote.ask,
    volume: tick.total_traded_volume ?? quote.volume,
    oi: tick.open_interest ?? quote.oi,
    iv: tick.implied_volatility ?? quote.iv,
    delta: tick.greeks?.delta ?? quote.delta,
    gamma: tick.greeks?.gamma ?? quote.gamma,
    theta: tick.greeks?.theta ?? quote.theta,
    vega: tick.greeks?.vega ?? quote.vega,
    live_timestamp: tick.exchange_timestamp,
    live_source: 'UPSTOX_V3',
  };
}

export function applyLiveTickToSnapshot(item, tick, now = Date.now(), maxAgeMs = 30000) {
  if (!item) return item;
  if (!tick?.ltp || !isFreshMarketTick(tick, now, maxAgeMs)) {
    if (item.price_source !== 'UPSTOX_V3_LIVE') return item;
    return {
      ...item,
      price: item.provider_snapshot_price ?? item.price,
      change: item.provider_snapshot_change ?? item.change,
      price_source: 'UPSTOX_REST_SNAPSHOT',
      last_price_updated_at: null,
    };
  }
  const price = Number(tick.ltp);
  if (!Number.isFinite(price) || price <= 0) return item;
  const previousClose = Number(item.previous_close);
  const change = Number.isFinite(previousClose) && previousClose > 0
    ? Number(((price - previousClose) / previousClose * 100).toFixed(2))
    : item.change;
  const timestamp = tick.exchange_timestamp || tick.received_at;
  if (item.price === price && item.last_price_updated_at === timestamp) return item;
  return {
    ...item,
    provider_snapshot_price: item.provider_snapshot_price ?? item.price,
    provider_snapshot_change: item.provider_snapshot_change ?? item.change,
    price,
    change,
    last_price_updated_at: timestamp,
    price_source: 'UPSTOX_V3_LIVE',
  };
}


export function summarizeMarketTicks(ticks, now = Date.now(), maxAgeMs = 30000) {
  const rows = Object.values(ticks || {});
  const freshTickCount = rows.filter(tick => isFreshMarketTick(tick, now, maxAgeMs)).length;
  const latestTimestamp = rows.reduce((latest, tick) => {
    const timestamp = tick?.received_at ? new Date(tick.received_at).getTime() : NaN;
    return Number.isFinite(timestamp) && timestamp <= now + 5000 && (latest == null || timestamp > latest) ? timestamp : latest;
  }, null);
  const tickAgeSeconds = latestTimestamp == null ? null : Math.max(0, Math.floor((now - latestTimestamp) / 1000));
  return {
    freshTickCount,
    latestBrowserTickAt: latestTimestamp == null ? null : new Date(latestTimestamp),
    tickAgeSeconds,
    freshness: freshTickCount > 0 ? 'RECENT TICK' : tickAgeSeconds == null ? 'NO TICK YET' : 'STALE',
  };
}
