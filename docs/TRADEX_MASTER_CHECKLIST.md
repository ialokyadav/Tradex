# TradeX Master Feature Checklist

Status is based on code on `main` and the active feature branch. TradeX is designed as enterprise-grade private software for one owner, running locally. A checked item means an implementation exists; it does not mean live broker credentials, data entitlements or optional external services have been independently verified.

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
- [~] Structured JSON request logs include request ID, method, path, status and duration without query strings or request bodies; database/cache readiness endpoint is implemented. A useful local activity/audit history and UI diagnostics remain potential improvements; distributed tracing and multi-host observability are intentionally out of scope.

## 2. Market overview and market breadth
- [x] Provider-backed index and equity quotes, historical OHLCV candles, sector averages and watchlist.
- [x] Advance/decline counts for the provider-returned tracked universe.
- [x] Sector heatmap with constituent breadth, leaders and laggards.
- [x] Extended 20-session internals: new highs/lows, latest-bar volume versus prior 20-session average, up-volume share and relative strength versus NIFTY 50.
- [x] Internals report requested/received/eligible/failed coverage and do not estimate missing symbols.
- [~] Index board includes NIFTY 50, BANK NIFTY, SENSEX, INDIA VIX and a provider-resolved GIFT/global-index feed where available; complete FINNIFTY/MIDCPNIFTY/global coverage remains dependent on provider instrument support.
- [ ] Add exchange-wide official breadth, new highs/lows and volume breadth across the full NSE universe.
- [x] Add official 2026 NSE equity/F&O holiday list, Muhurat special-session marker, and timezone-aware calendar-based session estimate.
- [x] Apply NSE/CMTR/72260 cash-equity-only 15 January 2026 addendum and report cash-equity versus F&O session estimates independently.
- [~] Future years are shown unavailable until their official NSE circular is incorporated; automatic holiday updates, F&O expiry calendar and broader event calendar remain pending.
- [~] Watchlist CRUD and symbol-price alert foundation exist; configurable sorting, columns and dedicated watchlist alert workflow remain.
- [ ] Add a configurable intraday market dashboard with per-widget refresh policy and consistent stale-feed indicators.

## 3. Charts and technical analysis
- [x] OHLC chart and Smart Money overlays.
- [x] EMA, SMA, RSI, MACD, VWAP, ATR, Bollinger Bands, stochastic, ADX / DI, Supertrend, approximate volume-profile nodes and pivot levels in the SMC engine.
- [x] Multi-timeframe SMC context across supported candle intervals.
- [x] Configurable EMA 20/50, session VWAP and Bollinger (20,2) overlays; visibility preferences persist in browser storage.
- [x] Hover crosshair reports selected candle OHLC and cursor price; user-drawn horizontal price levels persist per symbol.
- [x] Persistent per-symbol horizontal levels, trendlines, Fibonacci retracements and rectangle drawing tools.
- [x] Four-chart workspace with selectable instruments, per-chart timeframes/indicators and synchronized timestamp crosshair.
- [x] Custom EMA periods and Bollinger period/deviation parameters; settings persist in browser storage.
- [x] Per-symbol named chart templates save/apply/delete timeframe, raw/adjusted mode, indicator visibility, EMA/Bollinger parameters and zone visibility; the four-chart workspace supports optional linked timeframes while preserving independent intervals when unlinked.
- [x] Cursor-based historical candle pagination for Upstox and Yahoo is implemented with bounded per-interval lookback windows and a chart Load older candles control. Provider retention limits still apply.
- [x] Provider-backed corporate-actions timeline for Upstox (ISIN-resolved official fundamentals events) and Yahoo Finance (available dividend/split history), with date filtering, source/ISIN labels, short-lived caching and a clear separation between event history and chart adjustment policy.
- [~] Raw/adjusted OHLC chart modes are implemented: Yahoo uses its provider auto-adjusted OHLC; Upstox applies supported split, bonus and cash-dividend factors to pre-ex-date candles. Rights, mergers, missing ratios and unavailable dividend reference closes are reported as skipped; these adjustments require live-account verification and further event-type coverage.
- [x] Add optional Upstox V3 Protobuf streaming worker, Redis Channels fanout, exponential jittered reconnect backoff that resets only after a stable connection, heartbeat/tick/error counters, auth-failure stop behavior, authenticated ASGI browser subscriptions and a server-side instrument allowlist.
- [x] Overview stream panel shows only received ticks, last-tick freshness, worker heartbeat age, stale/degraded/auth-error states, reconnect delay and decode/publish error counters; browser reconnects use bounded backoff and stop retrying rejected credentials.
- [~] Read-only local smoke command now checks Upstox REST quote/candle access on demand, Redis cache and Channels round-trips, and stream prerequisites; the owner's live credential run, sustained WebSocket observation, option-contract subscriptions, multi-worker orchestration and load/backpressure testing remain pending; Yahoo remains REST-only.

