# TradeX Master Feature Checklist

Status is based on code on `feat/modular-smc-engine`. TradeX is designed as enterprise-grade private software for one owner, running locally. A checked item means an implementation exists; it does not mean live broker credentials, data entitlements or optional external services have been independently verified.

Legend:
- [x] Implemented in the current branch.
- [~] Partially implemented; the remaining scope is described.
- [ ] Not implemented yet.

## 1. Platform foundation and data integrity
- [x] Dark React + Vite dashboard and Django REST backend.
- [x] Selectable Upstox / Yahoo Finance market-data providers.
- [x] No demo or synthetic market-price fallback; selected-provider failures are surfaced.
- [x] Shared provider adapter used by market, SMC and options services.
- [x] Provider-health endpoint reports selected source, supported capabilities and latest returned NIFTY candle timestamp.
- [x] Upstox GET requests use bounded retries for timeouts, HTTP 429 and transient 5xx responses; 401/403/429 errors have clearer messages.
- [~] Validate Upstox credentials, instrument keys, entitlements, rate limits and every endpoint with the user's live account.
- [~] Show request latency, last-success timestamps and stale-data warnings consistently across all workspaces.
- [~] Yahoo Finance now has bounded retries, explicit unavailable errors and a process-local circuit breaker with a single half-open recovery probe; provider-wide request budgets remain a possible local resilience improvement; distributed circuit state is unnecessary for the single-process personal install.
- [x] Add environment-driven PostgreSQL DATABASE_URL and Redis cache configuration; SQLite and LocMem remain local defaults.
- [x] Local configuration uses environment variables for secrets; local SQLite/LocMem defaults are supported. PostgreSQL/Redis remain optional upgrades, not requirements for personal use.
- [~] Structured JSON request logs include request ID, method, path, status and duration without query strings or request bodies; database/cache readiness endpoint is implemented. A local activity/audit history now records provider changes, manual market refreshes, watchlist changes, local price-alert lifecycle and journal entries; it is searchable, filterable, exportable, capped at 500 events and redacts credential-like metadata. Distributed tracing and multi-host observability remain intentionally out of scope.

## 2. Market overview and market breadth
- [x] Provider-backed index and equity quotes, historical OHLCV candles, sector averages and watchlist.
- [x] Advance/decline counts for the provider-returned tracked universe.
- [x] Sector heatmap with constituent breadth, leaders and laggards.
- [x] Extended 20-session internals: new highs/lows, latest-bar volume versus prior 20-session average, up-volume share and relative strength versus NIFTY 50.
- [x] Internals report requested/received/eligible/failed coverage and do not estimate missing symbols.
- [~] Index board includes NIFTY 50, BANK NIFTY, SENSEX, INDIA VIX and a provider-resolved GIFT/global-index feed where available; complete FINNIFTY/MIDCPNIFTY/global coverage remains dependent on provider instrument support.
- [~] Full-NSE cash-equity quote breadth is implemented for Upstox with 500-key batching, coverage reporting, advancers/decliners, up/down traded volume and current-session day-high/day-low counts. Yahoo remains tracked-universe only; official exchange breadth and genuine 52-week new highs/lows still require a separate historical/reference source.
- [x] Add official 2026 NSE equity/F&O holiday list, Muhurat special-session marker, and timezone-aware calendar-based session estimate.
- [x] Apply NSE/CMTR/72260 cash-equity-only 15 January 2026 addendum and report cash-equity versus F&O session estimates independently.
- [~] Future years are shown unavailable until their official NSE circular is incorporated; automatic holiday updates, F&O expiry calendar and broader event calendar remain pending.
- [x] Watchlist CRUD, persisted sorting/column preferences and local one-shot above/below price alerts with optional browser notifications are implemented; alerts evaluate only on fresh provider snapshots or fresh per-instrument Upstox ticks.
- [~] Overview market snapshot has configurable 0/15/30/60/120/300-second refresh policy (Yahoo is rate-limited to at least 60 seconds), preserves last-known provider data on refresh failure, and shows age-based stale warnings; Market Breadth, Options Chain, Options Scanner and Expiry Analytics now have separate persisted Off/1m/5m/15m policies, provider-aware minimum intervals, last-good snapshot retention and stale warnings; other independently fetched workspaces still need their own policies.

