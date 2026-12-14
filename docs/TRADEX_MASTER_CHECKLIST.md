# TradeX Master Feature Checklist

This checklist is the delivery contract for the TradeX roadmap. Status reflects code currently present on `feat/complete-options-terminal`; a checked item means an implementation exists, not that live broker credentials or production deployment have been independently verified.

Legend:
- [x] Implemented in the current branch (still subject to regression testing).
- [~] Partially implemented; remaining work is listed.
- [ ] Not implemented yet.

## 1. Platform foundation and data integrity
- [x] Dark React + Vite dashboard and Django REST backend.
- [x] Selectable Upstox / Yahoo Finance market-data providers.
- [x] No demo or synthetic market-price fallback; selected-provider failures are surfaced.
- [x] Shared provider adapter used by market, SMC and options services.
- [~] Validate Upstox credentials, instrument keys, entitlements, rate limits and all endpoints with the user's live account.
- [x] Add provider health diagnostics with latest returned candle timestamp and explicit source capabilities.\n- [~] Add latency, last-success timestamps and clear stale-data banners across every workspace.
- [ ] Add bounded retries, backoff, request timeouts, circuit breakers and provider-specific error taxonomy.
- [ ] Add durable PostgreSQL configuration, Redis cache/queue, secrets management and production deployment profile.
- [ ] Add audit logs, structured application logs, metrics, tracing and operational health dashboard.

## 2. Market overview and market breadth
- [x] Market overview, provider-backed quotes/candles, index cards and sector averages.
- [x] Watchlist and price chart foundation.
- [~] Expand index coverage to NIFTY 50, BANK NIFTY, FINNIFTY, MIDCPNIFTY and relevant global indices where licensed feeds exist; current universe remains limited to configured provider instruments.
- [ ] GIFT NIFTY and global market session context using an explicitly supported data source.
- [x] Advance/decline breadth for the tracked universe and sector heatmap with constituent breadth/leaders/laggards.\n- [ ] Add exchange-wide new highs/lows, volume breadth and relative-strength matrix.
- [ ] Market calendar: holidays, expiry dates, events and session status.
- [ ] Configurable multi-symbol watchlists, watchlist alerts and sortable columns.
- [ ] Intraday market dashboard with configurable refresh and stale-feed protection.

## 3. Charts and technical analysis
- [x] OHLC chart and SMC chart overlays.
- [x] EMA, RSI, MACD, VWAP and ATR-based context in SMC engine.
- [x] Order blocks, BOS/CHoCH, FVGs and liquidity-sweep candidates.
- [~] Complete indicator library: SMA/EMA, Supertrend, Bollinger Bands, ATR, ADX, stochastic, volume profile and pivot levels.
- [ ] Multi-chart layouts, synchronized crosshair, drawing tools and saved chart templates.
- [ ] User-configurable timeframes, indicator parameters and overlay visibility.
- [ ] Historical candle pagination and corporate-action/data-adjustment handling.
- [ ] WebSocket streaming lifecycle with reconnect, heartbeat, subscription management and backpressure (only for provider-supported feeds).

## 4. Smart Money Concepts (SMC)
- [x] Modular SMC engine, swing pivots, displacement, order-block lifecycle, BOS/CHoCH, FVG and liquidity sweep logic.
- [x] SMC scanner, multi-timeframe confluence and simplified OB-retest historical study.
- [~] Validate SMC signals against larger out-of-sample datasets and multiple market regimes.
- [ ] Configurable scanner universe, filters, ranking weights and saved scans.
- [ ] Persistent SMC alerts and alert history.
- [ ] More robust mitigation/invalidation rules, premium/discount zones, equal highs/lows and session liquidity.
- [ ] Strategy-level backtesting with fees, slippage, spread, liquidity, partial exits and position sizing.
- [ ] Exportable scan results and signal review journal.

## 5. NIFTY options terminal
- [x] Upstox-backed NIFTY option-chain integration; Yahoo mode reports chain as unavailable rather than fabricating it.
- [x] PCR, max pain, OI and available chain analytics.
- [x] Black–Scholes Greeks calculator and broker-returned Greeks display where available.
- [x] Multi-leg expiry payoff calculator (up to eight legs).
- [x] Expiry days, ATM IV, expected move and historical volatility where source data permits.
- [~] Historical option-chain archive and replay; required for robust IV history and premium research.
- [~] IV Rank / IV Percentile computed from archived ATM IV observations for the selected expiry; accuracy is limited by the archive start date and sample size.
- [x] Greeks sensitivity surfaces for spot/volatility scenarios using Black–Scholes–Merton; portfolio aggregation and broker margin sensitivity remain pending.
- [~] Common presets implemented (long call/put, vertical spreads, straddle, strangle, iron condor, butterfly) and loaded using actual broker chain premiums. Covered calls, protective puts, calendar spreads and advanced comparison remain pending.
- [~] User-configurable brokerage, exchange, STT, GST, SEBI and stamp-duty estimates with net scenario P&L implemented. Official broker margin calculation and full charges schedule automation remain pending.
- [ ] Contract master and expiry calendar refresh with lot-size/tick-size validation.
- [ ] Option chain filters, strike ladder, ATM-centred navigation and export.
- [ ] Validate option-chain and Greeks fields against live Upstox responses and clearly show source timestamp/entitlement.