## 4. Smart Money Concepts (SMC)
- [x] Modular SMC engine with validated OHLCV, confirmed pivots, ATR displacement, order-block lifecycle, BOS/CHoCH, FVG and liquidity sweeps.
- [x] SMC scanner with custom symbol universe, bias/score/relative-volume/fresh-order-block filters and configurable score weights.
- [x] Authenticated saved SMC scan configurations.
- [x] Multi-timeframe analysis and historical order-block-retest research endpoint.
- [x] Add equal-high/equal-low liquidity-pool candidates with resting/swept status and a recent confirmed-swing premium/discount/equilibrium dealing-range context.
- [x] Timestamp-aware NSE session context: current/previous session high-low, 15-minute opening range and sweeps of previous-session extremes where provider timestamps support it.
- [~] Broader time-of-day windows for non-NSE sessions and richer multi-session profiles remain pending.
- [x] Cost-aware OB-retest backtest accepts explicit round-trip spread, per-side slippage, per-unit fees, point value, risk budget and quantity step; reports gross/net R and P&L.
- [~] Historical bid/ask, queue position, actual fills, liquidity, partial fills, corporate actions and survivorship bias remain unmodeled; costs are user-entered assumptions.
- [x] User-scoped SMC event alerts, trigger history and opt-in email delivery use the shared alert subsystem.
- [x] Add authenticated user-scoped SMC review journal with provider-derived event snapshots, thesis, invalidation condition, tags, outcome, review status and notes.
- [x] Add a separate market-follow-through measure from the next 2–50 provider candles after capture; report favourable/adverse/flat against the saved directional bias without changing the manual outcome.
- [x] Add authenticated on-demand evaluation API and `evaluate_smc_reviews` management command for scheduled updates.
- [x] Add structured entry/invalidation/support/resistance/target/note price annotations to each review and render them as horizontal levels on the matching symbol chart for the signed-in owner.
- [x] Add private owner-scoped SMC screenshot evidence: PNG/JPEG/WebP validation, 5 MB size and image-dimension limits, up to five attachments per review, authenticated download/delete and file cleanup on review deletion.
- [x] Add authenticated inline screenshot previews using temporary browser object URLs (no public media URL or unauthenticated image path).
- [x] Private screenshot evidence is stored under local `MEDIA_ROOT` and served only through authenticated owner-scoped endpoints. Encrypted local backups include private media and model artifacts while excluding environment secrets, broker credentials, Django API tokens and sessions; configurable retention and screenshot OCR/annotation assistance remain optional.
- [~] Live NIFTY CE/PE scanner API and Options Terminal workspace support momentum, high-activity, OI build-up, IV, near-ATM, high/low-IV, OI-unwinding and volume/OI-surge screens; authenticated saved configurations and configurable ranking weights/thresholds are implemented. Scanner browser E2E coverage remains pending.