## 3. Charts and technical analysis
- [x] OHLC chart and Smart Money overlays.
- [x] EMA, SMA, RSI, MACD, VWAP, ATR, Bollinger Bands, stochastic, ADX / DI, Supertrend, approximate volume-profile nodes and pivot levels in the SMC engine.
- [x] Multi-timeframe SMC context across supported candle intervals.
- [x] Configurable EMA 20/50, session VWAP and Bollinger (20,2) overlays; visibility preferences persist in browser storage.
- [x] Hover crosshair reports selected candle OHLC and cursor price; user-drawn horizontal price levels persist per symbol.
- [x] Persistent user chart drawings: horizontal levels, two-point trendlines, Fibonacci retracement levels and price/time rectangles.
- [x] Persistent two-up/four-up multi-chart layouts, linked timeframe controls and timestamp-synchronized crosshairs.
- [x] Horizontal levels, trendlines, Fibonacci retracements, rectangles, persistent two-up/four-up layouts, linked timeframes and synchronized crosshairs.
- [x] Per-symbol Classic, Trend, Intraday, Volatility and All-indicator chart templates, custom EMA periods and Bollinger period/deviation settings are saved per symbol.
- [~] Cursor-based historical candle pagination for Upstox and Yahoo is implemented and connected to the chart's Load older candles control; provider retention windows still bound available history. TradeX applies no additional split/dividend adjustment; Yahoo requests raw OHLC and corporate-action discontinuities remain possible.
- [x] Add optional Upstox V3 Protobuf streaming worker, Redis Channels fanout, reconnect/backoff, heartbeats, authenticated ASGI browser subscriptions and a server-side instrument allowlist.
- [x] Overview stream panel shows only received ticks, last-tick freshness, worker heartbeat and explicit not-running/unsupported-provider states.
- [x] One authenticated browser WebSocket connection is shared through a React market-data context; dashboard equities, the selected chart's live LTP and options-chain rows consume exact-instrument V3 ticks only while their received timestamps are within 30 seconds, otherwise retaining the provider snapshot.
- [~] The opt-in Upstox smoke command covers REST, V3 authorization and optional one-contract WebSocket tick checks; bounded exponential reconnect backoff now retains retry history until a 30-second stable connection; owner-side live entitlement/Redis run, full option-contract subscription coverage, multi-worker connection orchestration, and load/backpressure testing remain pending; Yahoo remains REST-only.

