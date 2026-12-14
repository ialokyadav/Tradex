import os
from pathlib import Path
from types import SimpleNamespace

from django.conf import settings
from django.core.management import call_command
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from ai_options.models import SmartAlert
from ai_options.views import SmartAlertCheckView


class Command(BaseCommand):
    help = 'Evaluate active TradeX option alerts for all users (schedule with cron or a task runner).'

    def handle(self, *args, **options):
        lock_path = Path(settings.BASE_DIR) / '.option_alert_worker.lock'
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open('a+') as lock_file:
            lock_file.seek(0, os.SEEK_END)
            if lock_file.tell() == 0:
                lock_file.write('0')
                lock_file.flush()
            lock_file.seek(0)
            try:
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except (OSError, BlockingIOError):
                self.stdout.write('Another option-alert worker is already running.')
                return

            try:
                checked = 0
                triggered = 0
                unavailable = 0
                user_ids = (
                    SmartAlert.objects.filter(is_active=True)
                    .values_list('user_id', flat=True)
                    .distinct()
                )
                user_model = get_user_model()
                for user_id in user_ids.iterator():
                    user = user_model.objects.get(pk=user_id)
                    response = SmartAlertCheckView().post(SimpleNamespace(user=user))
                    for item in response.data.get('results', []):
                        checked += 1
                        if item.get('triggered'):
                            triggered += 1
                        if item.get('status') == 'UNAVAILABLE':
                            unavailable += 1
                self.stdout.write(self.style.SUCCESS(
                    f'Alert worker complete: checked={checked}, triggered={triggered}, unavailable={unavailable}.'
                ))
                call_command('send_pending_option_alert_emails')
            finally:
                lock_file.seek(0)
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
