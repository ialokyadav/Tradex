from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management.base import BaseCommand

from ai_options.models import SmartAlert
from ai_options.views import SmartAlertCheckView


class Command(BaseCommand):
    help = 'Evaluate active TradeX option alerts for all users (schedule with cron or a task runner).'

    def handle(self, *args, **options):
        lock_key = 'tradex_option_alert_worker_lock'
        if not cache.add(lock_key, True, timeout=55):
            self.stdout.write('Another option-alert worker is already running.')
            return

        checked = 0
        triggered = 0
        unavailable = 0
        try:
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
        finally:
            cache.delete(lock_key)