## 4. Smart Money Concepts (SMC)
- [x] Modular SMC engine with validated OHLCV, confirmed pivots, ATR displacement, order-block lifecycle, BOS/CHoCH, FVG and liquidity sweeps.
- [x] SMC scanner with custom symbol universe, bias/score/relative-volume/fresh-order-block filters and configurable score weights.
- [x] Authenticated saved SMC scan configurations.
- [x] Multi-timeframe analysis and historical order-block-retest research endpoint.
- [x] Add equal-high/equal-low liquidity-pool candidates with resting/swept status and a recent confirmed-swing premium/discount/equilibrium dealing-range context.
- [x] Timestamp-aware NSE session context: current/previous session high-low, 15-minute opening range and sweeps of previous-session extremes where provider timestamps support it.
- [~] Broader time-of-day windows for non-NSE sessions and richer multi-session profiles remain pending.
- [x] Cost-aware OB-retest backtest accepts explicit round-trip spread, per-side slippage, per-unit fees, point value, risk budget and quantity step; reports gross/net R and P&L.
- [~] Historical bid/ask, queue position, liquidity, partial-fill execution simulation, corporate actions and survivorship bias remain unmodeled; actual Upstox fills are now viewable from the broker's historical-trades API, while costs remain user-entered assumptions.
- [x] User-scoped SMC event alerts, trigger history and opt-in email delivery use the shared alert subsystem.
- [x] Add authenticated user-scoped SMC review journal with provider-derived event snapshots, thesis, invalidation condition, tags, outcome, review status and notes.
- [x] Add a separate market-follow-through measure from the next 2–50 provider candles after capture; report favourable/adverse/flat against the saved directional bias without changing the manual outcome.
- [x] Add authenticated on-demand evaluation API and `evaluate_smc_reviews` management command for scheduled updates.
- [x] Add structured entry/invalidation/support/resistance/target/note price annotations to each review and render them as horizontal levels on the matching symbol chart for the signed-in owner.
- [x] Add private owner-scoped SMC screenshot evidence: PNG/JPEG/WebP validation, 5 MB size and image-dimension limits, up to five attachments per review, authenticated download/delete and file cleanup on review deletion.
- [x] Add authenticated inline screenshot previews using temporary browser object URLs (no public media URL or unauthenticated image path).
- [x] Private screenshot evidence is stored under local `MEDIA_ROOT` and served only through authenticated owner-scoped endpoints. Local backup/restore guidance and configurable retention remain useful personal-data safeguards; screenshot OCR/annotation assistance is optional.
- [~] Live NIFTY CE/PE scanner API and Options Terminal workspace support momentum, high-activity, OI build-up, IV, near-ATM, high/low-IV, OI-unwinding and volume/OI-surge screens; authenticated saved configurations and configurable ranking weights/thresholds are implemented. Scanner browser E2E coverage remains pending.

## 5. NIFTY options terminal
- [x] Upstox NIFTY option chain; Yahoo mode explicitly reports unsupported chain data.
- [x] Chain normalization, ATM strike, PCR, OI totals, highest OI strikes and max pain.
- [x] Successful Upstox chain reads are stored as append-only snapshots with a 15-minute duplicate guard.
- [x] Chain-history endpoint and UI for archived chain and selected contract history; history starts at the first local capture and does not backfill old exchange data.
- [x] Options History has a persisted Off/1/5/15-minute refresh policy; while the history workspace is open, it requests a fresh Upstox chain before reloading the append-only archive, validates the response shape, prevents overlapping captures, preserves the last good archive on failure and rejects responses for superseded filters. Yahoo explicitly reports archived Upstox history as unsupported.
- [x] Upstox option-contract master with CE/PE, expiry, strike, lot size, tick size, freeze quantity and validation.
- [x] Contract Master has a separate persisted Off/1h/6h/12h/24h refresh policy, active only while its workspace is open; refreshes are Upstox-only, validate required contract fields and duplicate instrument keys, preserve the last valid snapshot on failure, and show data age/stale status. Yahoo explicitly reports unsupported contract data.
- [x] Broker-returned Greeks where present and Black–Scholes–Merton Greek calculator.
- [x] Bounded spot/volatility Greeks sensitivity surface.
- [x] Strategy presets including long call/put, vertical spreads, straddle, strangle, iron condor and butterfly; preset legs use actual loaded chain prices in the UI.
- [x] Expanded presets with short call/put, short straddle/strangle, put butterfly, iron butterfly and call/put ratio backspreads.
- [x] Multi-leg payoff scenarios for up to eight option legs.
- [x] User-rate-driven brokerage, exchange, STT, GST, SEBI and stamp-duty estimate; rates are not guessed.
- [x] ATM IV, expected move, historical volatility and observed archived IV Rank/Percentile when the minimum history threshold is met.
- [x] Strike-window selection and CSV export for displayed chain rows.
- [x] Side-by-side expiry payoff/risk comparison API and UI for current strategy versus a selected preset, including unlimited-risk and breakeven reporting.
- [~] Calendar/diagonal spreads now have a separate multi-expiry time-value model: expired legs use intrinsic value and unexpired legs use BSM mark-to-model with user-supplied per-leg IV. Covered calls/protective puts with equity legs are now supported in the expiry payoff/risk calculator; stock entry prices and quantities are manually supplied and never auto-filled from the NIFTY option chain.
- [~] Official broker margin estimate is available through Upstox; liquidation estimates and auto-updated statutory/broker charge schedules remain unavailable.
- [~] Live chain timestamp and actual Upstox entitlement behavior must be checked with the user's connected account.

