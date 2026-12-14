from django.core.management.base import BaseCommand

from ai_options.models import PaperSignal
from ai_options.paper import evaluate_paper_signal
from market.services import MarketDataError


class Command(BaseCommand):
    help = 'Evaluate pending TradeX paper signals against new provider-returned NIFTY candles.'

    def handle(self, *args, **options):
        checked = updated = resolved = unavailable = 0
        signals = PaperSignal.objects.filter(outcome='PENDING').order_by('created_at')
        for signal in signals.iterator():
            checked += 1
            try:
                result = evaluate_paper_signal(signal)
                if result.get('updated'):
                    updated += 1
                if result.get('status') in ('CORRECT', 'INCORRECT', 'FLAT'):
                    resolved += 1
            except (MarketDataError, ValueError, TypeError) as exc:
                unavailable += 1
                self.stderr.write(f'Paper signal {signal.pk}: {exc}')

        self.stdout.write(self.style.SUCCESS(
            f'Paper-signal evaluation complete: checked={checked}, updated={updated}, resolved={resolved}, unavailable={unavailable}.'
        ))
