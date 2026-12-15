# TradeX — Market Intelligence Platform

TradeX is a personal market-analysis workspace for Indian equities. It combines provider-sourced market data with price-action analytics, chart overlays, an order-block scanner, exchange-published institutional activity, a watchlist and a trading journal.

## Included

### Frontend (`frontend/`)
- React + Vite dashboard with a dark, responsive layout.
- Switchable market-data source: **Upstox** or **Yahoo Finance**. The selection is saved in this browser.
- Market overview, indices, provider-backed equity quotes, bullish/bearish ranking and sector averages.
- OHLC chart with order-block, BOS/CHoCH, fair-value-gap and liquidity-sweep overlays.
- Smart Money Map and (when Upstox is selected) displayed bid/ask depth ladder.
- NSE-published institutional cash flows, participant positioning, and bulk/block deal disclosures.
- Authenticated watchlist and trading journal, with local browser storage for offline personal notes.

### Backend (`backend/`)
- Django + Django REST Framework API and SQLite by default.
- Two real-data providers only: Upstox and Yahoo Finance.
- Provider-specific market overview and historical candle endpoints.
- Price-action heuristics for candidate order blocks, BOS/CHoCH, FVGs and liquidity sweeps.
- Standalone, reusable Smart Money Concepts engine with validated candles, confirmed swing pivots, ATR displacement, zone lifecycle, EMA/RSI/MACD/VWAP context, a ranked scanner, multi-timeframe confluence and a conservative historical OB-retest study.
- The SMC engine consumes the currently selected Upstox or Yahoo Finance provider through the shared market-data service; it does not create a second broker connection or fabricate fallback candles.
- Upstox bid/ask depth snapshots; Yahoo Finance does not provide an equivalent order-book feed through this adapter.

For personal local operation, backup/restore and security guidance, see [Private Workstation Operations](docs/LOCAL_PRIVATE_WORKSTATION.md).

## Run locally

Prerequisites: Node.js 20+ and Python 3.10+.

### 1. Configure and run the backend

```bash
cd backend
python -m venv .venv

# macOS / Linux
source .venv/bin/activate

# Windows PowerShell
# .venv\\Scripts\\Activate.ps1

pip install -r requirements.txt
cp ../.env.example ../.env
python manage.py migrate
python manage.py runserver 127.0.0.1:8000
```

The API health check is `http://127.0.0.1:8000/api/health/`.

### 2. Run the frontend

Open a second terminal:

```bash
cd frontend
cp .env.example .env
npm install
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/api` requests to Django.

**TradeX no longer supplies sample prices or generated sample candles.** If a selected provider is unavailable, market cards and charts show an explicit provider error and no substitute price series.

### 3. Configure Upstox

For personal, read-only market analysis, generate an **Analytics Token** in Upstox Developer Apps → Analytics. The official token is free, read-only and valid for one year. It supports market quotes, historical data and WebSocket market data without a static IP. It cannot place, modify or cancel orders.

Keep the token private and store it only in the root `.env` file:

```dotenv
MARKET_DATA_PROVIDER=upstox
UPSTOX_ACCESS_TOKEN=your_upstox_analytics_token
```

A standard OAuth access token is a different credential type and normally expires at 3:30 AM the following day. TradeX uses Upstox V3 quotes and historical candles. Displayed order-book depth is available only when Upstox is selected.

Official guide: https://upstox.com/developer/api-documentation/analytics-token/

### 4. Yahoo Finance mode

Yahoo Finance mode uses the open-source `yfinance` Python package. **No Yahoo API key is required.** Select **Yahoo Finance** from the data-source switch in the TradeX dashboard; the choice is stored in this browser and applied to quotes, candles and price-action analytics.

Important limitations:
- `yfinance` is not affiliated with, endorsed by or vetted by Yahoo.
- Its documentation says the Yahoo Finance API is intended for personal use and describes the package as a research/educational tool.
- Yahoo quotes and intraday history may be delayed, rate-limited or unavailable.
- Yahoo mode does not supply the Upstox bid/ask depth ladder. The depth panel explains this limitation instead of fabricating depth values.

Read the yfinance disclaimer and Yahoo terms before using downloaded data: https://ranaroussi.github.io/yfinance/

### Switching providers and failure behavior

Use the **Data Source** selector in the dashboard header to choose:
- **Upstox** — quotes, historical candles and available market depth (requires `UPSTOX_ACCESS_TOKEN`).
- **Yahoo Finance** — quotes and historical candles (no API key).

TradeX does not automatically switch providers behind your back. If the selected source fails, it clears that source's market snapshot and displays the error. Choose the other provider in the selector to retry with it. This avoids mixing stale or invented prices with real data.

The Institutional Flow page is a separate feed of exchange-published NSE daily FII/DII cash flows, participant-wise F&O open interest and disclosed bulk/block deals. Those values are not a real-time record of every institution's individual trades and are independent of the selected quote provider.

## API routes

