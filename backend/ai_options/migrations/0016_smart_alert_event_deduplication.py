from django.db import migrations, models
from django.db.models import Count


def keep_one_event_per_alert(apps, schema_editor):
    SmartAlertEvent = apps.get_model('ai_options', 'SmartAlertEvent')
    database = schema_editor.connection.alias
    duplicate_alerts = (
        SmartAlertEvent.objects.using(database)
        .filter(alert__isnull=False)
        .values('alert_id')
        .annotate(event_count=Count('id'))
        .filter(event_count__gt=1)
    )
    for duplicate in duplicate_alerts.iterator():
        event_ids = list(
            SmartAlertEvent.objects.using(database)
            .filter(alert_id=duplicate['alert_id'])
            .order_by('triggered_at', 'id')
            .values_list('id', flat=True)
        )
        if len(event_ids) > 1:
            SmartAlertEvent.objects.using(database).filter(id__in=event_ids[1:]).delete()


class Migration(migrations.Migration):
    dependencies = [
        ('ai_options', '0015_optiontradeevidence'),
    ]

    operations = [
        migrations.RunPython(keep_one_event_per_alert, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name='smartalertevent',
            constraint=models.UniqueConstraint(
                fields=('alert',),
                condition=models.Q(alert__isnull=False),
                name='uniq_event_per_smart_alert',
            ),
        ),
    ]
