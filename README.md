# TradeX — Market Intelligence Platform

TradeX is an original dark-mode trading analytics starter inspired by the *product patterns* of modern market dashboards. It is not a copy of another site's branding, copy or assets.

## Included

### Frontend (`frontend/`)
- Responsive public landing page with product features, workflow, early-access section and FAQs.
- React + Vite trading dashboard with responsive desktop/mobile layout.
- Market overview cards, bullish/bearish leaderboards, strength rankings and sector pulse.
- Selectable OHLC candlestick chart with time intervals and demand/supply overlay.
- Order-block scanner view, liquidity board search/filter, market X-Ray, watchlist and trading journal.
- Email/password registration and sign-in modal connected to the Django API.
- Local browser fallback for watchlist and journal when no account/API is available.

### Backend (`backend/`)
- Django + Django REST Framework API.
- Token registration/login/logout.
- Public market overview, stock list, candle, order-block and market-structure endpoints.
- Upstox V3 quotes/candles plus bid/ask depth snapshots and exchange-published institutional activity.
- Smart-money price-action overlays: candidate order blocks, BOS/CHoCH, fair-value gaps and liquidity sweeps.
- Authenticated watchlist and trading-journal endpoints backed by SQLite by default.
- Upstox market data by default; demo and Twelve Data providers are also available.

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

The API health check is `http://127.0.0.1:8000/api/health/` and the market overview is `http://127.0.0.1:8000/api/market/overview/`.

### 2. Run the frontend

Open a second terminal:

```bash
cd frontend
cp .env.example .env
npm install
npm run dev
```

Open `http://localhost:5173`.

Vite proxies `/api` requests to the Django server. If the backend is not running, the frontend still renders using its in-browser sample dataset. Authentication, backend candles and server-persisted account data require the backend.

### 3. Configure live market data

For this personal, read-only market-analysis build, generate an **Analytics Token** in Upstox Developer Apps → Analytics. The official Analytics Token is free, read-only and valid for one year. It supports market quotes, historical data and WebSocket market data without a static IP. It cannot place, modify or cancel orders. Keep it private and store it only in the root `.env` file:

```dotenv
MARKET_DATA_PROVIDER=upstox
UPSTOX_ACCESS_TOKEN=your_upstox_analytics_token
```

A regular OAuth access token is a separate credential type and normally expires at 3:30 AM the following day. TradeX currently uses Upstox V3 full market quotes and V3 historical candles for supported instruments. Sector changes are averages over the tracked stock universe, and strength labels are price-movement heuristics.

The Institutional flow page uses NSE-published daily FII/DII cash flows, participant-wise F&O open interest, and bulk/block deal disclosures. These are exchange-wide or disclosed daily figures, not a real-time feed of any one institution’s complete portfolio.

For a Twelve Data account/API key instead, edit the root `.env`:

```dotenv
MARKET_DATA_PROVIDER=twelvedata
TWELVEDATA_API_KEY=your_server_side_api_key
TWELVEDATA_EXCHANGE=NSE
TWELVEDATA_SYMBOLS=SBIN,AXISBANK,RELIANCE,INFY,HDFCBANK
```

Restart Django after changing the provider or token. If Upstox credentials are missing or expired, the API reports an error instead of silently returning sample market data. The dashboard labels its initial preview values as samples.

## API routes

| Method | Endpoint | Access | Purpose |
|---|---|---|---|
| GET | `/api/health/` | Public | Health check |
| GET | `/api/market/overview/` | Public | Indices, equities, sectors and source metadata |
| GET | `/api/market/institutional/` | Public | NSE FII/DII flows, participant positions, and bulk/block deals |
| GET | `/api/market/stocks/?side=bullish&q=sbi` | Public | Filtered stock list |
| GET | `/api/market/candles/SBIN/?interval=15min&outputsize=60` | Public | OHLC candle series |
| GET | `/api/market/order-blocks/SBIN/` | Public | Candidate order-block zones |
| GET | `/api/market/structure/SBIN/` | Public | Order blocks, BOS/CHoCH, FVG and liquidity-sweep candidates |
| GET | `/api/market/order-flow/SBIN/` | Public | Upstox bid/ask depth snapshot and displayed-depth imbalance |
| POST | `/api/auth/register/` | Public | Create account; returns token |
| POST | `/api/auth/login/` | Public | Login; returns token |
| POST | `/api/auth/logout/` | Token | Revoke current token |
| GET/POST/DELETE | `/api/account/watchlist/` | Token | Manage saved symbols |
| GET/POST | `/api/account/journal/` | Token | Read/create journal entries |
| DELETE | `/api/account/journal/{id}/` | Token | Delete a journal entry |

Pass the token as `Authorization: Token <token>` for authenticated routes.

## Before deploying publicly

- Set `DJANGO_DEBUG=false`, a strong unique `DJANGO_SECRET_KEY`, and explicit `DJANGO_ALLOWED_HOSTS` / `CORS_ALLOWED_ORIGINS`.
- Use PostgreSQL and persistent storage rather than SQLite for a multi-user production deployment.
- Serve the frontend over HTTPS and keep all market-data credentials only on the backend.
- Add provider-specific entitlement checks, API caching, request logging, monitoring, backups and account rate limits.
- Implement password reset, email verification, terms/privacy pages and account deletion before onboarding real users.
- Review the market-data provider's display and redistribution terms.

## Analytics and risk note

The market-structure engine uses OHLC price-action heuristics to propose candidate order blocks, swing breaks, fair-value gaps and liquidity sweeps. The order-flow endpoint summarizes visible bid/ask depth; displayed orders can be changed or cancelled and do not reveal the participant or beneficial owner. These features do **not** identify actual institutional orders, guarantee future price movement or constitute investment advice. The frontend's sample zones are illustrative. Do not use this starter as a live execution or trade recommendation system without validating the analytics and data pipeline independently.