Pass `?provider=upstox` or `?provider=yahoo` to market-data endpoints. If omitted, the backend uses `MARKET_DATA_PROVIDER` from the root `.env`.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/health/` | Application liveness check |
| GET | `/api/market/provider-health/?provider=upstox` | Probe the selected provider and report the latest returned NIFTY candle timestamp |
| GET | `/api/market/calendar/?year=2026` | Published NSE cash-equity and F&O holidays plus special sessions; years outside the verified dataset return an explicit unavailable response |
| GET | `/api/market/session-status/` | Calendar-based NSE session estimate in Asia/Kolkata; not an exchange live-status feed |
| GET | `/api/market/breadth/?provider=upstox` | Advance/decline statistics for the tracked stocks with available quotes |
| GET | `/api/market/sector-heatmap/?provider=upstox` | Sector averages, constituent breadth, leaders and laggards |
| GET | `/api/market/market-internals/?provider=upstox` | 20-session highs/lows, volume expansion and relative strength versus NIFTY for eligible tracked symbols |
| GET | `/api/market/overview/?provider=upstox` | Indices, equities, sectors and source metadata |
| GET | `/api/market/stocks/?provider=yahoo&side=bullish&q=sbi` | Filtered provider-backed stock list |
| GET | `/api/market/candles/SBIN/?provider=yahoo&interval=15min&outputsize=60` | Historical OHLC candles |
| GET | `/api/market/order-blocks/SBIN/?provider=upstox` | Candidate order-block zones |
| GET | `/api/market/structure/SBIN/?provider=yahoo` | Order blocks, BOS/CHoCH, FVG and liquidity-sweep candidates |
| GET | `/api/market/order-flow/SBIN/?provider=upstox` | Upstox displayed bid/ask depth snapshot |
| GET | `/api/smc/analyze/SBIN/?provider=upstox&interval=15min` | Full reusable SMC analysis, indicators and validated candles |
| GET | `/api/smc/scan/?provider=yahoo&interval=15min` | Ranked SMC scan across the selected provider's tracked universe |
| GET | `/api/smc/multi-timeframe/SBIN/?provider=upstox&intervals=5min,15min,1h,4h` | Multi-timeframe bias, score, support and resistance comparison |
| GET | `/api/smc/backtest/SBIN/?provider=upstox&interval=15min` | Historical order-block retest study with explicit simulation limits |
| GET/POST | `/api/smc/review-journal/` | Authenticated personal SMC analysis snapshot, thesis and review journal |
| PATCH/DELETE | `/api/smc/review-journal/{id}/` | Update review status/outcome/notes or delete an owned review |
| PATCH | `/api/smc/review-journal/{id}/` | Update thesis, invalidation condition, tags and up to 20 structured price annotations |
| POST | `/api/smc/review-journal/evaluate/` | Evaluate pending review price follow-through using only new provider candles |
| GET/POST | `/api/smc/review-journal/{id}/evidence/` | List or upload private review screenshots (PNG/JPEG/WebP, max 5 MB each; up to five per review) |
| GET/DELETE | `/api/smc/review-journal/evidence/{id}/` | Download or delete owner-only private review evidence |
| GET | `/api/market/institutional/` | NSE-published institutional activity |
| POST | `/api/auth/register/` | Create account |
| POST | `/api/auth/login/` | Login |
| POST | `/api/auth/logout/` | Revoke current token |
| GET/POST/DELETE | `/api/account/watchlist/` | Manage saved symbols |
| GET/POST | `/api/account/journal/` | Read/create journal entries |
| DELETE | `/api/account/journal/{id}/` | Delete a journal entry |

Pass the account token as `Authorization: Token <token>` for authenticated routes.

## Smart Money Engine

The SMC engine is a separate Django app (`backend/smc/`) with a pure analytics core (`engine.py`), a provider adapter (`services.py`), API views and tests. Other TradeX features can reuse `analyze_symbol`, `scan_market` and `backtest_symbol`; the frontend exposes shared functions in `frontend/src/features/smc/api.js`. The dedicated **Smart Money Engine** workspace is separate from the existing Order Blocks page, while the chart overlays consume the same SMC analysis endpoint.

Other backend features can request the engine without knowing which broker is selected:

```python
from smc.services import analyze_symbol, scan_market

analysis = analyze_symbol("SBIN", provider_name="upstox", interval="15min")
scanner = scan_market(provider_name="yahoo", interval="1h", symbols="SBIN,RELIANCE,INFY")
```

Frontend features should use the shared client rather than duplicating endpoint strings:

```javascript
import { getSMCAnalysis, getSMCMultiTimeframe } from "../features/smc/api";

