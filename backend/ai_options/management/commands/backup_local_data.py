import sqlite3
import tarfile

from django.core.management.base import BaseCommand, CommandError

from ai_options.local_backup import create_local_backup


class Command(BaseCommand):
    help = 'Create a private local TradeX backup of SQLite, broker snapshots and media (never .env).'

    def add_arguments(self, parser):
        parser.add_argument('--output-dir', default=None, help='Private destination directory; defaults to BASE_DIR/backups.')

    def handle(self, *args, **options):
        try:
            result = create_local_backup(options.get('output_dir'))
        except (OSError, ValueError, sqlite3.Error, tarfile.TarError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(f"Backup created: {result['archive']}"))
        self.stdout.write(
            f"Private data: {'included' if result['private_data_included'] else 'not present'} · "
            f"Media: {'included' if result['media_included'] else 'not present'} · "
            '.env: excluded (store it separately in a password manager or encrypted vault).'
        )