## 6. AI and ML intelligence
- [x] XGBoost NIFTY underlying-direction classifier with chronological partitions, untouched holdout metrics and optional SHAP feature explanations.
- [x] CE / PE / NO TRADE recommendation with rationale and entry, stop-loss and three risk-multiple targets. Entry uses ask only when the option passes liquidity gates; no LTP fallback.
- [x] Broker-snapshot option-chain archive used to build same-contract next-observation premium-return training samples.
- [x] Separate XGBoost option-premium regression pipeline with chronological 70/15/15 time partitions, boundary-label purging, minimum history gates and holdout metrics.
- [x] Premium forecast endpoint and Options Terminal controls; it abstains until enough real Upstox archive history and an artifact exist.
- [~] Premium forecast horizon is the next retained snapshot for the same instrument key, not a fixed-time or expiry-price forecast. It is not a probability or trade instruction.
- [~] Model metadata includes provider, expiry filter, feature list, training time, sample span and holdout metrics; full artifact version registry and drift dashboard remain.
- [x] Add optional local SHAP feature attribution to the top ten options-premium forecasts; missing SHAP or explanation errors do not block forecasts.
- [~] Separate volatility forecasting, confidence intervals, calibration, regime detection and model-drift monitoring remain pending.
- [x] User-scoped paper-signal ledger stores CE/PE recommendation snapshots and tracks subsequent NIFTY underlying direction over a configurable candle horizon.
- [x] Track distinct post-signal fresh V3 option bid snapshots for the same instrument key against the captured entry ask; calculate premium mark-change percentage and positive/negative/flat status after the configured observation horizon.
- [~] Premium tracking remains an indicative bid-vs-ask mark comparison, not execution/fills, net P&L or realised returns. Read-only Upstox executed fills are available in Broker Fills; private idempotent fill import and explicit entry/exit linking to owner-scoped NIFTY option journal trades now calculate weighted-average broker-fill gross realised P&L. Official Upstox aggregate segment-period trade charges are now viewable; the charges API does not provide per-trade allocation, so individual fill-linked net P&L still uses user-entered journal charges. Execution slippage attribution and deeper prediction-performance attribution remain pending.
- [x] Recommendation requires fresh Upstox V3 Full Market Quotes snapshots (default max age 60 seconds), positive/non-crossed bid/ask, configured spread ceiling, displayed depth, traded volume and OI.
- [x] Recommendation requires all five option Greeks (IV, delta, gamma, theta, vega) to be present and within valid ranges; missing or invalid fields force NO TRADE.
- [x] UI displays exchange snapshot timestamp/age, spread, depth, volume/OI and all five Greeks; option-chain retrieval time is not substituted for quote freshness.
- [~] Thresholds are configurable defaults, not exchange-mandated liquidity rules. SHAP is attribution, not causal proof or probability.
- [x] Keep automatic order placement disabled; AI remains recommendation-only.

