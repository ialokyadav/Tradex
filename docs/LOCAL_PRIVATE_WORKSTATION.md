# TradeX private workstation operations

TradeX is intended to deliver professional, enterprise-grade market-analysis capabilities for one private owner. It is not a hosted SaaS product. Keep the application bound to localhost unless you deliberately configure a trusted private network.

## Local operating model

- Frontend: Vite development server at `http://localhost:5173`.
- Backend: Django at `http://127.0.0.1:8000`.
- Database: SQLite by default; PostgreSQL is optional for a larger local dataset.
- Cache/streaming: LocMem is sufficient for basic local workflows; Redis is optional for streaming and cross-process features.
- Media: private screenshots and journal evidence live under Django `MEDIA_ROOT`; do not expose this directory through a public static web server.
- Market data: choose Upstox or Yahoo Finance explicitly. Provider errors must remain visible; never substitute demo or generated prices.
- Broker actions: the application is recommendation and analysis only. It does not submit, modify or cancel broker orders.

## Local security checklist

1. Keep `.env` out of Git. Use `.env.example` only as a template; never paste tokens into source files, screenshots or issue reports.
2. Use a dedicated Upstox read-only Analytics Token for market data where supported. Broker account endpoints require the appropriate Upstox permissions and the configured TradeX username allowlist.
3. Keep Django bound to `127.0.0.1`. Do not use `0.0.0.0`, router port forwarding or public tunnels for routine personal use.
4. Use a strong, unique Django secret key and a private local login. Do not reuse a production or personal account password.
5. Keep macOS FileVault enabled and protect the Mac login. Local database and screenshot files may contain sensitive trading history.
6. Review the active provider, quote timestamps, stale-data state and source labels before relying on any analysis.
7. Keep dependencies updated and run the repository CI checks after code changes.

## Local backup and restore

Back up these items together when TradeX is stopped:

- The SQLite database file configured by Django (commonly `backend/db.sqlite3`).
- The private media directory configured by `MEDIA_ROOT` (including option-trade and SMC evidence).
- A secure copy of the root `.env` file, stored separately from ordinary backups because it contains credentials.

Do not commit backups or `.env` to Git. Prefer an encrypted external disk or encrypted backup destination. Test restore periodically by copying the backup into a separate local working copy, restoring the database and media paths, then running Django migrations and the application health check. A database backup without its associated media directory will not restore screenshot evidence.

## Upgrade routine

1. Stop the frontend and backend processes.
2. Make a database and media backup.
3. Pull the intended branch and inspect its changes.
4. Activate the backend virtual environment and install updated requirements.
5. Run `python manage.py migrate` from `backend/`.
6. Run the backend tests and frontend production build.
7. Start the app bound to localhost and verify provider health, login, option-chain availability and the journal.
8. If an upgrade fails, restore the database and media backup together; do not delete migration history to force an upgrade.

## Deliberately out of scope

Public signup, multi-tenant customer isolation, subscription billing, hosted object storage, public deployment, cloud orchestration, multi-region failover and automatic order execution are not required for this personal installation. Enterprise-quality analytics, modular architecture, defensive validation, access controls, testing and clear operational diagnostics remain in scope.