## 6. AI and ML intelligence
- [x] XGBoost NIFTY underlying-direction classifier with chronological train/validation/holdout split.
- [x] SHAP feature explanations when optional SHAP dependency is installed.
- [x] CE / PE / NO TRADE recommendation framework with rationale and entry, stop and three targets.
- [~] Current model predicts underlying NIFTY direction, not option premium returns; scores are not calibrated probabilities.
- [ ] Build historical options dataset and contract-aware premium/IV/Greeks feature pipeline.
- [ ] Train option-premium and volatility models with walk-forward validation, purging/embargo and untouched test periods.
- [ ] Add baseline comparisons, calibration, confidence intervals, regime detection and model drift monitoring.
- [ ] Persist versioned model artifacts, training data ranges, feature schema, provider/timeframe and evaluation reports.
- [ ] Add paper-trade signal tracking and prediction-vs-outcome dashboard before considering any execution workflow.
- [ ] Add model explainability and clear data-quality / low-confidence abstention rules.
- [ ] No auto trading: AI remains recommendation-only unless the user explicitly scopes a separately secured execution feature.

## 7. Risk management and trade planning
- [x] Risk-budget position sizing, lot rounding and daily-loss / exposure guardrails.
- [x] Option recommendation entry, stop-loss and three target levels.
- [~] Validate lot sizes and contract specifications against the active instrument master.
- [ ] Portfolio-level exposure, correlation, concentration and Greeks aggregation.
- [ ] Max loss / max profit, risk-reward, breakeven and scenario stress testing.
- [ ] Daily and weekly loss limits, max trades, cooldown and manual kill switch.
- [ ] Risk presets and per-strategy risk budgets.
- [ ] Broker-specific margin estimates and charges where an official supported API exists.

## 8. Alerts, journal and portfolio
- [x] Authenticated user-scoped Smart Alerts stored in the database.
- [x] In-app alert evaluation while the options workspace is open.
- [x] Existing watchlist and trading journal foundations.
- [x] Triggered alert history is persisted per user and shown in the Options Terminal.\n- [~] Scheduled worker runs only when deployment cron/task scheduler is configured; in-app polling remains as a second path.
- [x] Cron-ready Django management command `check_option_alerts` with process lock for scheduled evaluation when browser is closed; deployment scheduler configuration is still operator-managed.
- [ ] Email, push and other opt-in notification channels.
- [ ] Alert deduplication, retry policy, delivery receipts, snooze and alert history.
- [ ] Options-specific trade journal with planned vs actual entry/exit, screenshots, tags and review notes.
- [ ] Performance analytics: win rate, expectancy, drawdown, profit factor, R-multiple and strategy breakdown.
- [ ] Portfolio positions and holdings only from a supported connected source; no invented balances or P&L.

## 9. Security, compliance and reliability
- [~] Token-authenticated personal endpoints exist; authentication integration and frontend token handling require end-to-end review.
- [ ] Secure cookie/token lifecycle, refresh/revocation, CSRF/CORS hardening and rate limiting.
- [ ] Permission tests for every user-scoped endpoint and object-level authorization.
- [ ] Input validation, API schema, dependency scanning and secret scanning.
- [ ] Data licensing and entitlement checks; do not redistribute broker/Yahoo data without rights.
- [ ] Clear educational/research disclaimer and no guaranteed-profit language.
- [ ] Production-grade backups, migrations, error reporting and disaster recovery.
- [ ] Accessibility, responsive layouts, keyboard navigation and browser compatibility.

## 10. Testing and release readiness
- [x] Backend tests and frontend production build passed in the last reported CI run for this branch.
- [~] Re-run CI after every new feature commit and verify PR checks remain green.
- [ ] Add deterministic provider contract tests using sanitized fixtures (never demo market data in the running app).
- [ ] Add frontend component/integration tests and end-to-end user flows.
- [ ] Add live Upstox smoke test that is opt-in and never stores credentials in CI.
- [ ] Add load, reconnect, rate-limit and stale-data tests.
- [ ] Complete manual QA checklist for both provider modes and all workspaces.
- [ ] Review security, licensing, performance and deployment configuration before production.

## Delivery order

1. Close correctness gaps in existing options, authentication and provider handling.
2. Finish market breadth, scanner configurability and chart workflows.
3. Build the historical options archive and options-specific analytics/ML.
4. Complete portfolio-level risk, journal and performance analytics.
5. Add background alert delivery, observability and production hardening.
6. Run full regression, live-provider smoke tests and deployment review.

## Current release boundary

The current branch is a substantial implementation slice, not a claim that every roadmap item is complete or production-certified. The options AI is recommendation-only; no order is placed. Live Upstox behavior depends on the user's token, API entitlements and current broker responses. Yahoo Finance does not substitute for the NIFTY broker option chain.
