export const MARKET_WIDGET_REFRESH_OPTIONS = [0, 60, 300, 900];

export function normalizeMarketWidgetRefreshInterval(value, provider = 'upstox') {
  const requested = Number(value);
  const fallback = provider === 'yahoo' ? 300 : 60;
  const valid = MARKET_WIDGET_REFRESH_OPTIONS.includes(requested) ? requested : fallback;
  if (provider === 'yahoo' && valid > 0 && valid < 300) return 300;
  return valid;
}

export function getMarketWidgetFreshness(updatedAt, now = Date.now(), provider = 'upstox', hasData = true) {
  const timestamp = updatedAt instanceof Date ? updatedAt.getTime() : new Date(updatedAt).getTime();
  const ageSeconds = Number.isFinite(timestamp) ? Math.max(0, Math.floor((now - timestamp) / 1000)) : null;
  const staleAfterSeconds = provider === 'yahoo' ? 900 : 180;
  return {
    ageSeconds,
    staleAfterSeconds,
    isStale: Boolean(hasData && (ageSeconds == null || ageSeconds > staleAfterSeconds)),
  };
}
