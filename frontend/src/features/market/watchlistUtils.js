export function sortWatchlistStocks(stocks, sortKey = 'symbol', direction = 'asc') {
  const multiplier = direction === 'desc' ? -1 : 1;
  return [...(stocks || [])].sort((left, right) => {
    const a = left?.[sortKey];
    const b = right?.[sortKey];
    if (typeof a === 'number' && typeof b === 'number') return (a - b) * multiplier;
    return String(a ?? '').localeCompare(String(b ?? ''), undefined, { numeric: true, sensitivity: 'base' }) * multiplier;
  });
}

export function shouldTriggerWatchlistAlert(alert, currentPrice) {
  if (!alert || alert.enabled === false || alert.triggeredAt) return false;
  const price = Number(currentPrice);
  const target = Number(alert.targetPrice);
  if (!Number.isFinite(price) || price <= 0 || !Number.isFinite(target) || target <= 0) return false;
  if (alert.direction === 'above') return price >= target;
  if (alert.direction === 'below') return price <= target;
  return false;
}

export function hasFreshWatchlistAlertPrice({ provider, snapshotFresh = false, receivedAt = null, now = Date.now() } = {}) {
  if (snapshotFresh) return true;
  if (provider !== 'upstox' || !receivedAt) return false;
  const timestamp = Date.parse(receivedAt);
  if (!Number.isFinite(timestamp)) return false;
  return Math.max(0, (now - timestamp) / 1000) <= 30;
}
