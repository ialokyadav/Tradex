export const DASHBOARD_REFRESH_OPTIONS = [0, 15, 30, 60, 120, 300];

export function normalizeDashboardRefreshInterval(value, provider = 'upstox') {
  const requested = Number(value);
  const valid = DASHBOARD_REFRESH_OPTIONS.includes(requested) ? requested : 60;
  if (provider === 'yahoo' && valid > 0 && valid < 60) return 60;
  return valid;
}

export function getDashboardSnapshotFreshness(updatedAt, now = Date.now(), provider = 'upstox', hasData = true) {
  const timestamp = updatedAt instanceof Date ? updatedAt.getTime() : new Date(updatedAt).getTime();
  const ageSeconds = Number.isFinite(timestamp) ? Math.max(0, Math.floor((now - timestamp) / 1000)) : null;
  const staleAfterSeconds = provider === 'yahoo' ? 900 : 90;
  return {
    ageSeconds,
    staleAfterSeconds,
    isStale: Boolean(hasData && (ageSeconds == null || ageSeconds > staleAfterSeconds)),
  };
}
