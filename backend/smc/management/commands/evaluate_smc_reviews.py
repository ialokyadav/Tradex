from django.core.management.base import BaseCommand

from market.services import MarketDataError
from smc.models import SMCReview
from smc.reviews import evaluate_smc_review


class Command(BaseCommand):
    help = 'Evaluate pending SMC review follow-through against new provider-returned candles.'

    def handle(self, *args, **options):
        checked = updated = completed = unavailable = 0
        reviews = SMCReview.objects.filter(market_followthrough='PENDING').order_by('created_at')
        for review in reviews.iterator():
            checked += 1
            try:
                result = evaluate_smc_review(review)
                if result.get('updated'):
                    updated += 1
                if result.get('market_followthrough') in ('FAVOURABLE', 'ADVERSE', 'FLAT', 'NOT_DIRECTIONAL'):
                    completed += 1
            except (MarketDataError, ValueError, TypeError) as exc:
                unavailable += 1
                review.tracking_last_error = str(exc)[:255]
                review.save(update_fields=['tracking_last_error', 'updated_at'])
                self.stderr.write(f'SMC review {review.pk}: {exc}')

        self.stdout.write(self.style.SUCCESS(
            f'SMC follow-through complete: checked={checked}, updated={updated}, completed={completed}, unavailable={unavailable}.'
        ))