## 7. Risk management and trade planning
- [x] Risk-budget position sizing, lot rounding and daily-loss / exposure guardrails.
- [x] Manual portfolio Greeks aggregation for up to 50 positions using user-entered contract multipliers.
- [x] Read-only Upstox NIFTY CE/PE position-to-Greeks pipeline: matches actual net broker quantities to the current contract master, uses per-expiry option chains and timestamp-validated V3 quotes, and excludes stale/unmatched positions explicitly.
- [x] Read-only multi-underlying NSE/BSE equity/index derivatives exposure: matches broker positions to the official F&O instrument master, requests Upstox V3 option Greeks in documented batches, uses fresh V3 exchange quotes for derivatives and underlying marks, and includes futures with unit delta.
- [x] Cash-equity and ETF sector concentration using TradeX's local static stock-universe metadata; unlisted broker symbols remain explicitly UNCLASSIFIED.
- [x] Combined broker cash-equity market value and supported derivative delta-notional dashboard, with gross/net exposure, position-level rows and explicit partial coverage when either asset class is missing.
- [x] Broker-synced NIFTY CE/PE stress testing reuses only fresh eligible positions, current broker LTP marks, actual net quantities and option-chain IV; stress calculations remain read-only and never submit orders.
- [x] Option recommendation entry, stop-loss and three targets.
- [x] Scenario payoff builder, exact strategy max-profit/max-loss analysis, unlimited-call-tail risk detection and breakeven calculations.
- [x] Net-P&L-after-user-entered-charges estimates; strategy risk profile clearly reports that max-profit/max-loss figures are before charges.
- [x] Portfolio Greeks and spot/IV/time-decay stress testing are implemented for manually entered positions with current mark premiums; the new live broker Greeks endpoint handles only eligible NIFTY CE/PE positions and is not broker margin, liquidation value or a full portfolio stress model.
- [x] Add authenticated provider-backed daily-return correlation matrix for 2–12 user-selected symbols, with timestamp alignment, per-pair observation counts and explicit missing/insufficient-data states.
- [x] Optional signed user-weighted portfolio risk: gross-normalized weights, historical volatility, concentration HHI, effective number of positions and per-symbol variance contribution using complete aligned daily returns.
- [x] Read-only Upstox positions/long-term holdings API and portfolio UI are implemented behind a staff/username allowlist; NIFTY CE/PE broker quantities feed model-based Greeks and stress scenarios.
- [x] Add broker-synced NSE/BSE cash-equity and ETF concentration analysis using actual signed quantities and broker-reported marks, combining duplicate instrument keys across holdings and short-term positions. Missing/invalid marks are excluded without Yahoo or synthetic fallback.
- [~] Account entitlement/static-IP validation remains pending. Sector labels are limited to local static STOCK_UNIVERSE metadata; unlisted symbols are unclassified. Provider-backed weighted portfolio VaR/Expected Shortfall is available when users supply symbols and signed weights through the correlation endpoint; it is not broker-holdings VaR. Broker-synced parallel percentage-shock stress reports separate equity, index, currency and commodity-futures derivative P&L; currency/commodity futures use independent same-percentage shocks, not a historically calibrated joint scenario. Private daily broker snapshots and empirical holdings VaR/Expected Shortfall include matched cash-equity/ETF, equity/index F&O and currency/commodity futures when quote units remain stable across snapshots (95% requires 60 and 99% requires 100 valid weekday intervals). Read-only broker margin estimates cover supported open F&O positions and hypothetical mixed equity/index, currency and commodity-futures baskets; they are not liquidation estimates. Debt and interest-rate derivatives remain excluded; liquidation analysis remains pending. Provider-Greek vega/theta volatility/time-decay scenarios are implemented for fresh supported option positions.
- [x] Per-user risk policy supports max daily/weekly realized loss, max journal entries/day, cooldown, max exposure and manual kill switch; risk sizing is blocked when guards trip.
- [~] Guardrails use the manual options journal and do not see unjournaled trades or open/unrealized P&L.
- [x] Add authenticated, user-scoped named risk presets with validation, duplicate-name protection, edit/delete and explicit apply to the active risk policy.
- [x] Add authenticated named per-strategy risk budgets (risk percentage cap, max daily realized loss, max open journal trades, enable/disable, edit/delete) and enforce them in the risk calculator.
- [x] Link each manual options journal trade to a validated strategy preset ID separately from free-text setup notes so per-strategy budgets can match entries; legacy exact setup-ID labels remain supported.
- [x] Official Upstox NIFTY hypothetical basket margin estimate uses the read-only `/v2/charges/margin` endpoint with contract-master validation, lot/freeze checks and no order placement. Live broker portfolio margin now submits validated current open F&O positions to the same read-only endpoint, with explicit exclusions for unsupported positions and a 20-leg safety cap; owner-side live entitlement/response validation remains pending.

