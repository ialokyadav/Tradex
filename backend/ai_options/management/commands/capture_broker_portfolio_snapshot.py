from django.core.management.base import BaseCommand, CommandError

from market.services import MarketDataError, get_provider
from ai_options.portfolio import build_broker_derivatives_exposure, build_broker_equity_exposure
from ai_options.portfolio_history import broker_equity_historical_var, record_broker_equity_snapshot


class Command(BaseCommand):
    help = 'Capture a private daily Upstox cash-equity/ETF and supported F&O snapshot for historical risk analysis.'

    def handle(self, *args, **options):
        try:
            provider = get_provider('upstox')
            snapshot = provider.portfolio_snapshot()
            equity = build_broker_equity_exposure(snapshot)
            derivatives = build_broker_derivatives_exposure(snapshot, provider, max_quote_age_seconds=18 * 60 * 60)
        except (MarketDataError, ValueError, TypeError) as exc:
            raise CommandError(f'Unable to capture a valid Upstox broker portfolio snapshot: {exc}') from exc

        if not equity.get('positions') and not derivatives.get('positions'):
            raise CommandError('No eligible cash-equity/ETF or supported F&O positions were returned; no snapshot was written.')

        recorded = record_broker_equity_snapshot(equity, captured_at=snapshot.get('captured_at'), derivatives_result=derivatives)
        if recorded.get('status') == 'NOT_A_TRADING_DAY':
            raise CommandError('Weekend dates are skipped; schedule this command on weekdays after the market session.')
        if recorded.get('status') != 'RECORDED':
            raise CommandError(f'Private snapshot persistence failed: {recorded.get("detail", recorded.get("status"))}')

        history = broker_equity_historical_var()
        self.stdout.write(self.style.SUCCESS(
            f"Recorded {recorded['positions']} supported cash and derivatives positions for {recorded['session_date']}. Commodity/currency futures enter historical VaR only when quote units are verifiable. "
            f"Historical VaR observations: {history['observations']}."
        ))
        if history['status'] != 'AVAILABLE':
            self.stdout.write(self.style.WARNING(
                f"Historical VaR is not yet available; 95% requires 60 valid intervals and 99% requires 100."
            ))