const analysis = await getSMCAnalysis("SBIN", { provider, interval: "15min" });
const context = await getSMCMultiTimeframe("SBIN", { provider });
```

The engine also groups confirmed swing points into equal-high/equal-low liquidity pools and reports price location in a recent confirmed swing dealing range (premium, discount or equilibrium). These remain OHLCV-derived candidate context, not confirmed resting orders or exchange liquidity. When provider timestamps are parseable as NSE intraday times, it also reports the latest and prior session high/low, a 09:15–09:30 opening range and candidate sweeps of the previous session extremes; unavailable timestamps are reported as unavailable rather than inferred. The authenticated SMC review journal is available from **Smart Money Engine → SMC signal review journal**. Saving a review captures a fresh provider-backed analysis snapshot (bias, setup score, reference price, support/resistance and recent OB/BOS/FVG/sweep candidates), together with the user's thesis, invalidation condition and tags. Users can later record a review status, an outcome label and review notes. The record is a research/review artifact, not a trade fill, execution report or realized P&L. Structured price annotations (entry, invalidation, support, resistance, target and note levels) are saved with the review and rendered as horizontal overlays on the matching symbol chart. Review screenshots can be attached as private PNG/JPEG/WebP evidence (max 5 MB each, five per review). Uploads are validated by image signature and decoded dimensions, stored under `MEDIA_ROOT` without a public media URL, and served only by authenticated owner-checked preview/download routes. The journal supports inline previews, downloads and deletion; deleting a screenshot or parent review deletes its stored file. Screenshots are stored as user-provided evidence only; TradeX does not OCR or automatically interpret their contents.

Review records can be evaluated on demand in the workspace or by scheduling `python manage.py evaluate_smc_reviews` in cron/task scheduling. The evaluator measures the close-to-close move after the selected number of new provider candles and compares it with the saved bullish/bearish bias. It does not change the manual review outcome. It does not model fills, option premiums, brokerage, taxes or realized P&L.

The scanner's score is a rule-based confluence ranking, not a probability of profit. The OB retest backtest assumes midpoint entry on the first order-block retest and stop-first handling when target and stop are both touched in one candle. It accepts user-entered round-trip spread, per-side slippage and per-unit fees, and can size units from a risk budget, point value and quantity step. Those are assumptions, not historical bid/ask or actual execution data. Liquidity, queue position, partial fills, corporate actions and survivorship bias remain excluded. It must not be treated as evidence of future profitability. The engine does not identify institutional order ownership, and it does not execute trades.

## Before deploying publicly

- Keep both data sources limited to uses permitted by their terms and exchange entitlements.
- Upstox's API usage policy permits private-use analysis but does not permit redistributing Upstox market data to other users.
- The yfinance project documents Yahoo Finance API use as personal-use only; do not expose Yahoo-derived market data as a public feed without the required rights.
- Set `DJANGO_DEBUG=false`, a strong unique `DJANGO_SECRET_KEY`, and explicit `DJANGO_ALLOWED_HOSTS` / `CORS_ALLOWED_ORIGINS`.
- Configure `DATABASE_URL` for PostgreSQL and `REDIS_URL` for a shared Redis cache (both optional locally; SQLite/LocMem remain the defaults). Installations include `dj-database-url`, `psycopg[binary]` and `django-redis`.
- In production, set a unique `DJANGO_SECRET_KEY` (minimum 40 characters), `DJANGO_DEBUG=false`, explicit `DJANGO_ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, and `CSRF_TRUSTED_ORIGINS`. HTTPS redirect and secure cookies are enabled by default when debug is false. Configure HSTS only after HTTPS is verified.
- Set `DJANGO_SECURE_PROXY_SSL_HEADER=true` only behind a trusted reverse proxy that overwrites `X-Forwarded-Proto`. Do not trust that header from arbitrary clients.
- Configure persistent backups, database migrations, process supervision and a single scheduled host for the alert worker.
- For SMC review and options trade screenshots, configure `MEDIA_ROOT` as a private persistent volume with restricted filesystem access and backups. Do not expose this directory through a public static/media server; files are delivered only by authenticated, owner-checked TradeX endpoints.

## Analytics and risk note

The market-structure engine uses OHLC price-action heuristics to propose candidate order blocks, swing breaks, fair-value gaps and liquidity sweeps. Bid/ask depth is visible resting liquidity; orders can be modified or cancelled and the feed does not identify the beneficial owner. These features do **not** prove actual institutional orders, guarantee future price movement or constitute investment advice. Yahoo Finance data is not a guaranteed real-time exchange feed.


## NIFTY Options Terminal (new modular app)

The options workspace is isolated in `backend/ai_options/` and `frontend/src/features/options/`. It reuses the selected market-data provider through `market.services.get_provider`; it does not create another credential store.