## 5. NIFTY options terminal
- [x] Upstox NIFTY option chain; Yahoo mode explicitly reports unsupported chain data.
- [x] Chain normalization, ATM strike, PCR, OI totals, highest OI strikes and max pain.
- [x] Successful Upstox chain reads are stored as append-only snapshots with a 15-minute duplicate guard.
- [x] Chain-history endpoint and UI for archived chain and selected contract history; history starts at the first local capture and does not backfill old exchange data.
- [x] Upstox option-contract master with CE/PE, expiry, strike, lot size, tick size, freeze quantity and validation.
- [x] Broker-returned Greeks where present and Black–Scholes–Merton Greek calculator.
- [x] Bounded spot/volatility Greeks sensitivity surface.
- [x] Strategy presets including long call/put, vertical spreads, straddle, strangle, iron condor and butterfly; preset legs use actual loaded chain prices in the UI.
- [x] Expanded presets with short call/put, short straddle/strangle, put butterfly, iron butterfly and call/put ratio backspreads.
- [x] Multi-leg payoff scenarios for up to eight option legs.
- [x] User-rate-driven brokerage, exchange, STT, GST, SEBI and stamp-duty estimate; rates are not guessed.
- [x] ATM IV, expected move, historical volatility and observed archived IV Rank/Percentile when the minimum history threshold is met.
- [x] Strike-window selection and CSV export for displayed chain rows.
- [x] Side-by-side expiry payoff/risk comparison API and UI for current strategy versus a selected preset, including unlimited-risk and breakeven reporting.
- [~] Complete strategy catalogue still needs covered calls/protective puts (equity legs) and calendar/diagonal spreads (multi-expiry time-value repricing); those are intentionally excluded from the single-expiry option-only calculator.
- [~] Official broker margin estimate is available through Upstox; liquidation estimates and auto-updated statutory/broker charge schedules remain unavailable.
- [~] Live chain timestamp and actual Upstox entitlement behavior must be checked with the user's connected account.

## 6. AI and ML intelligence
- [x] XGBoost NIFTY underlying-direction classifier with chronological partitions, untouched holdout metrics and optional SHAP feature explanations.
- [x] CE / PE / NO TRADE recommendation with rationale and entry, stop-loss and three risk-multiple targets. Entry uses ask only when the option passes liquidity gates; no LTP fallback.
- [x] Broker-snapshot option-chain archive used to build same-contract next-observation premium-return training samples.
- [x] Separate XGBoost option-premium regression pipeline with chronological 70/15/15 time partitions, boundary-label purging, minimum history gates and holdout metrics.
- [x] Premium forecast endpoint and Options Terminal controls; it abstains until enough real Upstox archive history and an artifact exist.
- [~] Premium forecast horizon is the next retained snapshot for the same instrument key, not a fixed-time or expiry-price forecast. It is not a probability or trade instruction.
- [x] Local versioned artifact registry for direction and option-premium models with provider/timeframe scope, holdout metadata, candidate/active states, activation history and SHA-256 integrity checks.
- [x] Registry API supports listing versions and authenticated candidate activation; drift reports are queryable through a separate API.
- [x] Post-training performance drift checks for direction and premium models use only newly observed real provider candles or retained Upstox option snapshots; minimum sample gates and explicit thresholds are recorded.
- [x] Add optional local SHAP feature attribution to the top ten options-premium forecasts; missing SHAP or explanation errors do not block forecasts.
- [~] Drift monitoring is manual/on-demand or run through `python manage.py monitor_model_drift`; scheduled cadence, dashboard visualization, volatility forecasting, confidence intervals, calibration and regime detection remain pending. No automatic retraining or model deactivation.
- [x] User-scoped paper-signal ledger stores CE/PE recommendation snapshots and tracks subsequent NIFTY underlying direction over a configurable candle horizon.
- [x] Track distinct post-signal fresh V3 option bid snapshots for the same instrument key against the captured entry ask; calculate premium mark-change percentage and positive/negative/flat status after the configured observation horizon.
- [~] Premium tracking is an indicative bid-vs-ask mark comparison, not execution/fills, net P&L or realized returns; charges, quantity, slippage and prediction attribution to journal fills remain pending.
- [x] Recommendation requires fresh Upstox V3 Full Market Quotes snapshots (default max age 60 seconds), positive/non-crossed bid/ask, configured spread ceiling, displayed depth, traded volume and OI.
- [x] Recommendation requires all five option Greeks (IV, delta, gamma, theta, vega) to be present and within valid ranges; missing or invalid fields force NO TRADE.
- [x] UI displays exchange snapshot timestamp/age, spread, depth, volume/OI and all five Greeks; option-chain retrieval time is not substituted for quote freshness.
- [~] Thresholds are configurable defaults, not exchange-mandated liquidity rules. SHAP is attribution, not causal proof or probability.
- [x] Keep automatic order placement disabled; AI remains recommendation-only.