## 8. Alerts, journal and portfolio
- [x] Authenticated user-scoped Smart Alerts for underlying price, option premium, PCR, OI and IV.
- [x] One-shot trigger events and authenticated alert history; database-enforced one-event-per-alert uniqueness and row-locked rechecks prevent duplicate triggers when browser and scheduled checks overlap.
- [x] In-app alert polling while the Options Terminal is open.
- [x] Cron-ready `check_option_alerts` Django command with a process lock for scheduled checks while the browser is closed.
- [x] Add a scheduled `evaluate_paper_signals` Django command for background outcome updates; operator scheduling is still required.
- [x] Manual NIFTY option trade journal with entry/exit premiums, quantities, charges, notes and setup label.
- [x] Journal metrics: win rate, realized net P&L, average win/loss, expectancy, profit factor and maximum drawdown.
- [~] The scheduled worker requires optional local cron/task scheduling and a persistent database; no hosted scheduler is needed.
- [x] Add opt-in email notifications per alert, persisted delivery status, attempt count, one-minute retry and stale-SENDING recovery through the scheduled worker.
- [~] SMS/push channels, delivery provider receipts, richer notification preferences and exactly-once delivery across multiple hosts remain pending.
- [x] equity/index options journal supports user-scoped tags, review status/notes, linking trades to owned paper signals, and an attribution summary grouping manual closed-trade P&L with underlying outcomes and premium-mark statuses.
- [x] Add private owner-scoped options trade screenshot evidence: PNG/JPEG/WebP validation, 5 MB and 32 MP limits, up to five attachments per trade, authenticated preview/download/delete endpoints, safe response headers and file cleanup when evidence or parent trade is deleted.
- [~] Deeper statistical attribution remains pending. Local private media storage is implemented; optional retention controls and documented encrypted backups are personal-data safeguards.
- [x] Live read-only Upstox holdings/positions snapshot, NIFTY CE/PE Greeks and stress, NSE/BSE cash-equity/ETF sector concentration, multi-underlying equity/index F&O Greeks and combined cash/derivative delta-notional exposure are integrated with the portfolio workspace.
- [~] Account entitlement/static-IP verification, unclassified sector coverage, debt/interest-rate derivatives and liquidation risk remain pending. Broker-synced price-shock, volatility/time-decay stress, historical VaR and read-only multi-asset margin estimates are available for supported products; currency/commodity futures are included where provider metadata and quote-unit validation permit.

## 9. Security, compliance and reliability
- [x] Token-authenticated personal endpoints and per-user ownership filters for alerts, journal records and saved SMC/options scans.
- [x] Restrict shared server-configured Upstox margin and portfolio endpoints to staff or explicitly allowlisted TradeX usernames.
- [x] DRF anonymous and authenticated request throttling is configured.
- [~] Frontend token storage and auth lifecycle need end-to-end security review and stronger browser storage/session protections.
- [x] Enable secure session/CSRF cookies, same-site defaults, clickjacking/content-type/referrer headers and localhost-only development origins; do not expose the local development server publicly.
- [~] Review local token expiry/rotation, browser storage and localhost-only CSRF/CORS settings; avoid exposing the development server to public networks.
- [~] Add user-ownership tests for saved options scanner configurations, journal reviews and paper-signal linking alongside existing SMC/options flows; a complete permission matrix and security regression suite for every user-owned endpoint remain pending.
- [x] Dependency, secret and Python static-analysis CI scans (pip-audit, npm audit, Gitleaks and Bandit) are implemented and pass on the latest validated PR head.
- [~] Confirm the user's personal Upstox API permissions, static-IP requirements, market-data entitlements and applicable data-use terms.
- [x] Add local SQLite/private-data/media backup and guarded restore commands with archive validation, SQLite integrity checks and pre-restore safety backup. `.env` remains deliberately excluded and must be stored separately in an encrypted vault; migration validation is still a manual upgrade step.
- [ ] Complete accessibility, keyboard navigation, responsive behavior and browser compatibility review.

