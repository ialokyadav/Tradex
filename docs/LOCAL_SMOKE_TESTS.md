# TradeX local smoke tests

These checks are designed for the private local TradeX installation. They are read-only and never submit, modify or cancel broker orders.

## 1. Preflight without network calls

From the repository root:

```bash
cd backend
python manage.py smoke_test_tradex
```

This checks local configuration. If Redis is not configured, Redis and streaming checks are reported as skipped. No Upstox requests are made unless `--live` is supplied.

## 2. Check real Upstox REST data

Keep credentials in the repository-root `.env` file (which Django loads). Do not commit that file or paste the access token into source code.

Required settings:

```dotenv
UPSTOX_ACCESS_TOKEN=your-local-token
MARKET_DATA_PROVIDER=upstox
```

Run:

```bash
python manage.py smoke_test_tradex --live --symbol SBIN --interval 15min
```

This makes read-only Upstox requests for one quote and a short historical candle sample. It does not silently switch to Yahoo Finance. If the token is missing, expired or lacks access, the command reports the failure without printing the token.

You can change the symbol and interval, for example `--symbol RELIANCE --interval 1day`.

## 3. Check Redis and stream prerequisites

Install and start Redis locally if needed:

```bash
brew services start redis
redis-cli ping
```

Add the Redis URL and allowlisted instrument keys to the repository-root `.env`:

```dotenv
REDIS_URL=redis://127.0.0.1:6379/0
TRADEX_STREAM_INSTRUMENT_KEYS=NSE_INDEX|Nifty 50,NSE_INDEX|Nifty Bank,NSE_INDEX|India VIX
```

Then run:

```bash
python manage.py smoke_test_tradex --require-redis --require-stream
```

The command verifies a temporary Redis cache write/read/delete and a Redis Channels send/receive round-trip. It also verifies that the Upstox token and allowlisted stream instrument keys are configured. Temporary test keys/messages are not retained.

## 4. Start the actual read-only market stream

After the preflight passes, start the worker in a separate terminal:

```bash
cd backend
python manage.py stream_upstox_market_data --mode full
```

Use `--mode ltpc` for last-traded-price/close-only updates. Stop the worker with Ctrl+C. Check the TradeX Market Stream status panel for connection state, last message/tick timestamps, reconnects and publish errors.

The smoke command does **not** start or keep a WebSocket connection open. A successful Redis round-trip verifies the local distribution layer, not Upstox WebSocket entitlement or sustained feed stability. The actual worker status must be observed after it is started.

## 5. Troubleshooting

- `UPSTOX_ACCESS_TOKEN is not configured`: add a valid token to the local `.env` and rerun.
- Upstox returns 401/403: renew the token or verify the market-data API permissions for the account.
- Redis cache or Channels check fails: verify `redis-cli ping`, `REDIS_URL`, and that Django is using `django-redis` plus `channels-redis`.
- Stream prerequisites fail: verify the token, Redis URL, channel layer and `TRADEX_STREAM_INSTRUMENT_KEYS` allowlist.
- The quote succeeds but candles fail: check the symbol's Upstox instrument mapping and historical-data entitlement.

Yahoo Finance remains a separately selected provider; these checks never use it as a fallback for Upstox.