### Available endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/options/chain/?provider=upstox` | Upstox NIFTY option chain, ATM, PCR, OI and max-pain analytics; successful reads are archived |
| GET | `/api/options/contracts/?provider=upstox` | Broker contract master with strike, CE/PE, expiry, lot size, tick size and freeze quantity |
| GET | `/api/options/history/?provider=upstox&expiry=YYYY-MM-DD` | Archived chain snapshots and selected contract history |
| GET | `/api/options/greeks/?spot=...&strike=...&days=...&iv=...&type=CE` | Black–Scholes–Merton Greeks (IV as annual decimal) |
| GET | `/api/options/greeks/surface/?spot=...&strike=...&days=...&iv=...&type=CE` | Bounded spot/volatility sensitivity surface |
| GET | `/api/options/strategy/presets/` | Common strategy structures and relative strike offsets |
| POST | `/api/options/strategy/payoff/` | Expiry payoff scenarios for up to eight option legs |
| GET | `/api/options/strategy/presets/` | Same-expiry option-only strategy templates |
| POST | `/api/options/strategy/compare/` | Side-by-side expiry scenarios and risk profiles for 2–8 user-priced strategies |
| POST | `/api/options/strategy/charges/` | Estimated brokerage, exchange, STT, GST, SEBI and stamp charges using user-supplied rates |
| GET/POST/DELETE | `/api/options/alerts/` | User-scoped smart alert management (authentication required) |
| POST | `/api/options/alerts/check/` | Evaluate active alerts against the selected provider |
| GET | `/api/options/alerts/events/` | Authenticated history of triggered alerts |
| GET | `/api/options/expiry/?provider=upstox` | Days to expiry, ATM IV, expected move, historical volatility and observed archived IV statistics |
| POST | `/api/options/risk/calculate/` | Risk-budget sizing, lot rounding and daily-loss/exposure guardrails |
| GET/PATCH | `/api/options/risk/settings/` | Read/update global per-user loss, exposure, cooldown and kill-switch policy |
| GET/POST | `/api/options/risk/presets/` | List/create named personal global risk-policy presets |
| PATCH/DELETE | `/api/options/risk/presets/{id}/` | Update/delete an owned risk-policy preset |
| POST | `/api/options/risk/presets/{id}/apply/` | Apply a saved preset to the active risk policy |
| GET/POST | `/api/options/risk/strategy-budgets/` | Manage named per-strategy risk percent, daily loss and open-trade limits |
| PATCH/DELETE | `/api/options/risk/strategy-budgets/{id}/` | Update/delete a user-owned strategy budget |
| POST | `/api/options/portfolio/greeks/` | Model-based aggregation of manually entered option positions |
| POST | `/api/options/portfolio/stress/` | Reprice manually entered positions across spot, IV and time-decay shocks using BSM |
| POST | `/api/options/portfolio/correlation/` | Authenticated pairwise-aligned daily-return correlation matrix for 2–12 provider-resolved symbols |
| GET/POST | `/api/options/journal/` | Authenticated manual options journal and performance summary | The journal stores a dedicated optional strategy preset ID separately from free-text setup notes, so strategy risk budgets can match records reliably.
| POST | `/api/options/journal/{id}/close/` | Close a journal record with actual exit premium and charges |
| DELETE | `/api/options/journal/{id}/` | Delete a user-owned journal record |
| GET/POST | `/api/options/journal/{id}/evidence/` | List or upload private trade screenshots (PNG/JPEG/WebP, max 5 MB; up to five per trade) |
| GET/DELETE | `/api/options/journal/evidence/{id}/` | Preview or delete owner-only private trade evidence |
| POST | `/api/options/ai/train/` | Train NIFTY XGBoost from selected-provider historical candles |
| GET | `/api/options/ai/recommendation/?provider=upstox` | CE / PE / NO TRADE recommendation using timestamped V3 contract snapshots, complete option Greeks and liquidity gates |
| GET/POST | `/api/options/paper-signals/` | Authenticated paper-signal log and outcome summary |
| POST | `/api/options/paper-signals/evaluate/` | Evaluate NIFTY direction and distinct fresh V3 bid snapshots for saved contracts |
| POST | `/api/options/ai/premium/train/` | Train a next-observation premium-return model from archived real Upstox chain snapshots |
| GET | `/api/options/ai/premium/forecast/?provider=upstox` | Forecast next retained observation returns for current contracts when a qualified model exists |

### Optional ML environment

Install the optional model stack from the backend directory:

```bash
pip install -r requirements-ml.txt
python manage.py runserver 127.0.0.1:8000
```

Open **Options Terminal → AI Assistant → Train / refresh XGBoost model** after the provider is configured. Training uses a chronological 70/10/20 train/validation/untouched-holdout split with no shuffle and a two-sample purge at each boundary to prevent the two-bar forward label crossing partitions; it reports holdout accuracy, balanced accuracy and log loss. Features use historical OHLCV; the label is a two-bar underlying direction class. The reported class scores are **not calibrated probabilities** and are not option-premium return forecasts. SHAP explanations are emitted when SHAP is installed.

The separate options-premium regressor is trained only from the archived Upstox option-chain snapshots and predicts the next retained observation for the same contract (label gap capped at 30 minutes). When SHAP is installed, the forecast endpoint includes local feature attributions for up to the top ten ranked forecasts. These attributions explain the model output only; they are not causal effects, probabilities, or standalone trade signals. SHAP failure is reported per forecast without suppressing the underlying regression result.