## 7. Risk management and trade planning
- [x] Risk-budget position sizing, lot rounding and daily-loss / exposure guardrails.
- [x] Manual portfolio Greeks aggregation for up to 50 positions using user-entered contract multipliers.
- [x] Read-only Upstox NIFTY CE/PE position-to-Greeks pipeline: matches actual net broker quantities to the current contract master, uses per-expiry option chains and timestamp-validated V3 quotes, and excludes stale/unmatched positions explicitly.
- [x] Read-only multi-underlying broker derivatives exposure: NSE/BSE equity/index options use Upstox V3 option Greeks; NSE/BSE, MCX and NCD currency futures use fresh V3 quotes and unit delta. MCX/currency options remain excluded until broker Greeks are validated.
- [x] Cash-equity and ETF sector concentration using built-in stock metadata plus per-user symbol-to-sector overrides; unmapped broker symbols remain explicitly UNCLASSIFIED.
- [x] Combined broker cash-equity market value and supported equity/index/commodity/currency derivative delta-notional dashboard, with gross/net exposure, position-level rows and explicit partial coverage when either asset class is missing.
- [x] Cross-asset broker stress scenarios cover broad selloffs/rallies, banking and IT shocks, MCX commodity futures selloff and currency futures up/down shocks; only fresh eligible positions and actual signed broker quantities are included.
- [x] Option recommendation entry, stop-loss and three targets.
- [x] Scenario payoff builder, exact strategy max-profit/max-loss analysis, unlimited-call-tail risk detection and breakeven calculations.
- [x] Net-P&L-after-user-entered-charges estimates; strategy risk profile clearly reports that max-profit/max-loss figures are before charges.
- [x] Portfolio Greeks and spot/IV/time-decay stress testing are implemented for manually entered positions with current mark premiums; the new live broker Greeks endpoint handles only eligible NIFTY CE/PE positions and is not broker margin, liquidation value or a full portfolio stress model.
- [x] Add authenticated provider-backed daily-return correlation matrix for 2–12 user-selected symbols, with timestamp alignment, per-pair observation counts and explicit missing/insufficient-data states.
- [x] Optional signed user-weighted portfolio risk: gross-normalized weights, historical volatility, concentration HHI, effective number of positions and per-symbol variance contribution using complete aligned daily returns.
- [x] Read-only Upstox positions/long-term holdings API and portfolio UI are implemented behind a staff/username allowlist; NIFTY CE/PE broker quantities feed model-based Greeks and stress scenarios.
- [x] Add broker-synced NSE/BSE cash-equity and ETF concentration analysis using actual signed quantities and broker-reported marks, combining duplicate instrument keys across holdings and short-term positions. Missing/invalid marks are excluded without Yahoo or synthetic fallback.
- [x] Historical broker portfolio risk calculates empirical one-day 95%/99% VaR and Expected Shortfall from aligned daily returns for actual cash and supported derivative exposures; it abstains if any symbol lacks complete history. Upstox futures use contract-specific history where available.
- [x] Stress-loss coverage compares each cross-asset scenario loss with actual Upstox V3 available-to-trade funds and reports indicative remaining buffer and exceedance status.
- [x] Upstox V3 funds/margin snapshot displays actual available funds, cash/pledge balances, margin used and margin components; multi-asset margin estimates support 1–20 validated instruments across NSE/BSE cash/F&O, MCX and NCD currency segments.
- [x] Optional daily-loss guardrail can use Upstox realised + unrealised day P&L for short-term positions and fails closed if enabled but broker P&L is incomplete/unavailable; weekly loss, trade-count and cooldown rules remain journal-based.
- [~] The stress-to-funds view is a coverage indicator, not a broker margin recalculation, margin-call prediction or liquidation model. MCX/currency options and debt derivatives remain excluded until broker Greeks and valuation conventions are validated. Live account/static-IP entitlement validation remains pending.
- [x] Per-user risk policy supports max daily/weekly loss, max journal entries/day, cooldown, max exposure and manual kill switch; optional Upstox day-P&L guardrail uses broker realised + unrealised position P&L and blocks new risk when enabled but unavailable/incomplete.
- [~] Weekly loss, trade-count and cooldown guards still use the manual options journal. The broker daily-P&L guardrail covers Upstox short-term positions, not long-term holdings.
- [x] Add authenticated, user-scoped named risk presets with validation, duplicate-name protection, edit/delete and explicit apply to the active risk policy.
- [x] Add authenticated named per-strategy risk budgets (risk percentage cap, max daily realized loss, max open journal trades, enable/disable, edit/delete) and enforce them in the risk calculator.
- [x] Link each manual options journal trade to a validated strategy preset ID separately from free-text setup notes so per-strategy budgets can match entries; legacy exact setup-ID labels remain supported.
- [x] Official Upstox margin estimate supports the existing NIFTY basket workflow and a generic 1–20 instrument basket across NSE/BSE cash/F&O, MCX and NCD currency instruments, with live instrument search, lot/freeze checks and no order placement.
- [x] Read-only Upstox V3 funds/margin account snapshot is integrated into the risk workspace.
- [~] Live account permission, static-IP requirements and broker response behavior still require validation with the owner's connected Upstox account.

