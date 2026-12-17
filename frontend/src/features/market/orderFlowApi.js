export async function fetchOrderFlow({ apiBase = '', symbol, provider, fetchImpl = fetch }) {
  const response = await fetchImpl(
    `${apiBase}/api/market/order-flow/${encodeURIComponent(symbol)}/?provider=${encodeURIComponent(provider)}`,
  );
  let payload;
  try {
    payload = await response.json();
  } catch {
    throw new Error('Order-flow service returned a non-JSON response.');
  }
  if (!response.ok) {
    throw new Error(payload.detail || 'Order-flow snapshot unavailable.');
  }
  return payload;
}
