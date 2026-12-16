import json

from django.core.management.base import BaseCommand, CommandError

from ai_options.model_monitoring import run_model_drift_checks


class Command(BaseCommand):
    help = 'Evaluate active TradeX ML models against new real provider observations without retraining or changing activation.'

    def add_arguments(self, parser):
        parser.add_argument('--provider', choices=('upstox', 'yahoo'), default=None)

    def handle(self, *args, **options):
        try:
            reports = run_model_drift_checks(options.get('provider'))
        except Exception as exc:
            raise CommandError(f'Model drift monitoring failed: {type(exc).__name__}: {exc}') from exc
        self.stdout.write(json.dumps({
            'checked_models': len(reports),
            'reports': reports,
            'execution': 'READ_ONLY_NO_AUTOMATIC_RETRAIN_OR_DEACTIVATION',
        }, indent=2, default=str))
