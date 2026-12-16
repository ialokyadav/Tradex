import json

from django.core.management.base import BaseCommand, CommandError

from config.backup import create_backup


class Command(BaseCommand):
    help = 'Create an AES-256-GCM encrypted backup of TradeX database, media and local ML artifacts.'

    def add_arguments(self, parser):
        parser.add_argument('--output', default=None, help='Optional destination ending in .trdx.')

    def handle(self, *args, **options):
        try:
            result = create_backup(options.get('output'))
        except Exception as exc:
            raise CommandError(f'TradeX backup failed: {type(exc).__name__}: {exc}') from exc
        self.stdout.write(json.dumps({
            **result,
            'encryption': 'AES-256-GCM',
            'credential_policy': 'Environment secrets, broker credentials, Django API tokens and sessions are excluded.',
        }, indent=2))
