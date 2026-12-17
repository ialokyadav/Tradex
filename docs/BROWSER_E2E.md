# TradeX browser end-to-end tests

The frontend browser tests use Chromium and mocked API responses. They verify UI behavior without requiring an Upstox token, Redis server or broker account.

## Run locally

From the repository root:

```bash
cd frontend
npm ci
npm install --no-save --package-lock=false @playwright/test@1.56.1
npx playwright install chromium
npm run test:e2e
```

Playwright starts the Vite development server automatically on `127.0.0.1:5173`.

## Covered workflows

- Provider outage remains visible and does not display sample/fabricated prices.
- Corporate Actions page renders provider source, ISIN and event details.
- Four-chart workspace renders four instrument panels.
- Linked timeframe control propagates the selected interval to all charts.
- Raw/adjusted chart selection updates the candle request.
- Named chart templates save and apply per symbol.

## Scope and limits

These tests use deterministic mocked API responses. They validate browser navigation and frontend integration, not live market-data correctness, Upstox token permissions, Redis availability or sustained WebSocket delivery. Use `docs/LOCAL_SMOKE_TESTS.md` for local credentialed REST and Redis checks.
