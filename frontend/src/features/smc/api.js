const API = import.meta.env.VITE_API_BASE || '';

async function request(path, signal, options = {}) {
  const response = await fetch(API + path, { ...options, signal });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.detail || payload.error || 'SMC service request failed.');
  return payload;
}

function query(params) {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') search.set(key, String(value));
  });
  return search.toString();
}

export function getSMCAnalysis(symbol, { provider, interval = '15min', outputsize = 240, signal } = {}) {
  return request('/api/smc/analyze/' + encodeURIComponent(symbol) + '/?' + query({ provider, interval, outputsize }), signal);
}

export function scanSMC({
  provider,
  interval = '15min',
  symbols = [],
  limit = 40,
  filters = {},
  weights = {},
  signal,
} = {}) {
  return request('/api/smc/scan/?' + query({
    provider, interval, symbols: symbols.join(','), limit,
    bias: filters.bias || 'any',
    min_score: filters.min_score ?? 0,
    min_relative_volume: filters.min_relative_volume,
    require_fresh_ob: filters.require_fresh_ob ? 'true' : 'false',
    weight_structure: weights.structure ?? 35,
    weight_momentum: weights.momentum ?? 25,
    weight_volume: weights.volume ?? 20,
    weight_indicator_alignment: weights.indicator_alignment ?? 20,
  }), signal);
}

export function backtestSMC(symbol, { provider, interval = '15min', outputsize = 300, reward_risk = 2, max_hold = 30, spread_bps = 0, slippage_bps = 0, fee_per_unit_round_trip = 0, risk_budget, point_value = 1, quantity_step = 1, signal } = {}) {
  return request('/api/smc/backtest/' + encodeURIComponent(symbol) + '/?' + query({ provider, interval, outputsize, reward_risk, max_hold, spread_bps, slippage_bps, fee_per_unit_round_trip, risk_budget, point_value, quantity_step }), signal);
}


export function getSMCMultiTimeframe(symbol, { provider, intervals = ['5min', '15min', '1h', '4h'], outputsize = 180, signal } = {}) {
  return request('/api/smc/multi-timeframe/' + encodeURIComponent(symbol) + '/?' + query({ provider, intervals: intervals.join(','), outputsize }), signal);
}


export async function getSavedSMCScans(token) {
  return request('/api/smc/saved-scans/', undefined, {
    headers: { Authorization: `Token ${token}` },
  });
}

export async function saveSMCScan(payload, token) {
  return request('/api/smc/saved-scans/', undefined, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Token ${token}` },
    body: JSON.stringify(payload),
  });
}

export async function deleteSavedSMCScan(id, token) {
  const response = await fetch(API + '/api/smc/saved-scans/' + encodeURIComponent(id) + '/', {
    method: 'DELETE',
    headers: { Authorization: `Token ${token}` },
  });
  if (!response.ok && response.status !== 204) {
    const payload = await response.json().catch(() => ({}));
    throw new Error(payload.detail || 'Unable to delete saved SMC scan.');
  }
  return true;
}


export async function getSMCReviewJournal(token, filters = {}) {
  return request('/api/smc/review-journal/?' + query(filters), undefined, {
    headers: { Authorization: `Token ${token}` },
  });
}

export async function createSMCReview(payload, token) {
  return request('/api/smc/review-journal/', undefined, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Token ${token}` },
    body: JSON.stringify(payload),
  });
}

export async function updateSMCReview(id, payload, token) {
  return request('/api/smc/review-journal/' + encodeURIComponent(id) + '/', undefined, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json', Authorization: `Token ${token}` },
    body: JSON.stringify(payload),
  });
}

export async function deleteSMCReview(id, token) {
  const response = await fetch(API + '/api/smc/review-journal/' + encodeURIComponent(id) + '/', {
    method: 'DELETE',
    headers: { Authorization: `Token ${token}` },
  });
  if (!response.ok && response.status !== 204) {
    const payload = await response.json().catch(() => ({}));
    throw new Error(payload.detail || 'Unable to delete SMC review.');
  }
  return true;
}


export async function evaluateSMCReviews(token) {
  return request('/api/smc/review-journal/evaluate/', undefined, {
    method: 'POST',
    headers: { Authorization: `Token ${token}` },
  });
}


export async function uploadSMCReviewEvidence(reviewId, file, caption, token) {
  const form = new FormData();
  form.append('file', file);
  form.append('caption', caption || '');
  const response = await fetch(API + '/api/smc/review-journal/' + encodeURIComponent(reviewId) + '/evidence/', {
    method: 'POST',
    headers: { Authorization: `Token ${token}` },
    body: form,
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.detail || 'Unable to upload review screenshot.');
  return payload;
}

export async function downloadSMCReviewEvidence(evidenceId, token) {
  const response = await fetch(API + '/api/smc/review-journal/evidence/' + encodeURIComponent(evidenceId) + '/', {
    headers: { Authorization: `Token ${token}` },
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    throw new Error(payload.detail || 'Unable to download review screenshot.');
  }
  const disposition = response.headers.get('Content-Disposition') || '';
  const match = disposition.match(/filename="?([^";]+)"?/i);
  return {
    blob: await response.blob(),
    filename: match?.[1] || 'smc-review-screenshot',
  };
}

export async function deleteSMCReviewEvidence(evidenceId, token) {
  const response = await fetch(API + '/api/smc/review-journal/evidence/' + encodeURIComponent(evidenceId) + '/', {
    method: 'DELETE',
    headers: { Authorization: `Token ${token}` },
  });
  if (!response.ok && response.status !== 204) {
    const payload = await response.json().catch(() => ({}));
    throw new Error(payload.detail || 'Unable to delete review screenshot.');
  }
  return true;
}
