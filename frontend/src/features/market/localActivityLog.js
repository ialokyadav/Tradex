const STORAGE_KEY = 'tradex_local_activity_log';
const MAX_EVENTS = 500;
const BLOCKED_METADATA_KEY = /(token|secret|password|authorization|credential|cookie|url|access.?key|api.?key)/i;

function defaultStorage() {
  try { return globalThis.localStorage; } catch { return null; }
}

function safeText(value, maxLength) {
  return String(value ?? '')
    .replace(/\bBearer\s+[^\s]+/gi, 'Bearer [redacted]')
    .replace(/(access_token|refresh_token|api_key|client_secret|authorization|token|secret|password)=([^&\s]+)/gi, '$1=[redacted]')
    .slice(0, maxLength);
}

function safeMetadata(metadata = {}) {
  if (!metadata || typeof metadata !== 'object' || Array.isArray(metadata)) return {};
  return Object.fromEntries(
    Object.entries(metadata)
      .filter(([key, value]) => !BLOCKED_METADATA_KEY.test(key) && ['string', 'number', 'boolean'].includes(typeof value))
      .slice(0, 12)
      .map(([key, value]) => [String(key).slice(0, 40), typeof value === 'string' ? safeText(value, 120) : value]),
  );
}

export function readActivityEvents(storage = defaultStorage()) {
  try {
    const parsed = JSON.parse(storage?.getItem(STORAGE_KEY) || '[]');
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter(item => item && typeof item.id === 'string' && typeof item.timestamp === 'string' && typeof item.message === 'string')
      .slice(0, MAX_EVENTS);
  } catch {
    return [];
  }
}

export function appendActivityEvent(type, message, metadata = {}, storage = defaultStorage(), now = new Date()) {
  const event = {
    id: now.getTime().toString(36) + '-' + Math.random().toString(36).slice(2, 9),
    timestamp: now.toISOString(),
    type: String(type || 'system').slice(0, 32),
    message: safeText(message || '', 200),
    metadata: safeMetadata(metadata),
  };
  try {
    const events = readActivityEvents(storage);
    storage?.setItem(STORAGE_KEY, JSON.stringify([event, ...events].slice(0, MAX_EVENTS)));
  } catch { /* Local storage is optional; diagnostics must never block trading UI. */ }
  return event;
}

export function filterActivityEvents(events, type = 'all', query = '') {
  const normalizedQuery = String(query || '').trim().toLowerCase();
  return (Array.isArray(events) ? events : [])
    .filter(event => type === 'all' || event.type === type)
    .filter(event => !normalizedQuery || (event.message + ' ' + JSON.stringify(event.metadata || {})).toLowerCase().includes(normalizedQuery))
    .sort((a, b) => String(b.timestamp).localeCompare(String(a.timestamp)));
}

export function clearActivityEvents(storage = defaultStorage()) {
  try { storage?.removeItem(STORAGE_KEY); } catch { /* Local storage is optional. */ }
}