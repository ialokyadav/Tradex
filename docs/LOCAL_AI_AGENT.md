# TradeX Local AI Agent

The local AI workspace uses Ollama on the same Mac as the Django API. Market scans continue to use TradeX's existing provider adapters; Ollama is used for explanations and chat, not as a source of market prices.

## Install Ollama on macOS

1. For a guided setup, run `bash scripts/setup_local_ai_macos.sh` from the repository root. It installs Ollama with Homebrew if needed, starts the local service if it is not already running, and pulls the recommended lightweight model. It does not edit your `.env` file.

   Alternatively, install Ollama manually from the official macOS installer or use Homebrew:

   ```bash
   brew install ollama
   ```

2. Start the local Ollama service:

   ```bash
   ollama serve
   ```

   If the Ollama desktop app is already running, this command may report that the service is already active.

3. In another terminal, download the small model selected for the 8 GB MacBook Air configuration:

   ```bash
   ollama pull qwen2.5:3b
   ```

4. In the repository root, configure `.env`:

   ```dotenv
   OLLAMA_BASE_URL=http://127.0.0.1:11434
   OLLAMA_MODEL=qwen2.5:3b
      ```

5. Start Django and the Vite frontend as usual. Open **Local AI Agent** in the TradeX sidebar.

## AI scan history

Successful market and watchlist scans are saved to a per-user history, including provider, timeframe, scan scope, scanned symbols, candidate/option results and paper-cycle summary. The Local AI workspace can restore a previous report or delete an individual run. The API returns only the signed-in user's last 30 runs.

## Persistent chat history

Authenticated chat sessions are stored in the TradeX database and scoped to the signed-in user. The assistant receives up to the last 12 user/assistant messages from the selected conversation; the market context supplied with a request is not stored in chat history. The UI supports switching between recent conversations, starting a new conversation, and deleting the selected conversation. Run `python manage.py migrate` after updating the backend so the local AI risk and chat-history tables are created.

## Capabilities in this foundation

- Local Ollama availability and installed-model checks, with per-user selection from already installed local models.
- Authenticated chat routed to the local Ollama HTTP API, with per-user persistent conversation history.
- Provider-backed equity scanning through the existing SMC scanner, including one-click scans of the signed-in user's saved watchlist.
- Upstox live option-contract screening when a supported option chain and fresh two-sided quotes are available.
- Yahoo Finance equity scanning; Yahoo mode does not fabricate an option chain.
- Risk sizing through the existing TradeX risk calculator.
- Explicit scan evidence, source identity, and unavailable-data errors.

## Paper execution

The optional automatic paper executor is disabled by default and requires an explicit virtual capital amount. It only simulates equity positions; the options scanner remains review-only. Position sizing uses provider ATR, a 2% maximum per-position risk setting, daily risk and loss limits, gross exposure caps, open-position and daily-entry limits, fresh-candle checks, duplicate prevention, and a kill switch. Paper PnL excludes commissions, taxes, slippage, and actual broker fill behavior. Review every simulated position before relying on its research value.

## NIFTY options intelligence

The Local AI workspace can call the existing NIFTY recommendation endpoint. It combines the directional XGBoost model with PCR/max-pain context and strict contract eligibility checks: timestamped fresh two-sided quotes, spread, displayed bid/ask depth, volume, open interest and complete Greeks. It returns CE, PE or NO TRADE. When eligible, entry uses the provider ask, the mechanical premium stop and 1R/2R/3R targets are displayed with explanations. Model scores are not calibrated probabilities. Missing model output, stale quotes, incomplete Greeks or insufficient liquidity must abstain. An authenticated risk-sizing control can use the live Upstox contract master lot size, user-entered capital, saved risk policy and current exposure when an exposure cap is configured. The result is an estimate for review only and submits no order. Authenticated paper-signal journaling can save a fresh recommendation and later evaluate underlying direction separately from post-signal option bid premium observations; premium changes are not fills or realized P&L.

## Execution safety

The requested operating mode is automatic, but this foundation is deliberately **paper-only**. It does not submit broker orders. The existing Upstox Analytics Token is read-only. Real execution requires a separate order-enabled OAuth credential, an audited broker order adapter, instrument-master validation, live quote and market-session checks, idempotent order handling, position reconciliation, a persistent kill switch, loss/exposure/trade-count caps, and end-to-end tests against the broker's supported sandbox or a controlled test account.

Do not expose the Ollama port or Django API to the public internet. Keep broker credentials in the root `.env` file, never in React or committed source. Ollama is local inference; market data still requires the selected provider's network connection.


## Scheduled watchlist monitoring

Monitoring is disabled by default. Enable **Scheduled AI watchlist scans** in the Local AI risk/settings panel, choose Upstox or Yahoo Finance, select a candle timeframe, and set a minimum setup score. Save the settings.

The Django management command can be run manually from the backend directory:

```bash
python manage.py scan_ai_watchlists
```

To run it every five minutes on a private Mac, add a cron entry (replace the repository and virtual-environment paths):

```cron
*/5 * * * * cd /path/to/Tradex/backend && /path/to/Tradex/backend/.venv/bin/python manage.py scan_ai_watchlists
```

The cron cadence controls how often scans are run; the selected timeframe controls which candle interval is analyzed. The command only processes users who enabled monitoring and have saved watchlist symbols. It persists each report in private scan history. It does not require Ollama to be online. Simulated entries are created only if the separate automatic paper-trading setting is enabled and all paper-risk gates pass. Live broker orders are never submitted.