## 10. Testing and release readiness
- [x] Backend Django tests and frontend Vite build passed on earlier commits in this branch; current chart-overlay/crosshair changes are awaiting CI.
- [x] Streaming tests cover WebSocket auth, allowlists, subscribe/unsubscribe, tick fanout, headers and decoding real Upstox V3 Protobuf packet structures.
- [x] Add portfolio-correlation tests for return calculation, pairwise timestamp alignment, minimum observation count, unavailable symbols and authentication.
- [x] Add weighted portfolio tests for HHI, effective positions, volatility, variance contribution and missing-date abstention.
- [x] Add API and evaluator tests for paper-signal capture, user scoping, abstention behavior, new-candle gating and outcome labels.
- [x] Add SMC review-journal API tests for provider snapshot capture, user scoping, manual outcome updates, and bullish/bearish/neutral candle follow-through.
- [x] Deterministic tests cover provider behavior, SMC analytics, options analytics/risk, journal/alerts, market internals calculations and Upstox retry policy.
- [x] Latest-head backend/frontend CI and security workflows pass, including the private journal screenshot evidence changes.
- [~] Add frontend unit coverage for shared market tick batching, freshness validation and provider-snapshot-preserving quote overlays; broader component/integration tests and browser-based end-to-end workflows remain pending.
- [~] Add local opt-in `smoke_upstox_live` command for REST, instrument-master, NIFTY quote/candle, V3 authorization and optional decoded WebSocket tick checks; command is disabled by default and no credentials/one-time URLs are logged or stored in CI. Actual entitlement and market-hours execution remains an owner-side check.
- [ ] Add load, timeout, retry, concurrency, reconnect and stale-data tests.
- [ ] Complete manual QA for Upstox and Yahoo modes, including market-hours and closed-market behavior.
- [ ] Complete local security review, personal Upstox entitlement verification and performance testing on the target MacBook.

## Next implementation priorities

1. Run live Upstox + Redis smoke tests, then add browser E2E, load/backpressure and reconnect tests for the streaming gateway.
2. Extend calendar support when new official NSE circulars are published; add full-universe market breadth using an entitled source.
3. Extend the broker risk view with broader sector metadata coverage, non-equity derivatives where supported, and unified margin/liquidation analysis; validate all live endpoints with the owner's Upstox entitlements.
4. SMC screenshot evidence, chart annotations and automated post-event review outcomes; extend execution realism only when historical quote data is available.
5. Expand paper-signal review into option-premium outcome attribution; add model registry and drift monitoring.
6. Local notifications, local backup/restore, security review and focused end-to-end workflows.

## Current release boundary

This branch is a substantial enterprise-grade private trading workstation foundation, not a broker-certified execution system. Data completeness depends on provider entitlements and tracked symbols. Options history is collected prospectively from successful Upstox chain reads; Yahoo Finance is not used as an options-chain substitute. Premium forecasts use the next retained snapshot horizon. Paper-signal outcomes score subsequent NIFTY underlying direction only and are not option-premium returns or realized P&L. The AI is recommendation-only and no order is sent to a broker.
- [x] Broker portfolio risk workspace supports persisted Off/1/5/15-minute synchronization while the workspace is open; refreshes combined cash-equity/ETF/derivatives exposure, fresh NIFTY position Greeks and stress scenarios together, prevents overlapping refreshes, and retains last successful results on provider/API failures.

