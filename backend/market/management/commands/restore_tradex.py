import json

from django.core.management.base import BaseCommand, CommandError

from config.backup import restore_backup


class Command(BaseCommand):
    help = 'Restore TradeX from an encrypted .trdx backup after creating a mandatory safety backup.'

    def add_arguments(self, parser):
        parser.add_argument('backup_path', help='Path to an encrypted .trdx backup file.')
        parser.add_argument('--yes', action='store_true', help='Confirm destructive database replacement.')

    def handle(self, *args, **options):
        if not options.get('yes'):
            raise CommandError(
                'Restore replaces the current database. Re-run with --yes after confirming the backup '
                'and TRADEX_BACKUP_KEY. A fresh encrypted safety backup is created first.'
            )
        try:
            result = restore_backup(options['backup_path'])
        except Exception as exc:
            raise CommandError(f'TradeX restore failed: {type(exc).__name__}: {exc}') from exc
        self.stdout.write(json.dumps(result, indent=2))