## 8. Alerts, journal and portfolio
- [x] Authenticated user-scoped Smart Alerts for underlying price, option premium, PCR, OI and IV.
- [x] One-shot trigger events and authenticated alert history.
- [x] In-app alert polling while the Options Terminal is open.
- [x] Cron-ready `check_option_alerts` Django command with a process lock for scheduled checks while the browser is closed.
- [x] Add a scheduled `evaluate_paper_signals` Django command for background outcome updates; operator scheduling is still required.
- [x] Manual NIFTY option trade journal with entry/exit premiums, quantities, charges, notes and setup label.
- [x] Journal metrics: win rate, realized net P&L, average win/loss, expectancy, profit factor and maximum drawdown.
- [~] The scheduled worker requires optional local cron/task scheduling and a persistent database; no hosted scheduler is needed.
- [x] Add opt-in email notifications per alert, persisted delivery status, attempt count, one-minute retry and stale-SENDING recovery through the scheduled worker.
- [~] SMS/push channels, delivery provider receipts, richer notification preferences and exactly-once delivery across multiple hosts remain pending.
- [x] NIFTY options journal supports user-scoped tags, review status/notes, linking trades to owned paper signals, and an attribution summary grouping manual closed-trade P&L with underlying outcomes and premium-mark statuses.
- [x] Add private owner-scoped options trade screenshot evidence: PNG/JPEG/WebP validation, 5 MB and 32 MP limits, up to five attachments per trade, authenticated preview/download/delete endpoints, safe response headers and file cleanup when evidence or parent trade is deleted.
- [~] Deeper statistical attribution remains pending. Local private media storage is implemented; optional retention controls and documented encrypted backups are personal-data safeguards.
- [x] Live read-only Upstox holdings/positions snapshot, equity/index options and NSE/BSE/MCX/currency futures exposure, user-owned sector mappings, historical VaR/ES, cross-asset stress, available-funds coverage and V3 account margin data are integrated with the portfolio workspace.
- [~] Account entitlement/static-IP verification, debt derivatives, MCX/currency option Greeks, complete commodity/currency historical coverage and a true broker margin/liquidation model remain pending.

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
- [x] AES-256-GCM encrypted local backup/restore commands cover Django database fixtures, private media and local ML artifacts; archives carry SHA-256 file manifests, reject unsafe paths and require an explicit `--yes` restore plus a fresh safety backup. `.env`, broker credentials, Django API tokens and sessions are excluded.
- [~] Automated backup scheduling, configurable retention, offsite copy verification and migration-aware cross-version restore remain pending.
- [ ] Complete accessibility, keyboard navigation, responsive behavior and browser compatibility review.

