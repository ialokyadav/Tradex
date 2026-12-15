from datetime import timedelta
import os
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from ai_options.models import SmartAlertEvent


class Command(BaseCommand):
    help = 'Deliver queued TradeX alert emails with bounded retries.'

    def handle(self, *args, **options):
        lock_path = Path(settings.BASE_DIR) / '.option_alert_email_worker.lock'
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
                self.stdout.write('Another option-alert email worker is already running.')
                return

            try:
                self.deliver_pending()
            finally:
                lock_file.seek(0)
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    def deliver_pending(self):
        delivered = 0
        failed = 0
        now = timezone.now()
        retry_after = now - timedelta(minutes=1)
        stale_sending_before = now - timedelta(minutes=15)

        while True:
            with transaction.atomic():
                event = (
                    SmartAlertEvent.objects
                    .select_for_update()
                    .select_related('user', 'alert')
                    .filter(email_attempts__lt=3)
                    .filter(
                        Q(email_status='PENDING')
                        | Q(email_status='FAILED', email_last_attempt_at__lte=retry_after)
                        | Q(email_status='SENDING', email_last_attempt_at__lte=stale_sending_before)
                    )
                    .order_by('triggered_at')
                    .first()
                )
                if event is None:
                    break

                event.email_status = 'SENDING'
                event.email_attempts += 1
                event.email_last_attempt_at = now
                event.save(update_fields=[
                    'email_status', 'email_attempts', 'email_last_attempt_at',
                ])

                recipient = (getattr(event.user, 'email', '') or '').strip()
                alert_label = event.alert.get_alert_type_display() if event.alert else event.alert_type
                operator = (event.payload or {}).get('operator', 'condition')
                option_type = (event.payload or {}).get('option_type', '')
                strike = (event.payload or {}).get('strike')
                contract = f' {option_type} {strike}' if option_type and strike else ''
                subject = f'TradeX alert triggered: {event.symbol}{contract}'
                body = (
                    f'Your TradeX alert has triggered.\n\n'
                    f'Symbol: {event.symbol}\n'
                    f'Alert: {alert_label}\n'
                    f'Provider: {event.provider}\n'
                    f'Condition: {operator} {event.threshold}\n'
                    f'Observed value: {event.value}\n'
                    f'Triggered at: {event.triggered_at.isoformat()}\n\n'
                    'This is a market-data notification, not an instruction to place a trade. '
                    'Review the provider timestamp and current market conditions in TradeX.'
                )
                try:
                    if not recipient:
                        raise ValueError('The account no longer has an email address.')
                    sent = send_mail(
                        subject,
                        body,
                        settings.DEFAULT_FROM_EMAIL,
                        [recipient],
                        fail_silently=False,
                    )
                    if sent != 1:
                        raise RuntimeError('Email backend did not confirm a successful message send.')
                    event.email_status = 'SENT'
                    event.email_sent_at = timezone.now()
                    event.email_last_error = ''
                    delivered += 1
                except Exception as exc:
                    event.email_status = 'FAILED'
                    event.email_last_error = str(exc)[:500]
                    failed += 1
                event.save(update_fields=[
                    'email_status', 'email_sent_at', 'email_last_error',
                ])

        self.stdout.write(self.style.SUCCESS(
            f'Alert email worker complete: sent={delivered}, failed={failed}. '
            'Failed deliveries retry after one minute, up to three attempts.'
        ))