### Data and safety boundaries

- Upstox is the only option-chain and option-contract master adapter in this implementation. The chain endpoint is broker-sourced; the UI labels it as a broker snapshot and does not claim a guaranteed streaming quote timestamp.
- Yahoo Finance mode explicitly reports the NIFTY option chain as unavailable. Yahoo data is not silently substituted for broker options.
- If Upstox rejects the option-contract/chain request because of token scope, entitlement, rate limits or API availability, TradeX returns an unavailable state and no fabricated contracts.
- AI output is recommendation-only. There is no order placement route in this module. A directional score is not a calibrated probability or a guarantee.
- AI contract selection now requires two-sided positive bid/ask, non-crossed quotes, configurable maximum spread, minimum displayed bid/ask depth, traded volume and open interest. Missing or failing fields cause `NO TRADE`; defaults are configurable with `TRADEX_OPTIONS_*` variables in `.env`.
- Entry uses the broker ask only; it never silently substitutes LTP. The 25% premium stop and 1R/2R/3R targets are mechanical risk levels, not forecast price targets.
- The documented option-chain response does not include a per-contract quote timestamp. TradeX marks quote freshness as unverifiable and shows fetch time separately; fetch time is not evidence that the quote itself is fresh. Confirm the current contract quote manually before considering any trade. See the [Upstox option-chain response fields](https://upstox.com/developer/api-documentation/get-pc-option-chain/).
- Greeks from the chain are broker-provided where present. The standalone BSM calculator documents its European-option, constant-volatility and dividend-free assumptions.
- Model artifacts are written under `backend/ai_options/artifacts/` and ignored by Git. Retrain locally with your own provider feed; do not commit credentials or private market data.



Default AI contract-quality gates are maximum snapshot age 60 seconds, maximum spread 5%, minimum open interest 1,000, minimum traded volume 100 and minimum displayed best-bid/best-ask quantities of 1 each. All five Greeks (IV, delta, gamma, theta and vega) must also be present and valid. The recommendation endpoint fetches the selected chain's contract instrument keys through Upstox Full Market Quotes V3 (up to 500 keys per request) and uses that response's exchange snapshot timestamp and D0 book depth; it does not infer freshness from the option-chain retrieval time. Missing, stale or unverifiable V3 snapshots, missing depth or incomplete Greeks cause NO TRADE. These are configurable research safeguards rather than exchange rules; change them only with an understood reason. The underlying option-chain API by itself does not include a per-contract quote timestamp. See [Upstox option-chain documentation](https://upstox.com/developer/api-documentation/get-pc-option-chain/) and [Full Market Quotes V3](https://upstox.com/developer/api-documentation/get-full-market-quote-v3/).

### Options archive, IV history and advanced tools

Every successful Upstox option-chain read is now retained as an append-only snapshot in the configured TradeX database. The Chain History workspace can show full-chain captures or a selected strike/CE-PE mark history. History begins when this version is deployed and the chain API is called; it does not backfill old exchange data. The archive supports observed ATM IV Rank and IV Percentile for a selected expiry once at least two observations exist. Those statistics are only as representative as the captured observations and should not be treated as a full IV history series until enough sessions have been collected.

The Greeks workspace includes a Black–Scholes–Merton sensitivity surface. It is a model scenario grid, not a broker margin engine. The Strategy Builder can load common structures using strikes and premiums returned in the currently loaded option chain. The Charges tab requires the user to enter their current broker and statutory schedule; TradeX does not guess rates and labels the result as an estimate. No margin estimate is displayed in the absence of a supported broker/exchange margin source.

The portfolio stress endpoint requires a current mark premium for every manually entered position. It reports only the best/worst tested scenarios over the selected shock grid, not theoretical maximum loss or broker margin. Each mark-to-scenario P&L uses Black–Scholes–Merton assumptions. The Market Breadth workspace derives advance/decline and sector information only from the returned tracked-stock universe. Its extended 20-session internals endpoint computes new highs/lows, volume expansion and relative strength only where the selected provider returns at least 21 valid daily candles. It is not complete exchange-wide market breadth. Provider Health probes historical NIFTY candles and reports the latest returned timestamp; a successful probe is not proof of a live streaming quote.

### Running alerts when the browser is closed

TradeX includes a scheduled Django command that evaluates active alerts for all users, records one-shot trigger events, and uses a local process lock to prevent overlapping runs on the same host. Schedule it during market hours with cron or an equivalent task scheduler. Example on macOS/Linux (replace paths with your own):

```cron
* * * * 1-5 cd /path/to/Tradex/backend && /path/to/Tradex/backend/.venv/bin/python manage.py check_option_alerts >> /path/to/Tradex/backend/option-alerts.log 2>&1
```

Run a one-time manual check with:

```bash
cd backend
source .venv/bin/activate
python manage.py check_option_alerts
```

The worker checks the existing provider and saved alert conditions; it does not place orders. It also dispatches queued email notifications for alerts where the user explicitly enabled **Email me when this alert triggers**. Delivery status and up to three attempts are recorded in alert history; failed deliveries retry after one minute, and stale in-progress deliveries can be recovered. The scheduler must be configured by the deployment owner and must run on a host with a persistent database and working provider credentials. For multi-instance deployments, use a shared persistent database and coordinate scheduling so only one worker host runs the command. In local DEBUG mode, emails are printed to the backend console. For actual delivery, configure `EMAIL_BACKEND`, `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS` and `DEFAULT_FROM_EMAIL` in `.env`. SMS and push delivery are not configured.


Paper-signal evaluation is separately scheduled with `python manage.py evaluate_paper_signals`. It measures two outcomes independently. Underlying direction consumes only new provider-returned NIFTY candles. Option-premium tracking follows the exact saved instrument key and compares the original entry ask with later **distinct, fresh Upstox V3 bid snapshots**; a premium observation is counted only when its exchange snapshot timestamp is newer than the prior observation. The premium status resolves after the configured number of fresh snapshots as positive, negative or flat. This is an indicative exit-side mark change only—not an order fill, realized return, net P&L or evidence of profitability; charges, taxes, slippage, quantity and execution are not inferred. If the contract expires or fresh quotes are unavailable, the premium track remains pending or reports unavailable rather than inventing a mark. Run this command on the same persistent database as the TradeX API.


### NSE calendar

TradeX currently bundles the official 2026 NSE equity and equity-derivatives holiday list, transcribed from circulars NSE/CMTR/71775 and NSE/FAOP/71777 dated December 12, 2025, plus the January 12, 2026 cash-equity-only addendum NSE/CMTR/72260 for the Maharashtra Municipal Corporation election on January 15. The dashboard reports cash-equity and F&O session estimates separately, so a cash-only addendum is not incorrectly applied to F&O. The Market Calendar workspace shows holidays, the announced Diwali Muhurat special session and a local-time session estimate. It does not guess future-year holidays: a year is marked unavailable until an official list is added. NSE may revise the schedule or publish separate special-session timings; check the exchange's latest circular before planning a trade. [NSE holidays](https://www.nseindia.com/resources/exchange-communication-holidays).


The strategy library provides common single-expiry option structures and an expiry payoff/risk calculator. Calendar and diagonal spreads are excluded from the expiry-only comparison because separate expiries require time-value repricing; covered calls and protective puts require an underlying-equity leg that this options-only builder does not model. Naked short calls can have unlimited loss, which the risk profile labels explicitly.


### Upstox V3 streaming (optional, read-only)

The Overview page includes a live-tick panel for signed-in users. It is supplied by an optional backend worker which receives Upstox V3 Protobuf ticks and broadcasts only server-allowlisted instruments through an authenticated TradeX WebSocket. Yahoo Finance remains REST/historical-only in this adapter. A stream connection is not guaranteed to receive ticks outside exchange sessions.

**Prerequisites:** Redis, an Upstox access token with the required market-data entitlement, and the optional Upstox SDK.

1. Install the base backend dependencies and streaming decoder:

```bash
cd backend
source .venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-streaming.txt
```

2. Start Redis in another terminal (Homebrew example):

```bash
brew services start redis
redis-cli ping
```

3. In the repository root `.env`, configure the token and the allowlist. Keep the token private and do not commit this file:

```dotenv
MARKET_DATA_PROVIDER=upstox
UPSTOX_ACCESS_TOKEN=your_upstox_access_token
REDIS_URL=redis://127.0.0.1:6379/1
TRADEX_STREAM_INSTRUMENT_KEYS=NSE_INDEX|Nifty 50,NSE_INDEX|Nifty Bank,NSE_INDEX|India VIX
```

4. Start Django through ASGI (not the WSGI-only deployment entry point) from `backend/`:

```bash
daphne config.asgi:application -b 127.0.0.1 -p 8000
```

5. In another backend terminal, start the Upstox feed worker. Its subscription is limited to the configured instrument allowlist:

```bash
cd backend
source .venv/bin/activate
python manage.py stream_upstox_market_data --mode full
```

Use `--mode ltpc` for last-traded-price/close-only updates. The worker reconnects with bounded backoff and responds to WebSocket heartbeats. Stop it with Ctrl+C.

6. Start the frontend as usual:

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`, sign in, and view **Overview → Upstox live market stream**. The Vite development proxy forwards `/ws/` to Django ASGI. If the worker is not running, Redis is unreachable, the token/entitlement is invalid, or the instrument is not in the allowlist, the panel reports that state rather than showing placeholder ticks.

The stream worker is separate from the REST market-data provider and requires Redis for cross-process fanout. The current allowlist defaults to NIFTY 50, BANK NIFTY and India VIX; change it only to valid Upstox instrument keys that your account is entitled to receive. To stream tracked equities, add their exact `NSE_EQ|...` instrument keys from the Upstox instrument master. To stream option-chain contracts, copy the exact keys shown in **Options Terminal → Contract Specs** into the same comma-separated variable, then restart the worker. TradeX's shared browser connection subscribes only to the server allowlist; a contract absent from it remains a broker REST snapshot and is explicitly labelled as having no fresh contract tick. Keep the full-mode subscription within the worker's configured 1,500-instrument cap and your Upstox account's entitlement limits; prioritize the symbols and strikes you actively monitor. Upstox V3 documents binary Protobuf messages, the required `Authorization` and `Accept: */*` headers, connection/subscription limits and heartbeat pings. TradeX enforces its own smaller browser allowlist and does not expose the broker token to the browser. [Official Upstox V3 feed documentation](https://upstox.com/developer/api-documentation/v3/get-market-data-feed/).

**Validation boundary:** CI can test the ASGI consumer, authentication, allowlist and normalized message helpers, but actual Upstox connectivity, instrument permissions, Redis operation and live tick delivery must be smoke-tested with your own credentials and environment. This worker is market-data-only; it cannot place orders.


### Portfolio correlation and concentration context

The Options Terminal **Correlation** workspace lets a signed-in user compare two to twelve symbols using up to 120 daily candles from the currently selected Upstox or Yahoo Finance provider. The workspace also accepts signed percentage weights in the same symbol order and reports gross-normalized portfolio volatility, concentration HHI, effective number of positions and per-symbol variance contribution when every symbol has enough common dates. Returns are aligned by Asia/Kolkata session date, and each matrix cell reports its actual paired-observation count. A pair is shown as unavailable when it has fewer than 20 aligned returns or no return variance; symbols with missing provider data remain explicitly unavailable. Weighted risk requires at least 20 dates shared by all weighted symbols, so one missing symbol or an incomplete calendar can make the weighted result unavailable even while pairwise correlations are still shown. TradeX does not fill missing closes, invent returns, infer portfolio weights or claim the matrix is a forecast. This is historical correlation context only and does not replace broker holdings or position-risk aggregation.


### Strategy-specific risk budgets

Strategy-specific budgets apply a saved maximum risk percentage, daily realized-loss cap and maximum open journal-entry count to a selected preset. A matching journal entry must select that preset ID; arbitrary free-text setup notes do not count as a match. Legacy rows whose setup text exactly equals the preset ID remain compatible. These controls affect new position sizing only and use journaled trades, not broker-synced orders or positions.

### Broker holdings historical VaR

The broker aggregate-risk endpoint stores one sanitized weekday snapshot per Asia/Kolkata date when the user opens the broker risk view; weekend dates are skipped; the local management command can capture it unattended. Snapshots are written atomically under `backend/private_data/broker_portfolio_snapshots/` with restrictive local file permissions; the directory is excluded from Git. Back up this private directory with the local database and `.env` backup, and do not upload it to a public repository or shared storage.

Historical broker VaR and Expected Shortfall cover supported NSE/BSE cash-equity/ETF holdings plus matched NSE/BSE equity/index F&O contracts with broker marks. Each interval marks prior-session signed quantities using matching next-session broker marks, requires at least 80% gross-notional coverage, and skips gaps longer than three calendar days. The 95% estimate requires 60 valid intervals and the 99% estimate requires 100. Open the broker aggregate-risk workspace at least once on each trading session to accumulate snapshots. For unattended local collection, run `cd backend && python manage.py capture_broker_portfolio_snapshot` after the market session using your configured Upstox credentials; schedule that command on weekdays with your own macOS `launchd` job if desired. Missing sessions, corporate actions, dividends, intraday trades, external cash flows and expired or unmarked derivative contracts can make this estimate incomplete; it is not account-NAV VaR, margin or a loss guarantee.

### Historical candle pagination and corporate actions

The chart workspaces request provider-backed OHLC candles through `GET /api/market/candles/<symbol>/?interval=15min&outputsize=180&provider=upstox`. The response includes `has_more` and `next_before`; pass that exact ISO-8601 timestamp as `before` to request the next older page. The chart's **Load older candles** control follows this cursor and merges pages by candle timestamp so periodic latest-page refreshes do not discard already loaded history.

Page sizes are bounded to 10–500 candles. Provider retention and interval limits still apply: Upstox and Yahoo have different maximum historical windows, and Yahoo intraday retention is shorter for finer intervals. Empty final pages end pagination; no missing candles are synthesized.

TradeX applies no additional corporate-action adjustment. Yahoo OHLC is requested with `auto_adjust=False` and `actions=False`; Upstox provider-native OHLC is passed through. Splits, bonuses, dividends and other corporate actions can therefore leave discontinuities or provider-specific differences. Verify and account for corporate actions before comparing long historical windows or evaluating strategy/backtest returns across an event date.

### Full-NSE market breadth

The Market Breadth workspace offers a separate **Full NSE cash equities** scope when Upstox is selected. It loads the NSE cash-equity instrument master and fetches exchange quote snapshots in batches of at most 500 keys, with a 60-second server cache. The response reports universe coverage, advancers/decliners/unchanged, net advances, advancing/declining traded volume and the count of quotes at the current session high/low. Partial quote coverage is shown explicitly.

This is a quote-snapshot breadth calculation, not an official NSE breadth feed. The current V3 quote snapshot does not provide the 52-week high/low history needed to calculate genuine 52-week breakouts; those fields remain unavailable. Yahoo mode stays limited to TradeX's tracked symbol list and is not presented as full-exchange coverage.

### Local backup and restore

Stop the Django backend before restoring. From the backend directory:

```bash
python manage.py backup_local_data
```

The command creates a mode-restricted `backups/tradex-local-backup-*.tar.gz` containing a consistent SQLite backup, `private_data/` broker history and `MEDIA_ROOT` files. The archive and destination directory are created with owner-only permissions where the OS supports them. The `.env` file is deliberately excluded; store a separate copy in a password manager or encrypted vault and never commit it.

To restore, first stop the backend and verify the archive path:

```bash
python manage.py restore_local_data /absolute/path/to/tradex-local-backup-YYYYMMDDTHHMMSSZ.tar.gz --confirm
```

Restore validates archive paths and file types, checks SQLite integrity, and creates a pre-restore safety archive if a current database exists. Existing private/media directories are retained as `.pre-restore` siblings as an additional local recovery copy. Recreate `.env` secrets separately, then run `python manage.py migrate` and start the backend. Keep backups on a private, encrypted disk; these files contain personal broker portfolio and evidence data.

### Opt-in Upstox live smoke test

The V3 worker obtains a fresh one-time WebSocket URI from Upstox's V3 feed-authorization endpoint before every reconnect. The URI is never printed or persisted; authorization/socket errors are logged without access tokens or one-time URL query strings.

From `backend/`, run a local REST and feed-authorization check only after configuring your own `UPSTOX_ACCESS_TOKEN`:

```bash
TRADEX_LIVE_SMOKE=1 python manage.py smoke_upstox_live
```

This checks the instrument master, NIFTY 50 candles, an Upstox quote, the tracked overview and V3 feed authorization. To also open a WebSocket and require a decoded NIFTY 50 tick, run during an active market session:

```bash
TRADEX_LIVE_SMOKE=1 python manage.py smoke_upstox_live --stream-seconds 15
```

The stream probe requires `requirements-streaming.txt` dependencies and a valid market-data entitlement. A closed market may produce no tick; rerun during market hours. If `REDIS_URL` is configured, the command also pings Redis. No token or authorized URI is written to CI, logs or the repository. The command is disabled unless `TRADEX_LIVE_SMOKE=1` is explicitly set in the local environment.

Official provider docs: [V3 feed authorization](https://upstox.com/developer/api-documentation/get-market-data-feed-authorize-v3/) and [V3 market data feed](https://upstox.com/developer/api-documentation/v3/get-market-data-feed/).

#### Stream reconnect behavior

The Upstox V3 worker uses bounded exponential reconnect backoff (1, 2, 4, 8, 16, then 30 seconds). Repeated short-lived connections do not reset retry history; it resets only after a connection remains open for at least 30 seconds. This protects the private workstation from rapid reconnect loops during upstream or local Redis/network instability.

### Broker portfolio volatility and time-decay stress

The broker aggregate-risk workspace includes a separate option-only vega/theta scenario grid for supported NSE/BSE equity and index CE/PE positions with fresh Upstox Greeks. It combines signed provider vega with absolute implied-volatility shocks of -10, -5, 0, +5 and +10 volatility points and signed provider theta over 0, 1, 2, 3 and 5 trading sessions. Scenarios that would push an option's implied volatility below zero exclude that option from that scenario.

This is a local linear sensitivity, not a full option repricing model. It assumes provider vega is applied per one absolute IV percentage point and provider theta per trading session. It does not reprice changes in gamma/delta/vega/theta, volatility skew/term structure, weekends/holidays, financing, margin or liquidation. The separate price-shock panel continues to show underlying delta/gamma sensitivity. No orders are placed.

Upstox's Option Greeks endpoint returns IV, vega, theta, gamma and delta for requested contracts; see the [official Option Greeks API documentation](https://upstox.com/developer/api-documentation/option-greek/).

### Local activity and diagnostics

The **Activity & diagnostics** workspace records local provider switches, manual market refresh outcomes, watchlist changes, local price-alert creation/removal/trigger events and journal entries. Events are stored in browser local storage, capped at 500, searchable/filterable, and exportable as JSON. Credential-like metadata keys and common token/password patterns are redacted before persistence. Activity history is not synced to the backend or another device.

Exported activity files may still reveal symbols and workflow details. Keep them private and do not attach them to public issues or repositories.