- [x] Combined portfolio sector and asset-class aggregation across cash holdings and supported equity/index derivatives (sector metadata remains explicitly unclassified when unknown).

- [x] Upstox cross-asset derivatives risk covers equity/index options and futures plus MCX commodity and NSE/BSE currency futures; commodity/currency futures require a valid broker position multiplier and fresh exchange quote; unsupported option/rate products remain explicitly excluded.

- [x] Shared live-feed workspace synchronization: browser-received tick freshness is the common source for stream health, watchlist prices/alerts, charts, options quotes and SMC selected-symbol LTP; breadth displays stream health separately while retaining REST aggregate snapshots.

- [x] Cross-asset parallel percentage stress reports derivative P&L separately for equity, index, currency and commodity futures; unsupported currency/commodity options and interest-rate derivatives remain excluded, and gross-return denominator is recomputed from eligible fresh marks only.

- [x] Extend private daily broker snapshot history to supported MCX commodity and NSE/BSE currency futures, retaining normalized broker quantities and quote units; exclude historical intervals when quote units are missing or change between snapshots.

- [x] Add a read-only Upstox broker portfolio margin estimate for currently open supported F&O positions, validating official instrument-master membership, supported segment/product, and lot-size multiples; report omitted cash/unsupported/stale product positions and cap each broker request at 20 legs. No order placement or Yahoo/demo fallback.

- [x] Live broker portfolio margin refresh policy: persisted Off/5/15-minute interval, active only while the Portfolio Margin workspace is open and Upstox is selected, overlap prevention, last-success age/stale warning, and last-good estimate retention on refresh failure.

- [x] Add authenticated Upstox Fund and Margin V3 account snapshot with cash and pledged available-to-trade balances, margin-used breakdown, realised/unrealised loss, unsettled profit and unavailable pledged collateral; validate numeric fields, retain unknown values as unavailable (never zero-fill), and report the documented 12:00 AM–5:30 AM IST maintenance window.

- [x] Add a broker margin cross-check that compares only a complete Upstox open-F&O calculator estimate with broker-reported cash plus pledged margin-used totals; partial estimates are withheld and the UI explains why account-used margin can differ (orders, delivery, MTF and account activity).

- [x] Add a read-only Broker Fills workspace backed by Upstox historical trades across EQ/FO/COM/CD/MF, with 3-financial-year date validation, segment filters, pagination, per-row validation and explicit no-P&L/no-tax-lot limitations.


- [x] Generalize official Upstox margin estimator from NIFTY-only baskets to validated multi-expiry NSE/BSE equity/index options and futures plus MCX commodity and NSE/BSE currency futures; expose searchable F&O contract master, lot/freeze validation and per-leg broker margin results.

- [x] Import validated Upstox executed fills into a private, owner-scoped local table with idempotency by broker trade ID; explicitly link same-contract entry/exit fills to a journal trade, validate side/strike/expiry/quantity, and calculate weighted-average fill-derived gross realised P&L separately from journal prices.

- [x] Add read-only Upstox official trade-charge breakdown by segment and one Indian financial-year date range; show brokerage, GST, STT, stamp duty and other aggregate charges in Broker Fills without falsely allocating account-level totals to individual journal trades.

- [x] Generalize the private options journal and broker-fill reconciliation to validated equity/index underlying symbols beyond NIFTY; paper-signal links must match the journal underlying.

- [x] Add a separate calendar/diagonal spread scenario engine with per-leg expiry, IV and entry premium; expired legs use intrinsic value, unexpired legs use Black-Scholes-Merton repricing at a selected target date, and gross/net-after-supplied-charges scenarios are shown with explicit model limitations.

- [x] Extend expiry payoff and exact risk-profile calculation to equity/ETF legs; add covered-call and protective-put presets with finite/unlimited tail-risk detection from signed stock plus call quantities. Equity prices remain manually entered and the NIFTY chain is never reused as a stock quote.
