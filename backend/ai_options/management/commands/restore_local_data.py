import sqlite3
import tarfile
from django.core.management.base import BaseCommand, CommandError

from ai_options.local_backup import restore_local_backup


class Command(BaseCommand):
    help = 'Restore a private TradeX backup. Stop the backend first and pass --confirm.'

    def add_arguments(self, parser):
        parser.add_argument('archive', help='Path to a .tar.gz archive created by backup_local_data.')
        parser.add_argument('--confirm', action='store_true', help='Confirm replacement of local database/private data/media.')
        parser.add_argument('--safety-backup-dir', default=None, help='Where to write a pre-restore safety backup.')

    def handle(self, *args, **options):
        if not options['confirm']:
            raise CommandError('Stop the backend and re-run with --confirm after verifying the archive.')
        try:
            result = restore_local_backup(
                options['archive'],
                confirm=True,
                safety_backup_dir=options.get('safety_backup_dir'),
            )
        except (OSError, ValueError, sqlite3.Error, tarfile.TarError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(f"Backup restored: {result['archive']}"))
        self.stdout.write(
            f"Pre-restore safety backup: {result['safety_backup'] or 'not needed (no existing database)'} · "
            '.env: not restored; configure secrets separately.'
        )