import json

from django.core.management.base import BaseCommand, CommandError

from config.backup import verify_backup_file


class Command(BaseCommand):
    help = 'Verify encrypted TradeX backup authentication, archive paths and all SHA-256 file checksums without restoring.'

    def add_arguments(self, parser):
        parser.add_argument('backup_path', help='Path to an encrypted .trdx backup file.')

    def handle(self, *args, **options):
        try:
            result = verify_backup_file(options['backup_path'])
        except Exception as exc:
            raise CommandError(f'TradeX backup verification failed: {type(exc).__name__}: {exc}') from exc
        self.stdout.write(json.dumps(result, indent=2))