## 10. Testing and release readiness
- [x] Latest integration PR CI passed backend Django tests, frontend Vite build, dependency audits, Bandit and Gitleaks; live broker smoke tests and browser E2E remain pending.
- [x] Streaming tests cover WebSocket auth, allowlists, subscribe/unsubscribe, tick fanout, headers, V3 Protobuf decoding, reconnect backoff bounds and stale-heartbeat classification.
- [x] Add portfolio-correlation tests for return calculation, pairwise timestamp alignment, minimum observation count, unavailable symbols and authentication.
- [x] Add weighted portfolio tests for HHI, effective positions, volatility, variance contribution and missing-date abstention.
- [x] Add API and evaluator tests for paper-signal capture, user scoping, abstention behavior, new-candle gating and outcome labels.
- [x] Add SMC review-journal API tests for provider snapshot capture, user scoping, manual outcome updates, and bullish/bearish/neutral candle follow-through.
- [x] Deterministic tests cover provider behavior, SMC analytics, options analytics/risk, journal/alerts, market internals calculations and Upstox retry policy.
- [x] Latest-head backend/frontend CI and security workflows pass, including the private journal screenshot evidence changes.
- [x] Add Chromium browser E2E workflows for provider outage/no-demo behavior, corporate-actions rendering, four-chart time linking, adjusted OHLC selection and per-symbol chart template save/apply; Playwright is installed as a pinned CI-only test runner.
- [x] Add local opt-in `smoke_test_tradex` command for read-only Upstox quote/candle checks, Redis cache/Channels round-trips and stream prerequisites; no credentials are stored in CI.
- [~] Run the command with the owner's actual Upstox token and Redis instance, then validate sustained WebSocket delivery.
- [~] Unit tests cover bounded reconnect backoff and stale-heartbeat classification. Full live Upstox/Redis smoke, network fault injection, concurrent worker orchestration, load/backpressure and browser E2E remain pending.
- [ ] Complete manual QA for Upstox and Yahoo modes, including market-hours and closed-market behavior.
- [ ] Complete local security review, personal Upstox entitlement verification and performance testing on the target MacBook.

## Next implementation priorities

1. Run `python manage.py smoke_test_tradex --live --require-redis --require-stream` with the owner's local credentials; then add browser E2E, load/backpressure and reconnect tests for the streaming gateway.
2. Extend calendar support when new official NSE circulars are published; add full-universe market breadth using an entitled source.
3. Validate MCX/currency futures quotes and historical candles with the owner's Upstox entitlements; add debt derivatives only when supported broker metadata/Greeks are available; extend option stress with validated gamma/vega repricing and investigate a true broker margin/liquidation feed.
4. SMC screenshot evidence, chart annotations and automated post-event review outcomes; extend execution realism only when historical quote data is available.
5. Expand paper-signal review into option-premium outcome attribution; add model registry and drift monitoring.
6. Local notifications, scheduled/offsite backup retention, security review and focused end-to-end workflows.

## Current release boundary

This branch is a substantial enterprise-grade private trading workstation foundation, not a broker-certified execution system. Data completeness depends on provider entitlements, instrument support and historical coverage. Options history is collected prospectively from successful Upstox chain reads; Yahoo Finance is not used as an options-chain substitute. Premium forecasts use the next retained snapshot horizon. Historical VaR/ES abstains on incomplete symbol history; commodity/currency options and debt derivatives are not assigned guessed Greeks. Stress-to-funds coverage is not a liquidation prediction. Paper-signal outcomes score subsequent NIFTY underlying direction only and are not option-premium returns or realized P&L. The AI is recommendation-only and no order is sent to a broker.
