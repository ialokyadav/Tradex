from django.core.management.base import BaseCommand, CommandError

from market.streaming import run_upstox_market_stream


class Command(BaseCommand):
    help = 'Run the read-only Upstox V3 market-data stream worker and publish ticks over Redis Channels.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--instruments',
            default='',
            help='Comma-separated Upstox instrument keys; each key must also be in TRADEX_STREAM_INSTRUMENT_KEYS.',
        )
        parser.add_argument('--mode', choices=['ltpc', 'full'], default='full')

    def handle(self, *args, **options):
        instruments = [
            item.strip()
            for item in options['instruments'].split(',')
            if item.strip()
        ] or None
        try:
            self.stdout.write(self.style.WARNING(
                'Starting read-only Upstox V3 market feed. Press Ctrl+C to stop. No orders can be placed by this worker.'
            ))
            run_upstox_market_stream(instrument_keys=instruments, mode=options['mode'])
        except KeyboardInterrupt:
            self.stdout.write(self.style.SUCCESS('Upstox market stream stopped.'))
        except Exception as exc:
            raise CommandError(str(exc)) from exc
